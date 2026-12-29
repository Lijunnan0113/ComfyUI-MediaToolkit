import torch
from comfy_api.latest import io

from ...core.api_protocols import GEMINI_FIXED_RATIOS, match_gemini_aspect_ratio
from ...core.validation import validate_parameters


class MatchGeminiAspectRatio(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_MatchGeminiAspectRatio",
            display_name="Gemini 画面比例匹配",
            category="MediaToolkit/图像",
            description=(
                "只读基准图宽高，按宽高比的对数距离选择最近的 Gemini 固定比例。"
                "并列时取协议表中靠前的比例。整批或列表只输出一个值，匹配结果不一致时报错。"
                "仅传递比例。需要参考图时，请将原图另接「API 图像生成」的参考图输入。"
            ),
            is_input_list=True,
            inputs=[
                io.Image.Input(
                    "image", display_name="图像",
                    tooltip="非空 RGB 或 RGBA 图像 [B,H,W,C]。只读取形状，不缩放、裁切或上传图像。",
                )
            ],
            outputs=[
                io.Combo.Output(
                    id="aspect_ratio", display_name="画面比例", options=list(GEMINI_FIXED_RATIOS),
                    tooltip=(
                        "连接「API 图像生成」Gemini 分支的画面比例。输出固定比例，不含 auto。"
                        "分辨率由下游设置，具体比例支持范围取决于模型。"
                    ),
                )
            ],
        )

    @classmethod
    def execute(cls, image):
        validate_parameters(cls, locals())
        images = image if isinstance(image, list) else [image]
        if not images:
            raise ValueError("图像列表为空，请接入一张基准图。")

        ratio = None
        for index, item in enumerate(images, 1):
            if (
                not isinstance(item, torch.Tensor) or item.is_nested or item.ndim != 4
                or 0 in item.shape or item.shape[3] not in (3, 4)
            ):
                raise ValueError(f"第 {index} 项图像须为非空 RGB 或 RGBA 张量 [B,H,W,C]。")
            _, height, width, _ = item.shape
            current = match_gemini_aspect_ratio(width, height)
            if ratio is not None and current != ratio:
                raise ValueError(
                    f"第 1 项图像匹配 {ratio}，第 {index} 项匹配 {current}，请只接入一张基准图。"
                )
            ratio = current
        return io.NodeOutput(ratio)
