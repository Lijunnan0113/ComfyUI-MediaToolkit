"""PSD 背景配置节点（旧 HAIGC_PSD_Background，haigc_psd.py:2410-2437）。"""

from comfy_api.latest import io

from ...core.psd_layers import PSD_BG_CONFIG
from ...core.validation import validate_parameters


class PSDBackground(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_PSDBackground",
            display_name="配置PSD背景",
            category="MediaToolkit/PSD",
            description="生成保存PSD时使用的背景配置：纯色或图像背景，可设置不透明度、锁定与适应模式。输出供「保存PSD文件」的背景配置端口使用；颜色为#RRGGBB，非法颜色在保存时回退白色。实际PSD合成效果待用户宿主验证。",
            inputs=[
                io.String.Input(
                    "color",
                    display_name="颜色",
                    default="#FFFFFF",
                    tooltip="背景颜色，#RRGGBB 十六进制格式，默认白色#FFFFFF；无图像背景时用于生成纯色背景。",
                ),
                io.Int.Input(
                    "opacity",
                    display_name="不透明度",
                    default=100,
                    min=0,
                    max=100,
                    step=1,
                    tooltip="背景不透明度百分比，0～100；保存时换算为PSD图层不透明度。",
                ),
                io.Boolean.Input(
                    "locked",
                    display_name="锁定",
                    default=True,
                    tooltip="True=保存时锁定Background图层（透明保护+全锁标记）；False=不锁定。",
                ),
                io.Combo.Input(
                    "adapt_mode",
                    display_name="适应模式",
                    options=["背景适应图层(居中)", "背景适应图层(拉伸)", "图层适应背景(居中)"],
                    default="背景适应图层(居中)",
                    tooltip="背景与图层尺寸关系：背景适应图层(居中)=背景等比放大后中心裁剪到画布；背景适应图层(拉伸)=背景拉伸到画布尺寸；图层适应背景(居中)=图层组整体等比缩放并居中到背景。",
                ),
                io.Image.Input(
                    "image",
                    display_name="图像",
                    optional=True,
                    tooltip="可选背景图像；不连接时使用纯色背景。保存端取该图像批量的首张。",
                ),
            ],
            outputs=[
                PSD_BG_CONFIG.Output("bg_config", display_name="背景配置", tooltip="背景配置字典，供保存PSD文件的背景配置端口。"),
            ],
        )

    @classmethod
    def execute(cls, color, opacity, locked, adapt_mode, image=None):
        validate_parameters(cls, locals())
        return io.NodeOutput(
            {
                "image": image,
                "color": color,
                "opacity": opacity,
                "locked": locked,
                "adapt_mode": adapt_mode,
            }
        )
