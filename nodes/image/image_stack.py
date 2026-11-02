import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.tensors import first_image_float32
from ...core.validation import validate_parameters


class StackImagesVertically(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_StackImagesVertically",
            display_name="图像纵向拼接",
            category="MediaToolkit/图像",
            description="读取前 num_slots 个可选图像槽，每槽仅取首帧，跳过未连接槽，按比例统一宽度后从上到下拼接。丢弃 alpha，输出 CPU float32；全空返回 1×1 RGB 黑色标记和计数 0。 保留 Lanczos4 插值，强边缘缩放后可能产生小于0或大于1的数值，不自动裁剪。",
            inputs=[
                io.Int.Input(
                    "num_slots",
                    default=2,
                    min=2,
                    max=10,
                    step=1,
                    tooltip="读取前几个输入槽，2～10；其余已连接输入仍按宿主 eager 规则求值。",
                    display_name="读取输入槽数",
                ),
                io.Combo.Input(
                    "width_mode",
                    options=["max", "min", "first"],
                    default="max",
                    tooltip="max=统一到最宽图；min=统一到最窄图；first=统一到第一个有效输入的宽度。",
                    display_name="宽度对齐方式",
                ),
                io.Image.Input(
                    "image_1",
                    tooltip="第 1 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像1",
                ),
                io.Image.Input(
                    "image_2",
                    tooltip="第 2 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像2",
                ),
                io.Image.Input(
                    "image_3",
                    tooltip="第 3 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像3",
                ),
                io.Image.Input(
                    "image_4",
                    tooltip="第 4 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像4",
                ),
                io.Image.Input(
                    "image_5",
                    tooltip="第 5 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像5",
                ),
                io.Image.Input(
                    "image_6",
                    tooltip="第 6 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像6",
                ),
                io.Image.Input(
                    "image_7",
                    tooltip="第 7 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像7",
                ),
                io.Image.Input(
                    "image_8",
                    tooltip="第 8 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像8",
                ),
                io.Image.Input(
                    "image_9",
                    tooltip="第 9 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像9",
                ),
                io.Image.Input(
                    "image_10",
                    tooltip="第 10 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。",
                    optional=True,
                    display_name="图像10",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="stacked",
                    display_name="拼接图像",
                    tooltip="纵向拼接 RGB 图像，CPU float32 [1,H,W,3]；全空为 1×1 黑图。 强边缘缩放可能超出[0,1]，保留原插值值。",
                ),
                io.Int.Output(id="count", display_name="有效图像数", tooltip="实际参与拼接的有效输入槽数量。"),
            ],
        )

    @classmethod
    def execute(cls, num_slots, width_mode, **kwargs):
        validate_parameters(cls, locals())
        images = []
        for i in range(1, num_slots + 1):
            img = kwargs.get(f"image_{i}")
            if img is not None:
                arr = first_image_float32(img, rgb_only=True)
                images.append(arr)
        if not images:
            marker = torch.zeros((1, 1, 1, 3), dtype=torch.float32)
            return io.NodeOutput(marker, 0)
        if len(images) == 1:
            out = torch.from_numpy(images[0].astype(np.float32)).unsqueeze(0)
            return io.NodeOutput(out, 1)
        widths = [im.shape[1] for im in images]
        if width_mode == "max":
            target_w = max(widths)
        elif width_mode == "min":
            target_w = min(widths)
        else:
            target_w = widths[0]
        resized = []
        for im in images:
            h, w = im.shape[:2]
            if w != target_w:
                scale = target_w / w
                new_h = max(1, round(h * scale))
                im = cv2.resize(im, (target_w, new_h), interpolation=cv2.INTER_LANCZOS4)
            resized.append(im)
        stacked = np.vstack(resized)
        out = torch.from_numpy(stacked.astype(np.float32)).unsqueeze(0)
        return io.NodeOutput(out, len(images))
