import logging

from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class SelectNonemptyText(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SelectNonemptyText",
            display_name="优先选择非空文本",
            category="MediaToolkit/流程",
            description="A包含非空白字符时返回原始A文本，否则返回B；不剥离输出内容中的空格。不使用lazy求值。",
            inputs=[
                io.String.Input(
                    "text_b",
                    display_name="文本B",
                    tooltip="A无有效内容时输出的备用文本。",
                    default="",
                    multiline=True,
                    placeholder="保底文本（A为空时输出）",
                ),
                io.String.Input(
                    "text_a",
                    display_name="文本A",
                    tooltip="优先文本A；空字符串或全空白时回退B。",
                    optional=True,
                    default="",
                    multiline=True,
                    placeholder="优先文本（有内容时输出）",
                ),
            ],
            outputs=[io.String.Output("text", tooltip="被选文本，保留原始空白。")],
        )

    @classmethod
    def execute(cls, text_b, text_a=""):
        validate_parameters(cls, locals())
        return io.NodeOutput(text_a if text_a and text_a.strip() else text_b)
