import torch
from comfy_api.latest import io

from ...core.tensors import require_normalized_tensor


class DetectWhiteMaskPixel(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_DetectWhiteMaskPixel",
            display_name="检测掩码白色像素",
            category="MediaToolkit/掩码",
            description=(
                "检查整张或整个批次掩码是否含白色像素。输入为非空二维 [H,W] 或三维 [B,H,W] "
                "浮点张量，所有值须有限且位于 [0,1]。整个输入的最大值大于或等于 1 时输出整数 1，"
                "否则输出 2；此结果表示像素内容，不表示是否连接了掩码。"
            ),
            inputs=[
                io.Mask.Input(
                    "mask",
                    display_name="掩码",
                    tooltip="非空二维或三维浮点掩码，范围 [0,1]；检查所有批次，任意像素达到 1 即为白色。",
                ),
            ],
            outputs=[
                io.Int.Output(
                    id="result",
                    display_name="检测结果",
                    tooltip="整个输入最大值 >=1 返回 1，否则返回 2；全黑、半灰和未达到 1 的掩码均返回 2。",
                ),
            ],
        )

    @classmethod
    def execute(cls, mask):
        require_normalized_tensor(mask, "掩码", (2, 3))
        return io.NodeOutput(1 if bool(torch.max(mask) >= 1.0) else 2)
