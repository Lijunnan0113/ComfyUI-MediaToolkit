from comfy_api.latest import io

from ...core.color import match_neutral_colors
from ...core.validation import validate_parameters


class MatchNeutralColors(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_MatchNeutralColors",
            display_name="中性区域色彩匹配",
            category="MediaToolkit/色彩",
            description="从源图与参考图首帧的近中性像素计算线性RGB对角增益，同步匹配白平衡和曝光。保留uint8输入/输出量化及采样规则；中性样本不足时选择通道偏差最小的候选像素。输出图像、增益JSON和匹配信息。",
            inputs=[
                io.Image.Input(
                    "source_image",
                    display_name="源图",
                    tooltip="待匹配 IMAGE，仅首帧；内部uint8 RGB量化，RGBA丢弃alpha。",
                ),
                io.Image.Input(
                    "reference_image",
                    display_name="参考图",
                    tooltip="提供近中性颜色与曝光参照的IMAGE，仅首帧；不要求与源图尺寸一致。",
                ),
                io.Float.Input(
                    "neutral_threshold",
                    display_name="中性阈值",
                    default=12.0,
                    min=3.0,
                    max=40.0,
                    step=1.0,
                    tooltip="3至40：在线性RGB计算通道标准差并与此值/255比较；越小越严格。候选不足100时沿用最小偏差采样。",
                ),
                io.Float.Input(
                    "sample_ratio",
                    display_name="采样比例",
                    default=1.0,
                    min=0.05,
                    max=1.0,
                    step=0.05,
                    tooltip="0.05至1：1使用原尺寸；小于1用INTER_AREA缩放，保留每边至少100像素的原规则，因此小图可能放大，统计会随采样变化。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="matched_image",
                    display_name="匹配图像",
                    tooltip="源图尺寸的单帧CPU float32 RGB IMAGE，0至1，经线性增益和uint8量化。",
                ),
                io.String.Output(
                    id="gain_matrix",
                    display_name="增益信息",
                    tooltip="原参考匹配诊断JSON，含对角矩阵和各通道增益；用于说明，不作为版本化白平衡矩阵输入。",
                ),
                io.String.Output(
                    id="match_info",
                    display_name="匹配统计",
                    tooltip="线性中性RGB均值、样本数量、曝光变化百分数和匹配误差JSON。",
                ),
            ],
        )

    @classmethod
    def execute(cls, source_image, reference_image, neutral_threshold=12.0, sample_ratio=1.0):
        validate_parameters(cls, locals())
        return io.NodeOutput(*match_neutral_colors(source_image, reference_image, neutral_threshold, sample_ratio))
