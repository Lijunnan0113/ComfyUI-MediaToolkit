import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.tensors import first_image_float32, first_mask_float32
from ...core.validation import validate_parameters


class BlendImagesWithMask(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_BlendImagesWithMask",
            display_name="掩码图像合成",
            category="MediaToolkit/图像",
            description="将图像 B 平移、缩放后在掩码白色区域合成到 A。各输入仅取首帧，丢弃图像 alpha，MASK 尺寸必须与 A 一致。scale_factor=0 保留 B 原尺寸；输出 RGB、CPU float32 [1,H,W,3]。",
            inputs=[
                io.Image.Input("image_a", tooltip="底图 A，取首帧 RGB，决定输出尺寸。", display_name="图像A"),
                io.Image.Input(
                    "image_b", tooltip="覆盖图 B，取首帧 RGB；尺寸可以不同于 A，默认不缩放。", display_name="图像B"
                ),
                io.Mask.Input(
                    "mask", tooltip="取首张掩码，必须与 A 同尺寸；1=B，0=A，中间值线性混合。", display_name="掩码"
                ),
                io.Float.Input(
                    "scale_factor",
                    default=0.0,
                    min=0.0,
                    max=10.0,
                    step=0.01,
                    tooltip="B 缩放比例，0=保持原尺寸；大于 0 时 B 最长边=A 最长边×比例，范围 0～10。",
                    optional=True,
                    display_name="缩放比例",
                ),
                io.Int.Input(
                    "offset_x",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="B 相对于 A 左上角的水平偏移像素，范围 -10000～10000。",
                    optional=True,
                    display_name="水平偏移",
                ),
                io.Int.Input(
                    "offset_y",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="B 相对于 A 左上角的垂直偏移像素，范围 -10000～10000。",
                    optional=True,
                    display_name="垂直偏移",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="blended", display_name="合成图像", tooltip="掩码合成 RGB 结果，仅首帧，CPU float32 [1,H,W,3]。"
                )
            ],
        )

    @classmethod
    def execute(cls, image_a, image_b, mask, scale_factor=0.0, offset_x=0, offset_y=0):
        validate_parameters(cls, locals())
        a = first_image_float32(image_a, rgb_only=True)
        b = first_image_float32(image_b, rgb_only=True)
        m = first_mask_float32(mask)
        ah, aw = a.shape[:2]
        mh, mw = m.shape[:2]
        if ah != mh or aw != mw:
            raise ValueError(f"A 和 mask 尺寸不一致: A={aw}x{ah}, mask={mw}x{mh}")
        bh, bw = b.shape[:2]
        if scale_factor > 0.0:
            target_long = max(ah, aw) * scale_factor
            scale = target_long / float(max(bh, bw))
            if scale != 1.0:
                new_w, new_h = (max(1, round(bw * scale)), max(1, round(bh * scale)))
                interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
                b = cv2.resize(b, (new_w, new_h), interpolation=interp)
                bh, bw = (new_h, new_w)
        result = a.copy()
        ax0, ay0 = (max(0, offset_x), max(0, offset_y))
        ax1, ay1 = (min(aw, bw + offset_x), min(ah, bh + offset_y))
        bx0, by0 = (max(0, -offset_x), max(0, -offset_y))
        if ax0 < ax1 and ay0 < ay1:
            pw, ph = (ax1 - ax0, ay1 - ay0)
            a_patch = result[ay0 : ay0 + ph, ax0 : ax0 + pw]
            b_patch = b[by0 : by0 + ph, bx0 : bx0 + pw]
            m_patch = m[ay0 : ay0 + ph, ax0 : ax0 + pw, np.newaxis]
            result[ay0 : ay0 + ph, ax0 : ax0 + pw] = a_patch * (1.0 - m_patch) + b_patch * m_patch
        result = np.clip(result, 0, 1)
        out = torch.from_numpy(result.astype(np.float32)).unsqueeze(0)
        return io.NodeOutput(out)
