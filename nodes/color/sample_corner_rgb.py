from comfy_api.latest import io

from ...core.validation import validate_parameters

# 角点采样窗口尺寸（像素）；原行内重复魔法数字 30 具名化（审查 L4，数值不变）。
CORNER_SAMPLE_SIZE = 30


class SampleCornerRGB(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SampleCornerRGB",
            display_name="左上角采样 RGB",
            category="MediaToolkit/色彩",
            description="计算首帧左上角30×30像素的RGB均值；小图取可用区域，RGBA忽略alpha。直接保留输入tensor均值精度，四舍五入为0至255整数，输出依次R、G、B。",
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="非空IMAGE [B,H,W,C]；仅首帧，至少3个RGB通道，采样最多30×30像素。",
                )
            ],
            outputs=[
                io.Int.Output(
                    id="R",
                    display_name="红",
                    tooltip="首帧左上角区域红通道均值，四舍五入并截到0至255。",
                ),
                io.Int.Output(
                    id="G",
                    display_name="绿",
                    tooltip="首帧左上角区域绿通道均值，四舍五入并截到0至255。",
                ),
                io.Int.Output(
                    id="B",
                    display_name="蓝",
                    tooltip="首帧左上角区域蓝通道均值，四舍五入并截到0至255。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image):
        validate_parameters(cls, locals())
        if image.ndim != 4 or image.shape[0] < 1 or image.shape[1] < 1 or (image.shape[2] < 1) or (image.shape[3] < 3):
            raise ValueError("采样图像必须包含非空首帧及至少三个RGB通道")
        first = image[0]
        average = first[: min(CORNER_SAMPLE_SIZE, first.shape[0]), : min(CORNER_SAMPLE_SIZE, first.shape[1])].mean(dim=(0, 1))
        return io.NodeOutput(*(min(255, max(0, round(average[channel].item() * 255))) for channel in range(3)))
