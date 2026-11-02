import logging

import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class MarkOptionalImage(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_MarkOptionalImage",
            display_name="可选图像与有效性",
            category="MediaToolkit/流程",
            description="有输入时透传整个图像批量；缺输入时输出CPU float32的1×1 RGB黑色标记和False、0。标记不含透明通道，不阻断上游。",
            inputs=[
                io.Image.Input("image", tooltip="可选图像；有输入原样透传，无输入生成黑色标记。", optional=True),
            ],
            outputs=[
                io.Image.Output("image_out", tooltip="原图或1×1 RGB黑色标记。"),
                io.String.Output("is_valid_str", tooltip="有效为字符串True，无效为False。"),
                io.Int.Output("is_valid_int", tooltip="有效为1，无效为0。"),
            ],
        )

    @classmethod
    def execute(cls, image=None):
        validate_parameters(cls, locals())
        return (
            io.NodeOutput(image, "True", 1)
            if image is not None
            else io.NodeOutput(torch.zeros((1, 1, 1, 3), dtype=torch.float32), "False", 0)
        )
