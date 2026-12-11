import logging

import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class SwitchImageWithState(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SwitchImageWithState",
            display_name="图像开关与状态",
            category="MediaToolkit/流程",
            description="启用且有图时透传整批图像并输出ON、1；否则输出CPU float32的1×1 RGB黑色标记及OFF、0。不能静音上游节点。",
            inputs=[
                io.Boolean.Input("enable", display_name="启用", tooltip="True启用；False输出黑色标记与关闭状态。", default=True),
                io.Image.Input("image", display_name="图像", tooltip="可选图像；缺图时即使启用也输出关闭状态。", optional=True),
            ],
            outputs=[
                io.Image.Output("output", tooltip="原图或黑色标记。"),
                io.String.Output("state_str", tooltip="开启为ON，否则OFF。"),
                io.Int.Output("state_int", tooltip="开启为1，否则0。"),
            ],
        )

    @classmethod
    def execute(cls, enable, image=None):
        validate_parameters(cls, locals())
        return (
            io.NodeOutput(image, "ON", 1)
            if enable and image is not None
            else io.NodeOutput(torch.zeros((1, 1, 1, 3), dtype=torch.float32), "OFF", 0)
        )
