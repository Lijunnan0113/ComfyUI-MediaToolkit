import logging

import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class MarkOptionalMask(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_MarkOptionalMask",
            display_name="可选掩码与有效性",
            category="MediaToolkit/流程",
            description="有输入时透传原掩码与批量；缺输入时输出CPU float32的1×1零掩码和False、0。上游eager求值。",
            inputs=[
                io.Mask.Input("mask", tooltip="可选掩码；有输入原样透传，无输入为零标记。", optional=True),
            ],
            outputs=[
                io.Mask.Output("mask_out", tooltip="原掩码或1×1零掩码。"),
                io.String.Output("is_valid_str", tooltip="有效为字符串True，无效为False。"),
                io.Int.Output("is_valid_int", tooltip="有效为1，无效为0。"),
            ],
        )

    @classmethod
    def execute(cls, mask=None):
        validate_parameters(cls, locals())
        return (
            io.NodeOutput(mask, "True", 1)
            if mask is not None
            else io.NodeOutput(torch.zeros((1, 1, 1), dtype=torch.float32), "False", 0)
        )
