import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters

PRESET_RATIOS = {
    "1:1": (1, 1),
    "4:3": (4, 3),
    "3:4": (3, 4),
    "16:9": (16, 9),
    "9:16": (9, 16),
    "3:2": (3, 2),
    "2:3": (2, 3),
    "21:9": (21, 9),
    "9:21": (9, 21),
    "5:4": (5, 4),
    "4:5": (4, 5),
}


class CropImageByMaskCentroid(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_CropImageByMaskCentroid",
            display_name="遮罩质心裁剪",
            category="MediaToolkit/图像",
            description="用首张 MASK 中大于 0.5 的区域质心定位，共用裁剪框处理整批图像和整批 MASK。裁剪尺寸由宽高比与 scale 决定；空 MASK 使用图像中心。无旋转时保留 tensor dtype/设备，旋转时转 CPU 8 位后输出 float32，黑色补边。",
            inputs=[
                io.Image.Input(
                    "image", tooltip="整批图像 [B,H,W,C]，共用由首张 MASK 决定的裁剪框。", display_name="图像"
                ),
                io.Mask.Input(
                    "mask",
                    tooltip="批量掩码 [B,H,W]；首张大于 0.5 的区域用于质心，所有掩码应用相同裁剪。",
                    display_name="掩码",
                ),
                io.Combo.Input(
                    "aspect_ratio",
                    options=["1:1", "4:3", "3:4", "16:9", "9:16", "3:2", "2:3", "21:9", "9:21", "5:4", "4:5", "custom"],
                    default="1:1",
                    tooltip="1:1=正方形；4:3、3:4、16:9、9:16、3:2、2:3、21:9、9:21、5:4、4:5=对应宽高比；custom=自定义宽高比。",
                    display_name="裁剪宽高比",
                ),
                io.Int.Input(
                    "custom_w",
                    default=1,
                    min=1,
                    max=100,
                    step=1,
                    tooltip="custom 模式宽度比例整数，1～100。",
                    display_name="自定义宽比",
                ),
                io.Int.Input(
                    "custom_h",
                    default=1,
                    min=1,
                    max=100,
                    step=1,
                    tooltip="custom 模式高度比例整数，1～100。",
                    display_name="自定义高比",
                ),
                io.Float.Input(
                    "scale",
                    default=1.0,
                    min=0.05,
                    max=1.0,
                    step=0.01,
                    display_mode=io.NumberDisplay.slider,
                    tooltip="符合目标比例的最大裁剪框的线性倍率，范围 0.05～1；1 仍可能因宽高比裁掉原图。",
                    display_name="裁剪倍率",
                ),
                io.Float.Input(
                    "rotation",
                    default=0,
                    min=-180.0,
                    max=180.0,
                    step=0.5,
                    tooltip="裁剪后旋转角度，度，正=顺时针、负=逆时针，范围 -180～180；保持裁剪尺寸并补黑边。",
                    optional=True,
                    display_name="旋转角度",
                ),
                io.Int.Input(
                    "offset_x",
                    default=0,
                    min=-100,
                    max=100,
                    step=1,
                    tooltip="裁剪中心水平偏移，占原图宽度百分比，正=右、负=左，范围 -100～100。",
                    optional=True,
                    display_name="水平偏移",
                ),
                io.Int.Input(
                    "offset_y",
                    default=0,
                    min=-100,
                    max=100,
                    step=1,
                    tooltip="裁剪中心垂直偏移，占原图高度百分比，正=下、负=上，范围 -100～100。",
                    optional=True,
                    display_name="垂直偏移",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="cropped_image",
                    display_name="裁剪图像",
                    tooltip="整批裁剪图像；无旋转保留输入 dtype/设备，旋转时 CPU float32 8 位量化。",
                ),
                io.Mask.Output(
                    id="cropped_mask",
                    display_name="裁剪掩码",
                    tooltip="整批裁剪掩码；无旋转保留输入 dtype/设备，旋转时 CPU float32 8 位量化。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image, mask, aspect_ratio, custom_w, custom_h, scale, rotation=0, offset_x=0, offset_y=0):
        validate_parameters(cls, locals())
        B, H, W, C = image.shape
        if min(B, H, W) < 1 or mask.ndim != 3 or mask.numel() == 0:
            raise ValueError("裁剪需要非空图像与批量 MASK [B,H,W]。")
        # 尺寸/批量一致性守卫（审查 B4）：质心在掩码坐标系求解却按图像坐标裁剪，
        # 掩码与图像尺寸或批量不一致时会静默错位裁剪甚至切出空张量。
        if tuple(mask.shape[1:]) != (H, W) or mask.shape[0] != B:
            raise ValueError(
                f"图像与掩码尺寸不一致：image={W}×{H}×{B}，mask={mask.shape[2]}×{mask.shape[1]}×{mask.shape[0]}；"
                "请在上游将 MASK 缩放到与 IMAGE 对齐"
            )
        if aspect_ratio == "custom":
            # custom_w/custom_h 由 Schema min=1 与 validate_parameters 保证为正
            ratio = custom_w / custom_h
        else:
            rw, rh = PRESET_RATIOS[aspect_ratio]
            ratio = rw / rh
        cx, cy = cls._find_centroid(mask, H, W)
        cx += W * offset_x / 100.0
        cy += H * offset_y / 100.0
        img_ratio = W / H
        if ratio >= img_ratio:
            crop_w = W * scale
            crop_h = crop_w / ratio
        else:
            crop_h = H * scale
            crop_w = crop_h * ratio
        crop_w = max(1, round(crop_w))
        crop_h = max(1, round(crop_h))
        crop_h = min(crop_h, H)
        crop_w = min(crop_w, W)
        crop_h = crop_h if crop_h % 2 == 0 else crop_h + 1
        crop_w = crop_w if crop_w % 2 == 0 else crop_w + 1
        crop_h = min(crop_h, H)
        crop_w = min(crop_w, W)
        y1 = int(cy - crop_h / 2)
        x1 = int(cx - crop_w / 2)
        y1 = max(0, min(y1, H - crop_h))
        x1 = max(0, min(x1, W - crop_w))
        y2 = y1 + crop_h
        x2 = x1 + crop_w
        out_images = image[:, y1:y2, x1:x2, :]
        out_masks = mask[:, y1:y2, x1:x2]
        if rotation != 0:
            out_images, out_masks = cls._rotate(out_images, out_masks, rotation, crop_h, crop_w)
        return io.NodeOutput(out_images, out_masks)

    @classmethod
    def _find_centroid(cls, mask, H, W):
        m = mask[0].cpu().numpy().astype(np.float32)
        coords = np.argwhere(m > 0.5)
        if len(coords) == 0:
            return (W / 2, H / 2)
        return (float(coords[:, 1].mean()), float(coords[:, 0].mean()))

    @classmethod
    def _rotate(cls, images, masks, angle, H, W):
        cos_a = np.cos(np.radians(-angle))
        sin_a = np.sin(np.radians(-angle))
        cx, cy = (W / 2, H / 2)
        M = np.float32([[cos_a, sin_a, cx - cos_a * cx - sin_a * cy], [-sin_a, cos_a, cy + sin_a * cx - cos_a * cy]])
        out_imgs = []
        for i in range(images.shape[0]):
            arr = (images[i].cpu().numpy() * 255).astype(np.uint8)
            rotated = cv2.warpAffine(
                arr, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0)
            )
            out_imgs.append(torch.from_numpy(rotated.astype(np.float32) / 255.0).unsqueeze(0))
        out_msks = []
        for i in range(masks.shape[0]):
            arr = (masks[i].cpu().numpy() * 255).astype(np.uint8)
            rotated = cv2.warpAffine(
                arr, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0
            )
            out_msks.append(torch.from_numpy(rotated.astype(np.float32) / 255.0).unsqueeze(0))
        return (torch.cat(out_imgs, dim=0), torch.cat(out_msks, dim=0))
