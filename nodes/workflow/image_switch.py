import logging

from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class SelectPresentImage(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SelectPresentImage",
            display_name="优先选择已连接图像",
            category="MediaToolkit/流程",
            description="A存在时透传A，否则透传B，保留原对象、批量、通道和设备。上游仍按eager规则求值。",
            inputs=[
                io.Image.Input("image_b", display_name="图像B", tooltip="备用图像B，A不存在时透传。"),
                io.Image.Input("image_a", display_name="图像A", tooltip="可选优先图像A；未连接时使用B。", optional=True),
            ],
            outputs=[io.Image.Output("output", tooltip="选择后的原始图像。")],
        )

    @classmethod
    def execute(cls, image_b, image_a=None):
        validate_parameters(cls, locals())
        return io.NodeOutput(image_a if image_a is not None else image_b)
