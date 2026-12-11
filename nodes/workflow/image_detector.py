import logging

from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class SelectImageWithPresence(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SelectImageWithPresence",
            display_name="图像选择与存在检测",
            category="MediaToolkit/流程",
            description="A存在时输出A与True，否则输出B与False。保留原对象与批量，上游eager求值。",
            inputs=[
                io.Image.Input("image_b", display_name="图像B", tooltip="A不存在时使用的备用图像B。"),
                io.Image.Input("image_a", display_name="图像A", tooltip="可选优先图像A。", optional=True),
            ],
            outputs=[
                io.Image.Output("output", tooltip="选择后的原始图像。"),
                io.Boolean.Output("has_a", tooltip="A存在为True，否则为False。"),
            ],
        )

    @classmethod
    def execute(cls, image_b, image_a=None):
        validate_parameters(cls, locals())
        return io.NodeOutput(image_a, True) if image_a is not None else io.NodeOutput(image_b, False)
