from comfy_api.latest import io

from ...core.color import correct_color_image
from ...core.validation import validate_parameters


class ApplyColorCorrection(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ApplyColorCorrection",
            display_name="应用色彩校正",
            category="MediaToolkit/色彩",
            description="将同包计算节点的版本化 Finlayson 2015 矩阵应用到首帧。保持 uint8 RGB 量化和 sRGB 编码空间；严格核对空间、基函数、维度及有限数值，不猜测旧 JSON。RGBA 丢弃 alpha，输出单帧 CPU float32。",
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="待校正 IMAGE；取首帧，RGB/RGBA/灰度转为 uint8 RGB。",
                ),
                io.String.Input(
                    "correction_matrix",
                    display_name="校正矩阵",
                    default="",
                    multiline=True,
                    tooltip="连接计算色卡校正矩阵的 JSON STRING；旧协议或身份不明的矩阵需重新计算。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="corrected_image",
                    display_name="校正图像",
                    tooltip="单帧 CPU float32 RGB IMAGE，值截到0至1；保持原首帧尺寸。",
                )
            ],
        )

    @classmethod
    def execute(cls, image, correction_matrix):
        # 审查 L8：与全包其他节点对齐，参数校验入口统一。
        validate_parameters(cls, locals())
        return io.NodeOutput(correct_color_image(image, correction_matrix))
