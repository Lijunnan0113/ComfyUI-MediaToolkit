import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters


class SharpenMaskEdges(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SharpenMaskEdges",
            display_name="掩码边缘锐化",
            category="MediaToolkit/掩码",
            description="取首张掩码，使用 Canny 边缘增强、阈值二值化及高斯平滑，返回 CPU float32 单张 MASK。输入先裁剪到 [0,1]；保留原多次迭代规则。",
            inputs=[
                io.Mask.Input("mask", tooltip="二维或批量 MASK，取首张，先裁剪到 [0,1]。", display_name="掩码"),
                io.Float.Input(
                    "strength",
                    default=1.0,
                    min=0.0,
                    max=2.0,
                    step=0.05,
                    tooltip="边缘增强倍率，0～2，仍执行阈值和可选平滑。",
                    display_name="强度",
                ),
                io.Int.Input(
                    "smooth_radius",
                    default=2,
                    min=0,
                    max=10,
                    tooltip="平滑半径，像素，0=不做掩码平滑，范围 0～10；Canny 边缘仍至少用 3×3 核。",
                    display_name="平滑半径",
                ),
                io.Float.Input(
                    "edge_threshold",
                    default=0.5,
                    min=0.0,
                    max=1.0,
                    step=0.05,
                    tooltip="二值化阈值，0～1，达到或超过阈值置 1。",
                    display_name="二值化阈值",
                ),
                io.Int.Input(
                    "iterations",
                    default=1,
                    min=1,
                    max=5,
                    tooltip="重复完整增强/阈值/平滑的次数，1～5。",
                    optional=True,
                    display_name="迭代次数",
                ),
            ],
            outputs=[
                io.Mask.Output(
                    id="sharpened_mask",
                    display_name="锐化掩码",
                    tooltip="边缘锐化 MASK，CPU float32 [1,H,W]，值范围 [0,1]。",
                )
            ],
        )

    @classmethod
    def _tensor_to_np(cls, tensor):
        # 审查 M15：空掩码/非法维度显式拒绝，与 mask_contour 守卫一致。
        if not isinstance(tensor, torch.Tensor) or tensor.layout != torch.strided or not tensor.is_floating_point():
            raise ValueError("掩码必须是稠密浮点张量")
        if tensor.dim() not in (2, 3) or tensor.numel() == 0:
            raise ValueError("掩码须为非空二维 [H,W] 或三维 [B,H,W] 张量")
        if hasattr(tensor, "cpu"):
            tensor = tensor.cpu()
        arr = tensor.numpy()
        while len(arr.shape) > 2:
            arr = arr[0]
        if arr.dtype != np.float32:
            arr = arr.astype(np.float32)
        arr = np.clip(arr, 0.0, 1.0)
        return arr

    @classmethod
    def _np_to_tensor(cls, arr):
        arr = np.clip(arr, 0.0, 1.0)
        arr = arr.astype(np.float32)
        if len(arr.shape) == 2:
            arr = arr[np.newaxis, ...]
        return torch.from_numpy(arr)

    @classmethod
    def execute(cls, mask, strength=1.0, smooth_radius=2, edge_threshold=0.5, iterations=1):
        validate_parameters(cls, locals())
        mask_np = cls._tensor_to_np(mask)
        for _ in range(iterations):
            mask_uint8 = (mask_np * 255).astype(np.uint8)
            edges = cv2.Canny(mask_uint8, 50, 150)
            kernel_size = max(3, smooth_radius * 2 + 1)
            edges_blurred = cv2.GaussianBlur(edges.astype(np.float32), (kernel_size, kernel_size), 0)
            edges_blurred = np.clip(edges_blurred * strength, 0, 255)
            mask_float = mask_np.astype(np.float32)
            edges_float = edges_blurred / 255.0
            sharpened = mask_float + edges_float * 0.3 * strength
            sharpened = np.clip(sharpened, 0.0, 1.0)
            if smooth_radius > 0:
                smooth_kernel = max(3, smooth_radius * 2 + 1)
                sharpened = cv2.GaussianBlur(sharpened, (smooth_kernel, smooth_kernel), smooth_radius / 2)
            sharpened = np.where(sharpened >= edge_threshold, 1.0, 0.0)
            if smooth_radius > 0:
                sharpened = cv2.GaussianBlur(
                    sharpened, (smooth_radius * 2 + 1, smooth_radius * 2 + 1), smooth_radius / 3
                )
            mask_np = sharpened
        result = cls._np_to_tensor(mask_np)
        return io.NodeOutput(result)
