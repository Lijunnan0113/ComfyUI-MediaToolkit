from comfy_api.latest import io

from ...core.image_resize import (
    DEFAULT_FIT,
    DEFAULT_PAD_COLOR,
    DEFAULT_PRESET_SIZE,
    FIT_OPTIONS,
    PRESET_OPTIONS,
    resize_image_for_gemini,
)
from ...core.validation import validate_parameters


class ResizeImageForGemini(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ResizeImageForGemini",
            display_name="Gemini 图像尺寸适配",
            category="MediaToolkit/图像",
            description=(
                "适配 Gemini 3.1 Flash Image 的预设像素尺寸，支持裁切、补边和拉伸。"
                "图像或掩码至少接入一个，整批处理并返回目标尺寸与源尺度两对结果。"
                "仅进行本地图像处理，不调用生成服务。"
            ),
            inputs=[
                io.Combo.Input(
                    "preset_size",
                    options=list(PRESET_OPTIONS),
                    default=DEFAULT_PRESET_SIZE,
                    display_name="目标尺寸",
                    tooltip=(
                        "选择目标像素尺寸。裸 auto 先按像素面积档位就近选档再匹配比例；"
                        "auto (0.5k)、auto (1k)、auto (2k)、auto (4k) 仅在对应单档内查找，"
                        "auto (1k | 2k) 与 auto (2k | 4k) 在所列两档中联合查找；"
                        "自动匹配同时考虑实际宽高比与像素面积；"
                        "固定项直接使用标签所示像素尺寸。"
                    ),
                ),
                io.Combo.Input(
                    "fit",
                    options=list(FIT_OPTIONS),
                    default=DEFAULT_FIT,
                    display_name="适配方式",
                    tooltip=(
                        "crop 居中裁切，填满目标画布，可能裁掉边缘；"
                        "pad 保持比例缩放，居中补边，保留完整构图；"
                        "stretch 直接拉伸，可能产生形变。"
                    ),
                ),
                io.String.Input(
                    "pad_color",
                    default=DEFAULT_PAD_COLOR,
                    multiline=False,
                    display_name="补边颜色",
                    tooltip=(
                        "pad 模式下使用的补边颜色或填充模式（接有图像时 crop 与 stretch 不解析此项）。"
                        "固定颜色支持 0～1 灰度值、逗号分隔的 RGB（均在 0～1 内按浮点、否则按 0～255 换算）、"
                        "#RGB/#RRGGBB 十六进制和 Pillow 颜色名；"
                        "edge 取各边均色、average 取整帧均色、extend 延拓边界、mirror 镜像边界，"
                        "transparent 或空字符串填充透明黑并使输出图像转为 RGBA。"
                        "仅接掩码时，固定颜色生成对应纯色 RGB 图像，上述特殊模式或透明模式生成白色 RGB 图像。"
                    ),
                ),
                io.Image.Input(
                    "image",
                    display_name="图像",
                    optional=True,
                    tooltip=(
                        "可选输入图像，支持整批 RGB 或 RGBA 图像。"
                        "与掩码同时接入时，批量与宽高必须一致并共用同一适配位置；"
                        "仅接图像时按目标画布有效内容区自动补全配套掩码，图像与掩码需至少接入一个。"
                    ),
                ),
                io.Mask.Input(
                    "mask",
                    display_name="掩码",
                    optional=True,
                    tooltip=(
                        "可选输入掩码，支持整批掩码。"
                        "与图像（RGB 或 RGBA）同时接入时，批量与宽高必须一致并共用同一适配位置；"
                        "仅接掩码时按补边颜色自动补全同批纯色配套图像，图像与掩码需至少接入一个。"
                    ),
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="image",
                    display_name="目标图像",
                    tooltip="适配到目标预设尺寸后的整批图像；未接输入图像时为配套纯色 RGB 图像，透明补边输出 RGBA。",
                ),
                io.Mask.Output(
                    id="mask",
                    display_name="目标掩码",
                    tooltip=(
                        "目标画布的整批输出掩码，代表目标尺寸中的有效内容区及输入掩码变换结果"
                        "（补边区域为 0，未接掩码时内容区为 1）。"
                    ),
                ),
                io.Image.Output(
                    id="native_image",
                    display_name="源尺度图像",
                    tooltip=(
                        "由最终目标图像再次缩放生成的源尺度图像，"
                        "延续目标画布的实际宽高比和构图，尺寸接近原始输入尺度，"
                        "不恢复已裁剪内容或已丢失细节。"
                    ),
                ),
                io.Mask.Output(
                    id="native_mask",
                    display_name="源尺度掩码",
                    tooltip=(
                        "由最终目标掩码再次缩放生成的源尺度掩码，"
                        "延续目标画布的实际宽高比和构图，尺寸接近原始输入尺度，"
                        "代表源尺度上的有效内容区及输入掩码变换结果，不恢复已裁剪内容或已丢失细节。"
                    ),
                ),
            ],
        )

    @classmethod
    def execute(
        cls,
        preset_size=DEFAULT_PRESET_SIZE,
        fit=DEFAULT_FIT,
        pad_color=DEFAULT_PAD_COLOR,
        image=None,
        mask=None,
    ):
        validate_parameters(cls, locals())
        out_image, out_mask, native_image, native_mask = resize_image_for_gemini(
            preset_size=preset_size,
            fit=fit,
            pad_color=pad_color,
            image=image,
            mask=mask,
        )
        return io.NodeOutput(out_image, out_mask, native_image, native_mask)
