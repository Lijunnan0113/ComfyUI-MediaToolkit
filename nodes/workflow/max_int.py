import logging

from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class MaxIntegers(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_MaxIntegers",
            display_name="取较大整数",
            category="MediaToolkit/流程",
            description="返回两个非负整数中较大的值。整数精确输出，无图像批处理。",
            inputs=[
                io.Int.Input("a", display_name="第一个整数", tooltip="第一个整数，范围0～999999999。", default=0, min=0, max=999999999, step=1),
                io.Int.Input("b", display_name="第二个整数", tooltip="第二个整数，范围0～999999999。", default=0, min=0, max=999999999, step=1),
            ],
            outputs=[io.Int.Output(id="INT", display_name="较大值", tooltip="两个整数的较大值。")],
        )

    @classmethod
    def execute(cls, a, b):
        validate_parameters(cls, locals())
        return io.NodeOutput(max(a, b))
