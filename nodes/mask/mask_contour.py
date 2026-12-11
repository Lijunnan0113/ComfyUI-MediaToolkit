import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters


class DrawMaskContour(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_DrawMaskContour",
            display_name="绘制掩码轮廓",
            category="MediaToolkit/掩码",
            description="取首张掩码，大于 0.5 作为前景，绘制外部轮廓并平滑抗锯齿；忽略面积小于 5 像素的轮廓。依次输出轮廓 MASK 与绿色轮廓预览，CPU float32。",
            inputs=[
                io.Mask.Input(
                    "mask", tooltip="二维或批量 MASK，取首张并裁剪到 [0,1]；大于 0.5 为前景。", display_name="掩码"
                ),
                io.Int.Input(
                    "contour_width",
                    default=2,
                    min=1,
                    max=20,
                    tooltip="轮廓宽度，像素，1～20。",
                    display_name="轮廓宽度",
                ),
                io.Float.Input(
                    "smooth_factor",
                    default=0.5,
                    min=0.0,
                    max=2.0,
                    step=0.05,
                    tooltip="轮廓多边形简化/平滑倍率，0=关闭简化，范围 0～2。",
                    display_name="轮廓平滑",
                ),
            ],
            outputs=[
                io.Mask.Output(
                    id="contour_mask", display_name="轮廓掩码", tooltip="外轮廓 MASK，CPU float32 [1,H,W]。"
                ),
                io.Image.Output(
                    id="contour_overlay",
                    display_name="轮廓预览",
                    tooltip="绿色轮廓与灰色掩码底图预览，CPU float32 [1,H,W,3]。",
                ),
            ],
        )

    @classmethod
    def _mask_to_np(cls, mask):
        if not isinstance(mask, torch.Tensor) or mask.layout != torch.strided or not mask.is_floating_point():
            raise ValueError("掩码必须是稠密浮点张量")
        if mask.dim() not in (2, 3) or mask.numel() == 0:
            raise ValueError("掩码须为非空二维 [H,W] 或三维 [B,H,W] 张量")
        if hasattr(mask, "cpu"):
            mask = mask.cpu()
        arr = mask.numpy()
        while len(arr.shape) > 2:
            arr = arr[0]
        arr = np.clip(arr, 0.0, 1.0)
        return arr

    @classmethod
    def _np_to_mask(cls, arr):
        arr = np.clip(arr, 0.0, 1.0).astype(np.float32)
        return torch.from_numpy(arr).unsqueeze(0)

    @classmethod
    def execute(cls, mask, contour_width=2, smooth_factor=0.5):
        validate_parameters(cls, locals())
        mask_np = cls._mask_to_np(mask)
        h, w = mask_np.shape
        binary = (mask_np > 0.5).astype(np.uint8) * 255
        contours, hierarchy = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contour_canvas = np.zeros((h, w), dtype=np.uint8)
        overlay_canvas = np.zeros((h, w, 3), dtype=np.uint8)
        if len(contours) == 0:
            return io.NodeOutput(
                cls._np_to_mask(contour_canvas.astype(np.float32) / 255.0),
                torch.from_numpy(overlay_canvas.astype(np.float32) / 255.0).unsqueeze(0),
            )
        upscale_factor = 4
        canvas_hires = np.zeros((h * upscale_factor, w * upscale_factor), dtype=np.uint8)
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < 5:
                continue
            pts = contour[:, 0, :].astype(np.float32)
            if len(pts) < 3:
                continue
            if smooth_factor > 0.0:
                peri = cv2.arcLength(contour, True)
                epsilon = smooth_factor * 0.1 * peri
                if epsilon < 0.1:
                    epsilon = 0.1
                reduced = cv2.approxPolyDP(contour, epsilon, True)
                pts = reduced[:, 0, :].astype(np.float32)
            if smooth_factor > 0.3 and len(pts) >= 4:
                n = len(pts)
                k = max(3, int(smooth_factor * 5) | 1)
                kernel = np.ones(k, dtype=np.float32) / k
                closed_x = np.concatenate([pts[-k // 2 :, 0], pts[:, 0], pts[: k // 2, 0]])
                closed_y = np.concatenate([pts[-k // 2 :, 1], pts[:, 1], pts[: k // 2, 1]])
                smooth_x = np.convolve(closed_x, kernel, mode="valid")
                smooth_y = np.convolve(closed_y, kernel, mode="valid")
                pts = np.stack([smooth_x, smooth_y], axis=1)
                pts = np.clip(pts, 0, [w - 1, h - 1])
            pts_hires = np.round(pts * upscale_factor).astype(np.int32)
            pts_hires = np.ascontiguousarray(pts_hires)
            width_hires = max(contour_width * upscale_factor, 1)
            cv2.polylines(
                canvas_hires, [pts_hires], isClosed=True, color=255, thickness=width_hires, lineType=cv2.LINE_AA
            )
        if upscale_factor > 1:
            if np.max(canvas_hires) > 0:
                kernel_size = max(3, contour_width * upscale_factor // 2 * 2 + 1)
                canvas_hires = cv2.GaussianBlur(canvas_hires, (kernel_size, kernel_size), 0.5)
                canvas_hires = np.clip(canvas_hires, 0, 255)
            contour_result = cv2.resize(canvas_hires, (w, h), interpolation=cv2.INTER_LINEAR)
        else:
            contour_result = canvas_hires
        if np.max(contour_result) > 0:
            contour_result = contour_result.astype(np.float32) / 255.0
            contour_result = np.clip(contour_result, 0.0, 1.0)
            contour_mask_binary = (contour_result > 0.01).astype(np.float32)
            dist = cv2.distanceTransform((contour_mask_binary * 255).astype(np.uint8), cv2.DIST_L2, 5)
            max_dist = np.max(dist)
            if max_dist > 0:
                falloff = np.clip(1.0 - dist / (max(contour_width, 1) * 1.5), 0.0, 1.0)
                contour_result = np.where(contour_mask_binary > 0, falloff, 0.0)
            overlay_color = np.zeros((h, w, 3), dtype=np.float32)
            overlay_color[:, :, 0] = 0.0
            overlay_color[:, :, 1] = 1.0
            overlay_color[:, :, 2] = 0.0
            overlay_np = np.zeros((h, w, 3), dtype=np.float32)
            for c in range(3):
                overlay_np[:, :, c] = mask_np * 0.3 + overlay_color[:, :, c] * contour_result
        else:
            contour_result = np.zeros((h, w), dtype=np.float32)
            overlay_np = np.stack([mask_np * 0.3] * 3, axis=-1).astype(np.float32)
        contour_result = contour_result.astype(np.float32)
        contour_result = np.clip(contour_result, 0.0, 1.0)
        overlay_np = np.clip(overlay_np, 0.0, 1.0).astype(np.float32)
        return io.NodeOutput(cls._np_to_mask(contour_result), torch.from_numpy(overlay_np).unsqueeze(0))
