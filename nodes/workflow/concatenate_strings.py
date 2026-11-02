from comfy_api.latest import io

from ...core.validation import validate_parameters


class ConcatenateStrings(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ConcatenateStrings",
            display_name="拼接文本",
            category="MediaToolkit/流程",
            description="按第一段文本、分隔符、第二段文本的顺序拼接，保留空白和空文本。各输入必须是文本；宿主列表按正常逐项求值处理。",
            inputs=[
                io.String.Input(
                    "string1",
                    display_name="第一段文本",
                    default="",
                    multiline=False,
                    tooltip="第一段文本，保留原始空白。",
                ),
                io.String.Input(
                    "string2",
                    display_name="第二段文本",
                    default="",
                    multiline=False,
                    tooltip="第二段文本，保留原始空白。",
                ),
                io.String.Input(
                    "separator",
                    display_name="分隔符",
                    default="",
                    multiline=False,
                    tooltip="插入两段文本之间的分隔符；为空时直接连接。",
                ),
            ],
            outputs=[
                io.String.Output(
                    "concatenated_string", display_name="拼接结果", tooltip="第一段文本、分隔符和第二段文本组成的结果。"
                )
            ],
        )

    @classmethod
    def execute(cls, string1, string2, separator):
        validate_parameters(cls, locals())
        return io.NodeOutput(separator.join((string1, string2)))
