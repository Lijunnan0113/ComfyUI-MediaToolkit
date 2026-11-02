import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters


class ExpandMaskDirections(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ExpandMaskDirections",
            display_name="定向扩展掩码",
            category="MediaToolkit/掩码",
            description="按左、右、上、下像素数对整批掩码做定向最大值扩展。使用原掩码定义准确距离，超出画布的部分裁掉；保留 MASK 的 dtype、设备与批量形状。",
            inputs=[
                io.Mask.Input("mask", tooltip="批量掩码 [B,H,W]，整批处理，保留值及 dtype/设备。", display_name="掩码"),
                io.Int.Input(
                    "left",
                    default=0,
                    min=0,
                    max=200,
                    step=1,
                    tooltip="向左扩展像素数，0=不扩展，范围 0～200。",
                    display_name="向左扩展",
                ),
                io.Int.Input(
                    "right",
                    default=0,
                    min=0,
                    max=200,
                    step=1,
                    tooltip="向右扩展像素数，0=不扩展，范围 0～200。",
                    display_name="向右扩展",
                ),
                io.Int.Input(
                    "top",
                    default=0,
                    min=0,
                    max=200,
                    step=1,
                    tooltip="向上扩展像素数，0=不扩展，范围 0～200。",
                    display_name="向上扩展",
                ),
                io.Int.Input(
                    "bottom",
                    default=0,
                    min=0,
                    max=200,
                    step=1,
                    tooltip="向下扩展像素数，0=不扩展，范围 0～200。",
                    display_name="向下扩展",
                ),
            ],
            outputs=[
                io.Mask.Output(
                    id="mask", display_name="掩码", tooltip="准确四向扩展后的整批掩码，与输入形状/dtype/设备一致。"
                )
            ],
        )

    @classmethod
    def execute(cls, mask, left, right, top, bottom):
        validate_parameters(cls, locals())
        if mask.ndim != 3 or mask.numel() == 0:
            raise ValueError("定向扩展需要非空批量 MASK [B,H,W]。")
        height, width = mask.shape[-2:]
        horizontal = mask.clone()
        for distance in range(1, min(left, width - 1) + 1):
            horizontal[:, :, : width - distance] = torch.maximum(
                horizontal[:, :, : width - distance], mask[:, :, distance:]
            )
        for distance in range(1, min(right, width - 1) + 1):
            horizontal[:, :, distance:] = torch.maximum(horizontal[:, :, distance:], mask[:, :, : width - distance])
        result = horizontal.clone()
        for distance in range(1, min(top, height - 1) + 1):
            result[:, : height - distance, :] = torch.maximum(
                result[:, : height - distance, :], horizontal[:, distance:, :]
            )
        for distance in range(1, min(bottom, height - 1) + 1):
            result[:, distance:, :] = torch.maximum(result[:, distance:, :], horizontal[:, : height - distance, :])
        return io.NodeOutput(result)
