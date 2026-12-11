import logging

from comfy_api.latest import io

from ...core.tensors import black_rgb_marker
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class SwitchLabeledImage(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SwitchLabeledImage",
            display_name="带组标识的图像开关",
            category="MediaToolkit/流程",
            description="组标题仅用于日志标识。启用且有图时透传原对象及1，否则输出1×1 RGB黑色标记及0；不改变其他节点组运行状态，保留eager求值。",
            inputs=[
                io.Boolean.Input("enable", display_name="启用", tooltip="True允许有图透传，False生成黑色标记。", default=True),
                io.String.Input(
                    "group_title",
                    display_name="组标题",
                    tooltip="日志中的组标识文本；不会静音同名组。",
                    default="Group",
                    multiline=False,
                    placeholder="输入用于日志标识的组标题",
                ),
                io.Image.Input("image", display_name="图像", tooltip="可选整批图像，原样透传。", optional=True),
            ],
            outputs=[
                io.Image.Output("output", tooltip="原图或黑色标记。"),
                io.Int.Output("state", tooltip="实际透传为1，否则0。"),
            ],
        )

    @classmethod
    def execute(cls, enable, group_title, image=None):
        validate_parameters(cls, locals())
        logger.info("图像组标识 %s：%s", group_title, "启用" if enable else "关闭")
        return (
            io.NodeOutput(image, 1)
            if enable and image is not None
            else io.NodeOutput(black_rgb_marker(), 0)
        )
