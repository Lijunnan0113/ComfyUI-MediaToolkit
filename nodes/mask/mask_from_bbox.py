import math
from numbers import Real

import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.validation import validate_parameters


class CreateMaskFromBBoxes(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_CreateMaskFromBBoxes",
            display_name="边界框生成掩码",
            category="MediaToolkit/掩码",
            description="按检测框生成与整批图像对应的矩形 MASK，1=框内。支持单框字典、框列表及逐帧框列表；单组框广播到整批，多组不足补空、超出截断。坐标四舍五入并裁剪到画布，输出 CPU float32。",
            inputs=[
                io.Image.Input("image", tooltip="图像批量 [B,H,W,C]，仅用批量和尺寸。", display_name="图像"),
                io.Custom("BBOX").Input(
                    "bboxes",
                    tooltip="BBOX 检测框：字典、框列表或逐帧框列表，字段 x/y/width/height，label 可选；坐标为像素。",
                    display_name="检测框",
                ),
                io.String.Input(
                    "class_name",
                    default="",
                    multiline=False,
                    tooltip="类别 label 精确筛选，去除首尾空格；空字符串=保留全部。",
                    optional=True,
                    display_name="类别筛选",
                ),
                io.Boolean.Input(
                    "fill_holes",
                    default=True,
                    tooltip="True=按外部轮廓填充内部空洞；False=保留矩形并集原形状。",
                    optional=True,
                    display_name="填充空洞",
                ),
            ],
            outputs=[
                io.Mask.Output(
                    id="mask", display_name="掩码", tooltip="与图像整批对应的二值 MASK，CPU float32 [B,H,W]，框内为 1。"
                )
            ],
        )

    @classmethod
    def execute(cls, image, bboxes, class_name="", fill_holes=True):
        validate_parameters(cls, locals())
        if hasattr(image, "cpu"):
            image = image.cpu()
        img_np = image.numpy()
        B, H, W, C = img_np.shape
        if isinstance(bboxes, dict):
            bboxes = [[bboxes]]
        elif not isinstance(bboxes, list) or not bboxes:
            bboxes = [[]]
        elif isinstance(bboxes[0], dict):
            bboxes = [bboxes]
        if len(bboxes) == 1:
            bboxes = bboxes * B
        bboxes = (bboxes + [[]] * B)[:B]
        # 审查 M17：拒绝 NaN/Inf 框（不能仅依赖 float() 隐式转换）；复用绘制节点的校验规则。
        for frame_index, frame in enumerate(bboxes):
            for box_index, box in enumerate(frame):
                if not isinstance(box, dict):
                    raise ValueError(f"检测框[{frame_index}][{box_index}]必须是对象，实际 {type(box).__name__}")
                for field_name in ("x", "y", "width", "height"):
                    if field_name not in box:
                        raise ValueError(f"检测框[{frame_index}][{box_index}]缺少字段 {field_name}")
                    value = box[field_name]
                    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
                        raise ValueError(
                            f"检测框[{frame_index}][{box_index}]的 {field_name} 必须是有限数值，实际 {value!r}"
                        )
        if class_name and class_name.strip():
            filtered = []
            for frame_bboxes in bboxes:
                filtered.append([b for b in frame_bboxes if b.get("label", "") == class_name.strip()])
            bboxes = filtered
        mask_batch = []
        for b in range(B):
            mask = np.zeros((H, W), dtype=np.uint8)
            for det in bboxes[b]:
                x = float(det.get("x", 0))
                y = float(det.get("y", 0))
                bw = float(det.get("width", 0))
                bh = float(det.get("height", 0))
                x1 = round(x)
                y1 = round(y)
                x2 = round(x + bw)
                y2 = round(y + bh)
                x1 = max(0, min(W, x1))
                y1 = max(0, min(H, y1))
                x2 = max(0, min(W, x2))
                y2 = max(0, min(H, y2))
                if x2 > x1 and y2 > y1:
                    mask[y1:y2, x1:x2] = 255
            if fill_holes:
                contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                filled = np.zeros_like(mask)
                cv2.drawContours(filled, contours, -1, 255, thickness=cv2.FILLED)
                mask = filled
            mask_float = mask.astype(np.float32) / 255.0
            mask_batch.append(mask_float)
        mask_tensor = torch.from_numpy(np.stack(mask_batch, axis=0)).float()
        return io.NodeOutput(mask_tensor)
