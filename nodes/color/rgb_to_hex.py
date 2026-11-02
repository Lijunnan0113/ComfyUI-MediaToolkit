from comfy_api.latest import io

from ...core.validation import validate_parameters


class RGBToHex(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_RGBToHex",
            display_name="RGB 转十六进制",
            category="MediaToolkit/色彩",
            description="将RGB整数输出为大写 #RRGGBB。保留原优先级：rgb_int>0时解码24位整数，否则使用r/g/b；默认rgb_int=0且通道均为255，因此默认输出白色。",
            inputs=[
                io.Int.Input(
                    "rgb_int",
                    display_name="RGB整数",
                    default=0,
                    min=0,
                    max=16777215,
                    step=1,
                    tooltip="0至16777215；大于0时优先拆出RGB通道，等于0时采用可选r/g/b。",
                ),
                io.Int.Input(
                    "r",
                    display_name="红",
                    default=255,
                    min=0,
                    max=255,
                    step=1,
                    optional=True,
                    tooltip="红通道整数0至255，仅rgb_int=0时使用；默认255。",
                ),
                io.Int.Input(
                    "g",
                    display_name="绿",
                    default=255,
                    min=0,
                    max=255,
                    step=1,
                    optional=True,
                    tooltip="绿通道整数0至255，仅rgb_int=0时使用；默认255。",
                ),
                io.Int.Input(
                    "b",
                    display_name="蓝",
                    default=255,
                    min=0,
                    max=255,
                    step=1,
                    optional=True,
                    tooltip="蓝通道整数0至255，仅rgb_int=0时使用；默认255。",
                ),
            ],
            outputs=[
                io.String.Output(
                    id="hex",
                    display_name="十六进制颜色",
                    tooltip="大写字符串#RRGGBB；RGB整数0使用通道值，默认#FFFFFF。",
                )
            ],
        )

    @classmethod
    def execute(cls, rgb_int=0, r=255, g=255, b=255):
        validate_parameters(cls, locals())
        if rgb_int > 0:
            r, g, b = (rgb_int >> 16 & 255, rgb_int >> 8 & 255, rgb_int & 255)
        return io.NodeOutput(f"#{r:02X}{g:02X}{b:02X}")
