import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.tensors import require_normalized_tensor


class CreateRGBAFromMask(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_CreateRGBAFromMask",
            display_name="由掩码生成透明图像",
            category="MediaToolkit/图像",
            description=(
                "取图像首帧的 RGB 与掩码首张生成 RGBA；RGB 不预乘透明度，原图 alpha 被掩码替代。"
                "输入 IMAGE 为非空 [B,H,W,3/4]、MASK 为非空 [B,H,W] 浮点张量，所有值须有限且位于 "
                "[0,1]。掩码尺寸不同时使用 OpenCV 默认线性插值缩放；保留实际不透明度，"
                "0=透明、0.5=半透明、1=不透明，不按最大值归一化，也不自动反转。"
                "官方 LoadImage 的 MASK 为 1-alpha，使用前须显式取反。输出 CPU float32 [1,H,W,4]。"
            ),
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="非空 [B,H,W,3/4] 浮点图像，范围 [0,1]；只取首帧前三通道，原 alpha 不参与输出。",
                ),
                io.Mask.Input(
                    "mask",
                    display_name="不透明度掩码",
                    tooltip=(
                        "非空 [B,H,W] 浮点掩码，范围 [0,1]；只取首张，1=不透明、0=透明，"
                        "中间值保留。尺寸不同线性缩放；官方 LoadImage 的 MASK 须先显式取反。"
                    ),
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="rgba_image",
                    display_name="透明通道图像",
                    tooltip="首帧非预乘 RGBA，CPU float32 [1,H,W,4]；前三通道保留输入 RGB，第四通道为掩码不透明度。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image, mask):
        require_normalized_tensor(image, "图像", (4,))
        if image.shape[-1] not in (3, 4):
            raise ValueError("图像必须包含 RGB 三通道或 RGBA 四通道。")
        require_normalized_tensor(mask, "掩码", (3,))
        rgb = image[0, ..., :3].detach().to(device="cpu", dtype=torch.float32).numpy()
        mask_frame = mask[0].detach().cpu()
        if mask_frame.dtype not in (torch.float32, torch.float64):
            mask_frame = mask_frame.float()
        opacity = mask_frame.numpy()
        height, width = rgb.shape[:2]
        if opacity.shape != (height, width):
            opacity = cv2.resize(opacity, (width, height))
        rgba = np.empty((height, width, 4), dtype=np.float32)
        rgba[..., :3] = rgb
        rgba[..., 3] = opacity
        return io.NodeOutput(torch.from_numpy(rgba).unsqueeze(0))
