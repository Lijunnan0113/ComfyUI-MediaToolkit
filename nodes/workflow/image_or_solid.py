import logging

import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class UseImageOrSolidColor(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_UseImageOrSolidColor",
            display_name="图像或纯色背景",
            category="MediaToolkit/流程",
            description="有图时透传原图及完整批量；无图时生成指定尺寸的单张CPU float32 RGB纯色图，范围[0,1]。输出只有一个IMAGE，上游eager求值。",
            inputs=[
                io.Int.Input("width", display_name="宽度", tooltip="无图生成宽度，像素，1～8192。", default=512, min=1, max=8192, step=1),
                io.Int.Input("height", display_name="高度", tooltip="无图生成高度，像素，1～8192。", default=512, min=1, max=8192, step=1),
                io.Int.Input("r", display_name="红", tooltip="红色分量，整数0～255。", default=255, min=0, max=255, step=1),
                io.Int.Input("g", display_name="绿", tooltip="绿色分量，整数0～255。", default=255, min=0, max=255, step=1),
                io.Int.Input("b", display_name="蓝", tooltip="蓝色分量，整数0～255。", default=255, min=0, max=255, step=1),
                io.Image.Input("image", display_name="图像", tooltip="可选图像；存在时忽略纯色生成参数并透传。", optional=True),
            ],
            outputs=[io.Image.Output("output", tooltip="原图或单张RGB纯色背景。")],
        )

    @classmethod
    def execute(cls, width, height, r, g, b, image=None):
        validate_parameters(cls, locals())
        if image is not None:
            return io.NodeOutput(image)
        color = torch.tensor([r, g, b], dtype=torch.float32) / 255.0
        return io.NodeOutput(color.expand(1, height, width, 3).clone())
