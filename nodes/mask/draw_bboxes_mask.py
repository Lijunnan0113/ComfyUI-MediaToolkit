import logging
import math
import zlib

import numpy as np
import torch
from numbers import Real

from comfy_api.latest import io
from PIL import Image, ImageDraw, ImageFont

from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class DrawBBoxesAndMask(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_DrawBBoxesAndMask",
            display_name="边界框绘制与掩码",
            category="MediaToolkit/掩码",
            description="在整批图像上绘制检测框与可选 label/score，并返回框区域 MASK。无图像时以第一组框的最大右下坐标生成黑画布，空框默认为 640×640；单组框广播，逐帧框不足补空。图像经 8 位 RGB 量化，输出 CPU float32。",
            inputs=[
                io.Custom("BOUNDING_BOX").Input(
                    "bboxes",
                    tooltip="BOUNDING_BOX 检测框字典、框列表或逐帧框列表；x/y/width/height 为像素，label/score 可选。",
                    display_name="检测框",
                ),
                io.Image.Input(
                    "image",
                    tooltip="可选 RGB 整批图像，决定输出尺寸与 batch；未连接时生成黑画布，非 RGB 通道不支持。",
                    optional=True,
                    display_name="图像",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="out_image",
                    display_name="检测框图像",
                    tooltip="已绘制检测框和可选标签的整批 RGB 图像，CPU float32 [B,H,W,3]。",
                ),
                io.Mask.Output(
                    id="mask", display_name="掩码", tooltip="对应整批矩形区域二值 MASK，CPU float32 [B,H,W]，框内=1。"
                ),
            ],
        )

    COCO_COLORS = [
        (255, 0, 0),
        (0, 200, 0),
        (0, 0, 255),
        (255, 165, 0),
        (128, 0, 128),
        (0, 255, 255),
        (255, 20, 147),
        (100, 149, 237),
    ]

    @classmethod
    def execute(cls, bboxes, image=None):
        validate_parameters(cls, locals())
        B, bboxes = cls._normalize_bboxes(bboxes, image)
        if image is None:
            # 缺陷修复：负坐标框曾使画布尺寸为负并让 torch.zeros 崩溃；画布至少 1×1。
            max_w = max((int(d["x"] + d["width"]) for frame in bboxes for d in frame), default=640)
            max_h = max((int(d["y"] + d["height"]) for frame in bboxes for d in frame), default=640)
            image = torch.zeros((B, max(1, max_h), max(1, max_w), 3), dtype=torch.float32)
            H, W = (max(1, max_h), max(1, max_w))
        else:
            B_img, H, W, C = image.shape
            if B_img < B:
                image = image.expand(B, H, W, C)
            B = max(B, B_img)
        all_images = []
        all_masks = []
        for i in range(B):
            detections = bboxes[i]
            pil = cls._tensor_to_pil(image[i])
            mask = np.zeros((H, W), dtype=np.float32)
            for d in detections:
                x1 = max(0, int(d["x"]))
                y1 = max(0, int(d["y"]))
                x2 = min(W, int(d["x"] + d["width"]))
                y2 = min(H, int(d["y"] + d["height"]))
                if x2 > x1 and y2 > y1:
                    mask[y1:y2, x1:x2] = 1.0
            if detections:
                pil = cls._draw_bboxes(pil, detections)
            out_img = cls._pil_to_tensor(pil)
            all_images.append(out_img)
            all_masks.append(torch.from_numpy(mask).unsqueeze(0))
        out_images = torch.cat(all_images, dim=0)
        out_masks = torch.cat(all_masks, dim=0)
        return io.NodeOutput(out_images, out_masks)

    @classmethod
    def _normalize_bboxes(cls, bboxes, image):
        B = image.shape[0] if image is not None else 1
        if isinstance(bboxes, dict):
            bboxes = [[bboxes]]
        elif not isinstance(bboxes, list) or not bboxes:
            bboxes = [[]]
        elif isinstance(bboxes[0], dict):
            bboxes = [bboxes]
        elif len(bboxes) > 0 and (not isinstance(bboxes[0], list)):
            bboxes = [bboxes]
        if len(bboxes) == 1:
            bboxes = bboxes * B
        bboxes = (bboxes + [[]] * B)[:B]
        # 审查 M17：检测框字段集中校验——dict、x/y/width/height 为有限实数（布尔除外），
        # 缺字段或非法类型统一抛出含框索引与字段名的错误；合法框语义不变。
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
        return (B, bboxes)

    @classmethod
    def _tensor_to_pil(cls, tensor):
        arr = (tensor.cpu().numpy() * 255).clip(0, 255).astype(np.uint8)
        return Image.fromarray(arr, "RGB")

    @classmethod
    def _pil_to_tensor(cls, pil):
        arr = np.array(pil).astype(np.float32) / 255.0
        return torch.from_numpy(arr).unsqueeze(0)

    @classmethod
    def _draw_bboxes(cls, img, detections):
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("arial.ttf", 16)
        except OSError:
            logger.debug("arial.ttf 不可用，使用 Pillow 默认字体。")
            font = ImageFont.load_default()
        for d in detections:
            x1, y1 = (int(d["x"]), int(d["y"]))
            x2, y2 = (int(d["x"] + d["width"]), int(d["y"] + d["height"]))
            label = d.get("label", "")
            score = d.get("score", 0.0)
            # 审查 L11：hash(str) 跨进程不确定（PYTHONHASHSEED），crc32 稳定。
            color_idx = zlib.crc32(str(label).encode("utf-8")) % len(cls.COCO_COLORS)
            c = cls.COCO_COLORS[color_idx]
            draw.rectangle([x1, y1, x2, y2], outline=c, width=3)
            if label:
                draw.text((x1 + 2, y1 + 2), f"{label} {score:.2f}", fill=c, font=font)
        return img
