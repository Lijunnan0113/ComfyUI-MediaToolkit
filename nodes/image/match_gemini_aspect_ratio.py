import torch
from comfy_api.latest import io

from ...core.api_protocols import GEMINI_FIXED_RATIOS, match_gemini_aspect_ratio
from ...core.image_resize import (
    GEMINI_CROP_RESOLUTIONS,
    GEMINI_CROP_SIZES,
    gemini_mask_region_size,
    validate_gemini_mask_shape,
)
from ...core.validation import validate_parameters


class MatchGeminiAspectRatio(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_MatchGeminiAspectRatio",
            display_name="Gemini 画面比例匹配",
            category="MediaToolkit/图像",
            description=(
                "按原图或遮罩包围框匹配最近的 Gemini 固定比例，同时给出局部重绘裁剪的目标宽高。"
                "按宽高比的对数距离比较，并列时取协议表中靠前的比例。整批或列表只输出一组值，比例冲突时报错。"
                "需要参考图时，请另接「API 图像生成」的参考图输入。"
            ),
            is_input_list=True,
            inputs=[
                io.Image.Input(
                    "image", display_name="图像",
                    tooltip="非空 RGB 或 RGBA 图像 [B,H,W,C]。只读取形状，不缩放、裁切或上传图像。",
                ),
                io.Mask.Input(
                    "mask", display_name="遮罩", optional=True,
                    tooltip=(
                        "可接与原图同宽高的 [H,W] 或 [B,H,W] 浮点遮罩，值域 [0,1]，批量为 1 或与原图一致。"
                        "按整批大于 0 的像素并集取包围框。未接或全零时使用原图尺寸。"
                        "图像列表可共用一个遮罩或逐项配对。请与裁剪节点共用遮罩，匹配时不做扩张或反转。"
                    ),
                ),
                io.Combo.Input(
                    "resolution", display_name="分辨率", options=list(GEMINI_CROP_RESOLUTIONS),
                    default="2K", optional=True,
                    tooltip=(
                        "仅设置裁剪目标。1K、2K（默认）、4K 取 Gemini 3.1 Flash Image 对应档位，"
                        "8K 取 gemini-nano-banana-3 预设。API 生成分辨率需另选，实际回图尺寸可能不同。"
                        "AusBoss 的输出倍数建议设为 4。8K 的 8:1 和 1:8 长边为 22528 像素，"
                        "超过其目标尺寸控件上限 16384，建议裁剪改用 4K。"
                    ),
                ),
            ],
            outputs=[
                io.Combo.Output(
                    id="aspect_ratio", display_name="画面比例", options=list(GEMINI_FIXED_RATIOS),
                    tooltip=(
                        "连接「API 图像生成」Gemini 分支的画面比例。输出固定比例，不含 auto。"
                        "分辨率由下游设置，具体比例支持范围取决于模型。"
                    ),
                ),
                io.Int.Output(
                    id="target_width", display_name="目标宽度",
                    tooltip="所选分辨率和匹配比例对应的宽度（像素），连接 AusBoss 局部重绘裁剪的 target_width。",
                ),
                io.Int.Output(
                    id="target_height", display_name="目标高度",
                    tooltip="所选分辨率和匹配比例对应的高度（像素），连接 AusBoss 局部重绘裁剪的 target_height。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image, mask=None, resolution="2K"):
        if isinstance(resolution, list):
            if len(resolution) != 1:
                raise ValueError("分辨率只能提供一个值。")
            resolution = resolution[0]
        if not isinstance(resolution, str):
            raise ValueError("分辨率必须是文本。")
        validate_parameters(cls, locals())
        images = image if isinstance(image, list) else [image]
        if not images:
            raise ValueError("图像列表为空，请接入一张基准图。")
        masks = mask if isinstance(mask, list) else [mask]
        if len(masks) not in (1, len(images)):
            raise ValueError("遮罩列表须提供一个共用遮罩，或与图像列表逐项对应。")

        ratio = None
        for index, item in enumerate(images, 1):
            if (
                not isinstance(item, torch.Tensor) or item.is_nested or item.ndim != 4
                or 0 in item.shape or item.shape[3] not in (3, 4)
            ):
                raise ValueError(f"第 {index} 项图像须为非空 RGB 或 RGBA 张量 [B,H,W,C]。")
            _, height, width, _ = item.shape
            if mask is not None:
                if len(masks) == 1 and index > 1:
                    # 共用遮罩已在首项匹配。尺寸一致时，全零回退的原图比例也相同。
                    validate_gemini_mask_shape(masks[0].shape, item.shape)
                    continue
                width, height = gemini_mask_region_size(masks[index - 1], item.shape)
            current = match_gemini_aspect_ratio(width, height)
            if ratio is not None and current != ratio:
                raise ValueError(
                    f"第 1 项图像匹配 {ratio}，第 {index} 项匹配 {current}，请只接入一张基准图。"
                )
            ratio = current
        target_width, target_height = GEMINI_CROP_SIZES[resolution, ratio]
        return io.NodeOutput(ratio, target_width, target_height)
