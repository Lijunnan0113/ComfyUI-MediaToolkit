from comfy_api.latest import io

from ...core.color import correct_white_balance
from ...core.validation import validate_parameters


class ApplyWhiteBalance(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ApplyWhiteBalance",
            display_name="应用白平衡校正",
            category="MediaToolkit/色彩",
            description="在线性 sRGB 空间应用同包计算节点的版本化3×3白平衡矩阵，再编码回sRGB。取首帧，保持内部 uint8量化；拒绝空间或基函数不明的旧矩阵，RGBA丢弃alpha。",
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="待校正 IMAGE，仅首帧；RGBA/灰度转为uint8 RGB。",
                ),
                io.String.Input(
                    "white_balance_matrix",
                    display_name="白平衡矩阵",
                    default="",
                    multiline=True,
                    tooltip="连接计算白平衡矩阵的JSON STRING，必须声明线性sRGB、一阶有序RGB基函数及有限3×3系数。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="corrected_image",
                    display_name="校正图像",
                    tooltip="单帧 CPU float32 RGB IMAGE，0至1，尺寸保持首帧输入。",
                )
            ],
        )

    @classmethod
    def execute(cls, image, white_balance_matrix):
        # 审查 L8：与全包其他节点对齐，参数校验入口统一。
        validate_parameters(cls, locals())
        return io.NodeOutput(correct_white_balance(image, white_balance_matrix))
