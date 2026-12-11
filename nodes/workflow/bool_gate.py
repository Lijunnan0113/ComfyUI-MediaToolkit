import logging

from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class ReturnImageWhenEnabled(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ReturnImageWhenEnabled",
            display_name="条件图像透传",
            category="MediaToolkit/流程",
            description="启用且有图时原样透传整个批量，否则输出实际None。保留eager求值；None不是执行阻断，下游需处理空值。",
            inputs=[
                io.Boolean.Input("enable", display_name="启用", tooltip="True允许透传，False输出None。", default=True),
                io.Image.Input("image", display_name="图像", tooltip="可选整批图像；缺输入时输出None。", optional=True),
            ],
            outputs=[io.Image.Output("output", tooltip="原图或实际None。")],
        )

    @classmethod
    def execute(cls, enable, image=None):
        validate_parameters(cls, locals())
        return io.NodeOutput(image if enable and image is not None else None)
