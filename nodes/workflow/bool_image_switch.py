import logging

from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class SelectImageByBoolean(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SelectImageByBoolean",
            display_name="按布尔值选择图像",
            category="MediaToolkit/流程",
            description="True选择A，False选择B。透传原图、完整批量、通道、设备；A和B的上游均保持eager求值。",
            inputs=[
                io.Image.Input("image_a", display_name="图像A", tooltip="switch=True时选择的图像A。"),
                io.Image.Input("image_b", display_name="图像B", tooltip="switch=False时选择的图像B。"),
                io.Boolean.Input("switch", display_name="开关", tooltip="True选A；False选B。", default=True),
            ],
            outputs=[io.Image.Output("output", tooltip="选中的原始图像。")],
        )

    @classmethod
    def execute(cls, image_a, image_b, switch):
        validate_parameters(cls, locals())
        return io.NodeOutput(image_a if switch else image_b)
