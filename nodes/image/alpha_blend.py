import numpy as np
import torch
from comfy_api.latest import io

from ...core.compositing import compose_logo
from ...core.tensors import first_image_float32, first_mask_float32
from ...core.validation import validate_parameters


class BlendImageWithAlpha(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_BlendImageWithAlpha",
            display_name="透明度图像合成",
            category="MediaToolkit/图像",
            description="按不透明度合成 Logo 与背景，仅处理各输入首帧。Logo RGBA 可自带 alpha，外接 MASK 覆盖 alpha，1=不透明；官方 LoadImage 的 MASK=1-alpha，须先显式取反。fit 将 Logo 最长边缩放到画布最长边；fill 等比容纳于画布，均不拉伸。依次输出 RGB 合成图、RGBA Logo 预览，CPU float32。",
            inputs=[
                io.Image.Input("background", tooltip="背景图像，取首帧前 3 通道。", display_name="背景图像"),
                io.Image.Input(
                    "logo_image",
                    tooltip="Logo 图像，取首帧；RGB 视为全不透明，RGBA 使用其 alpha。",
                    display_name="Logo图像",
                ),
                io.Mask.Input(
                    "logo_mask",
                    tooltip="Logo 不透明度，取首张 MASK，1=显示 Logo，0=显示背景，覆盖内置 alpha；尺寸须与 Logo 一致。",
                    optional=True,
                    display_name="Logo不透明度",
                ),
                io.Int.Input(
                    "target_size",
                    default=0,
                    min=0,
                    max=8192,
                    step=1,
                    tooltip="输出最长边像素数，0=保留背景尺寸，范围 0～8192。",
                    optional=True,
                    display_name="输出最长边",
                ),
                io.Combo.Input(
                    "position",
                    options=[
                        "top-left",
                        "top-right",
                        "bottom-left",
                        "bottom-right",
                        "center",
                        "top-center",
                        "bottom-center",
                    ],
                    default="top-left",
                    tooltip="top-left=左上；top-right=右上；bottom-left=左下；bottom-right=右下；center=居中；top-center=顶部居中；bottom-center=底部居中。",
                    optional=True,
                    display_name="合成位置",
                ),
                io.Combo.Input(
                    "scale_mode",
                    options=["fit", "fill"],
                    default="fit",
                    tooltip="fit=将 Logo 最长边缩放到画布最长边，可能超出画布；fill=等比缩放并完整容纳于画布，可能留空。",
                    optional=True,
                    display_name="缩放模式",
                ),
                io.Int.Input(
                    "offset_x",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="水平偏移像素，正=向右，负=向左，范围 -10000～10000。",
                    optional=True,
                    display_name="水平偏移",
                ),
                io.Int.Input(
                    "offset_y",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="垂直偏移像素，正=向下，负=向上，范围 -10000～10000。",
                    optional=True,
                    display_name="垂直偏移",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="composed", display_name="合成图像", tooltip="RGB 合成图，仅首帧，CPU float32 [1,H,W,3]。"
                ),
                io.Image.Output(
                    id="preview",
                    display_name="Logo预览",
                    tooltip="缩放后的完整 Logo 预览，含非预乘 alpha，CPU float32 [1,H,W,4]，不裁切到画布。",
                ),
            ],
        )

    @classmethod
    def execute(
        cls,
        background,
        logo_image,
        logo_mask=None,
        target_size=0,
        position="top-left",
        scale_mode="fit",
        offset_x=0,
        offset_y=0,
    ):
        validate_parameters(cls, locals())
        background_rgb = first_image_float32(background, rgb_only=True)
        logo = first_image_float32(logo_image)
        alpha = logo[:, :, 3] if logo.shape[2] == 4 else np.ones(logo.shape[:2], dtype=np.float32)
        if logo_mask is not None:
            alpha = first_mask_float32(logo_mask)
        composed, preview = compose_logo(
            background_rgb, logo[:, :, :3], alpha, target_size, position, scale_mode, offset_x, offset_y
        )
        return io.NodeOutput(
            torch.from_numpy(composed.astype(np.float32)).unsqueeze(0),
            torch.from_numpy(preview.astype(np.float32)).unsqueeze(0),
        )
