import cv2
import numpy as np
import torch
from comfy_api.latest import io
from PIL import Image

from ...core.model_loading import load_birefnet
from ...core.validation import validate_parameters


class RemoveBackgroundBiRefNet(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_RemoveBackgroundBiRefNet",
            display_name="BiRefNet 主体抠图",
            category="MediaToolkit/分割",
            description="使用配套 RMBG-2.0 BiRefNet 架构抠图。IMAGE 与约束 MASK 均只取第一张；图像内部量化为 uint8 后缩放至 1024×1024。输出顺序为软掩码、乘软掩码的 RGB 图像，均为 CPU float32。CUDA 保留 float16 推理、CPU 保留 float32；资源不齐明确报错，不自动下载。模型/GPU 与真实数值一致性待用户手动验证。",
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="输入 IMAGE；B>1 只处理第一张，RGBA 丢弃 alpha 后按 RGB 推理。",
                ),
                io.Mask.Input(
                    "mask",
                    display_name="约束掩码",
                    optional=True,
                    tooltip="可选 MASK；多张只取第一张，必要时双线性缩放；1 保留、0 去除，以乘法限制软掩码。",
                ),
                io.Float.Input(
                    "threshold",
                    display_name="阈值",
                    optional=True,
                    default=0.5,
                    min=0.0,
                    max=1.0,
                    step=0.05,
                    tooltip="取值 0～1；保留旧参数与工作流布局。旧有效输出始终为软掩码，该阈值不改变两个返回值。",
                ),
            ],
            outputs=[
                io.Mask.Output(
                    "segmentation_mask",
                    display_name="软掩码",
                    tooltip="[1,H,W] CPU float32，0～1，不透明度极性；不作阈值二值化。",
                ),
                io.Image.Output(
                    "segmented_image",
                    display_name="抠图图像",
                    tooltip="[1,H,W,3] CPU float32，0～1；RGB 乘软掩码，背景置黑，未增加 alpha 通道。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image, mask=None, threshold=0.5):
        validate_parameters(cls, locals())
        model, device = load_birefnet()
        try:
            from torchvision import transforms
        except ImportError as error:
            raise RuntimeError("BiRefNet 预处理需要宿主 torchvision，请按模型安装说明补齐配套依赖。") from error
        image_tensor = image.cpu() if hasattr(image, "cpu") else torch.from_numpy(np.array(image))
        pixels = image_tensor.numpy()
        while pixels.ndim > 3:
            pixels = pixels[0]
        if pixels.dtype != np.uint8:
            pixels = (np.clip(pixels, 0.0, 1.0) * 255).astype(np.uint8)
        if pixels.ndim == 2 or pixels.shape[-1] == 1:
            pixels = cv2.cvtColor(pixels, cv2.COLOR_GRAY2RGB)
        elif pixels.shape[-1] == 4:
            pixels = cv2.cvtColor(pixels, cv2.COLOR_RGBA2RGB)
        elif pixels.shape[-1] != 3:
            raise ValueError("BiRefNet 图像须为灰度、RGB 或 RGBA。")
        height, width = pixels.shape[:2]
        transform = transforms.Compose(
            [
                transforms.Resize((1024, 1024)),
                transforms.ToTensor(),
                transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ]
        )
        input_tensor = transform(Image.fromarray(pixels)).unsqueeze(0).to(device)
        if device == "cuda":
            input_tensor = input_tensor.half()
        with torch.no_grad():
            predictions = model(input_tensor)
            prediction = predictions[-1] if isinstance(predictions, list) else predictions
            soft_mask = torch.sigmoid(prediction).cpu()[0, 0].numpy()
        # CUDA float16 推理的 numpy 结果不被 cv2.resize 支持（float16 断言崩溃），
        # 统一转 float32 再缩放。
        soft_mask = cv2.resize(soft_mask.astype(np.float32), (width, height), interpolation=cv2.INTER_LINEAR)
        soft_mask = np.clip(soft_mask, 0.0, 1.0)
        if mask is not None:
            constraint = mask.cpu().numpy() if hasattr(mask, "cpu") else np.array(mask)
            while constraint.ndim > 2:
                constraint = constraint[0]
            constraint = np.clip(constraint, 0.0, 1.0)
            if constraint.shape != (height, width):
                constraint = cv2.resize(constraint, (width, height), interpolation=cv2.INTER_LINEAR)
            soft_mask *= constraint
        result = np.clip((pixels.astype(np.float32) / 255.0) * soft_mask[..., None], 0.0, 1.0)
        return io.NodeOutput(
            torch.from_numpy(soft_mask).unsqueeze(0).float(), torch.from_numpy(result).unsqueeze(0).float()
        )
