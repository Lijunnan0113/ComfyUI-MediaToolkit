import cv2
import numpy as np
from comfy_api.latest import io

from ...core.tensors import first_image_uint8_rgb, uint8_rgb_to_image
from ...core.validation import validate_parameters

# 边缘叠加到原图的增益系数（审查 L3：原 *30 魔法乘数具名化；数值不变）。
EDGE_GAIN = 30.0


class SharpenImageEdges(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SharpenImageEdges",
            display_name="图像边缘锐化",
            category="MediaToolkit/图像",
            description="对首帧图像应用边缘增强或反锐化掩模。内部使用 8 位 RGB，丢弃 alpha。可选 MASK 取首张并最近邻缩放到图像；输出 CPU float32 RGB 单帧。",
            inputs=[
                io.Image.Input("image", tooltip="待锐化图像首帧，内部转为 8 位 RGB。", display_name="图像"),
                io.Combo.Input(
                    "method",
                    options=["canny", "sobel", "laplacian", "unsharp_mask"],
                    tooltip="canny=Canny 边缘亮度增强；sobel=Sobel 幅度归一化增强；laplacian=拉普拉斯幅度归一化增强；unsharp_mask=高斯反锐化掩模。",
                    default="canny",
                    display_name="锐化方法",
                ),
                io.Float.Input(
                    "strength",
                    default=1.0,
                    min=0.0,
                    max=3.0,
                    step=0.05,
                    tooltip="增强强度，0=不增强，范围 0～3。",
                    display_name="强度",
                ),
                io.Mask.Input(
                    "mask",
                    tooltip="可选作用区域，1=锐化结果，0=原图，取首张并最近邻缩放到图像尺寸。",
                    optional=True,
                    display_name="掩码",
                ),
                io.Int.Input(
                    "threshold_low",
                    default=50,
                    min=0,
                    max=255,
                    tooltip="Canny 低阈值，8 位灰度单位，0～255，只影响 canny。",
                    optional=True,
                    display_name="低阈值",
                ),
                io.Int.Input(
                    "threshold_high",
                    default=150,
                    min=0,
                    max=255,
                    tooltip="Canny 高阈值，8 位灰度单位，0～255，只影响 canny。",
                    optional=True,
                    display_name="高阈值",
                ),
                io.Int.Input(
                    "kernel_size",
                    default=3,
                    min=3,
                    max=7,
                    step=2,
                    tooltip="Sobel/Laplacian 核大小，奇数像素 3、5、7；仅这两个方法使用，但所有方法均要求奇数。",
                    optional=True,
                    display_name="核大小",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="sharpened_image",
                    display_name="锐化图像",
                    tooltip="边缘锐化 RGB 结果，CPU float32 [1,H,W,3]，保留内部 8 位量化。",
                )
            ],
        )

    @classmethod
    def _apply_unsharp_mask(cls, image, strength, amount=1.0):
        blurred = cv2.GaussianBlur(image, (5, 5), 0)
        mask = cv2.subtract(image, blurred)
        sharpened = cv2.addWeighted(image, 1.0, mask, strength * amount, 0)
        return sharpened

    @classmethod
    def _canny_edge(cls, image, low_threshold, high_threshold):
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray, low_threshold, high_threshold)
        return edges

    @classmethod
    def _sobel_edge(cls, image, kernel_size=3):
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        sobel_x = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=kernel_size)
        sobel_y = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=kernel_size)
        edges = np.sqrt(sobel_x**2 + sobel_y**2)
        peak = edges.max()
        edges = (np.divide(edges, peak, out=np.zeros_like(edges), where=peak > 0) * 255).astype(np.uint8)
        return edges

    @classmethod
    def _laplacian_edge(cls, image, kernel_size=3):
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        edges = cv2.Laplacian(gray, cv2.CV_64F, ksize=kernel_size)
        edges = np.abs(edges)
        peak = edges.max()
        edges = (np.divide(edges, peak, out=np.zeros_like(edges), where=peak > 0) * 255).astype(np.uint8)
        return edges

    @classmethod
    def execute(
        cls, image, method="canny", strength=1.0, mask=None, threshold_low=50, threshold_high=150, kernel_size=3
    ):
        validate_parameters(cls, locals())
        if kernel_size % 2 == 0:
            raise ValueError("kernel_size 必须为奇数。")
        img = first_image_uint8_rgb(image)
        original = img.copy()
        if method == "unsharp_mask":
            sharpened = cls._apply_unsharp_mask(img, strength)
        elif method == "canny":
            edges = cls._canny_edge(img, threshold_low, threshold_high)
            edges = cv2.cvtColor(edges, cv2.COLOR_GRAY2RGB)
            edges = (edges / 255.0 * strength).astype(np.float32)
            sharpened = img.astype(np.float32)
            for c in range(3):
                sharpened[:, :, c] = np.clip(sharpened[:, :, c] + edges[:, :, c] * EDGE_GAIN, 0, 255)
            sharpened = sharpened.astype(np.uint8)
        elif method == "sobel":
            edges = cls._sobel_edge(img, kernel_size)
            edges = cv2.cvtColor(edges, cv2.COLOR_GRAY2RGB)
            edges = (edges / 255.0 * strength).astype(np.float32)
            sharpened = img.astype(np.float32)
            for c in range(3):
                sharpened[:, :, c] = np.clip(sharpened[:, :, c] + edges[:, :, c] * EDGE_GAIN, 0, 255)
            sharpened = sharpened.astype(np.uint8)
        else:
            edges = cls._laplacian_edge(img, kernel_size)
            edges = cv2.cvtColor(edges, cv2.COLOR_GRAY2RGB)
            edges = (edges / 255.0 * strength).astype(np.float32)
            sharpened = img.astype(np.float32)
            for c in range(3):
                sharpened[:, :, c] = np.clip(sharpened[:, :, c] + edges[:, :, c] * EDGE_GAIN, 0, 255)
            sharpened = sharpened.astype(np.uint8)
        if mask is not None:
            if hasattr(mask, "cpu"):
                mask_np = mask.cpu().numpy()
            else:
                mask_np = np.array(mask)
            if len(mask_np.shape) == 3:
                mask_np = mask_np[0]
            if len(mask_np.shape) > 2:
                mask_np = mask_np[:, :, 0]
            mask_np = (np.clip(mask_np, 0.0, 1.0) * 255).astype(np.uint8)
            if mask_np.shape[:2] != img.shape[:2]:
                mask_np = cv2.resize(mask_np, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST)
            mask_float = mask_np.astype(np.float32) / 255.0
            if len(mask_float.shape) == 2:
                mask_float = mask_float[:, :, np.newaxis]
            result = sharpened.astype(np.float32) * mask_float + original.astype(np.float32) * (1.0 - mask_float)
            result = np.clip(result, 0, 255).astype(np.uint8)
        else:
            result = sharpened
        return io.NodeOutput(uint8_rgb_to_image(result))
