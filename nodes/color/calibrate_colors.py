from comfy_api.latest import io

from ...core.color import calibrate_colors
from ...core.validation import validate_parameters


class CalibrateColorsFromReference(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_CalibrateColorsFromReference",
            display_name="参考图色彩校准",
            category="MediaToolkit/色彩",
            description="用参考图统计校准目标首帧。保留 uint8/LAB路径、四种机器选项及首帧规则；参考图缩到目标尺寸，MASK取首张并最近邻缩放，1应用校准、0保留目标，输出单帧CPU float32 RGB。",
            inputs=[
                io.Image.Input(
                    "reference",
                    display_name="参考图",
                    tooltip="参考 IMAGE，仅取首帧；尺寸不同以INTER_AREA缩到目标尺寸，RGBA丢弃alpha。",
                ),
                io.Image.Input(
                    "target",
                    display_name="目标图",
                    tooltip="待校准 IMAGE，仅首帧，内部按uint8 RGB计算；输出保持此图尺寸。",
                ),
                io.Combo.Input(
                    "method",
                    display_name="方法",
                    options=[
                        "reinhard_lab",
                        "histogram_match",
                        "linear_correct",
                        "wavelet",
                    ],
                    default="reinhard_lab",
                    tooltip="reinhard_lab：LAB均值和标准差迁移；histogram_match：逐像素LAB经验CDF匹配；linear_correct：原RGB线性统计变换；wavelet：原高斯/拉普拉斯多频层统计迁移。",
                ),
                io.Float.Input(
                    "strength",
                    display_name="强度",
                    default=1.0,
                    min=0.0,
                    max=1.0,
                    step=0.05,
                    tooltip="0至1：0保留原方法路径中的目标图，1完全应用统计变换；中间值按原uint8混合规则。",
                ),
                io.Mask.Input(
                    "mask",
                    display_name="掩码",
                    optional=True,
                    tooltip="可选 MASK，取首张并最近邻缩到目标尺寸；1应用，0保留原图，中间值混合。未连接时全图应用。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="calibrated_image",
                    display_name="校准图像",
                    tooltip="单帧CPU float32 RGB IMAGE，0至1；经原内部uint8量化和掩码混合。",
                )
            ],
        )

    @classmethod
    def execute(cls, reference, target, method="reinhard_lab", strength=1.0, mask=None):
        validate_parameters(cls, locals())
        return io.NodeOutput(*calibrate_colors(reference, target, mask, method, strength))
