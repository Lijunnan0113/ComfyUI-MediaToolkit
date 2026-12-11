import cv2
import numpy as np
from comfy_api.latest import io

from ...core.validation import validate_parameters


class CompareMaskSimilarity(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_CompareMaskSimilarity",
            display_name="掩码相似度对比",
            category="MediaToolkit/掩码",
            description="以 IoU 40%、单向距离变换 40%、Hu 轮廓 20% 综合比较两张掩码。取各输入首张，尺寸不同缩放到较小宽高，再按大于 0.5 二值化。布尔输出在分数低于阈值时为 True，等于或高于时为 False，保留原触发方向。",
            inputs=[
                io.Mask.Input(
                    "mask1", tooltip="第一张掩码，二维或批量取首张，大于 0.5 为前景。", display_name="第一张掩码"
                ),
                io.Mask.Input(
                    "mask2",
                    tooltip="第二张掩码，二维或批量取首张，距离分数计算由 mask1 指向 mask2。",
                    display_name="第二张掩码",
                ),
                io.Float.Input(
                    "threshold",
                    default=95.0,
                    min=0.0,
                    max=100.0,
                    step=0.1,
                    tooltip="触发阈值，百分数 0～100；分数低于阈值输出 True，达到或超过阈值输出 False。",
                    display_name="阈值",
                ),
            ],
            outputs=[
                io.Boolean.Output(
                    id="is_similar",
                    display_name="相似度不足",
                    tooltip="相似度不足触发状态：分数低于阈值为 True，否则 False。",
                ),
                io.Float.Output(
                    id="similarity_score",
                    display_name="相似度分数",
                    tooltip="综合相似度，百分数 0～100；两张全空掩码为 100。",
                ),
            ],
        )

    @classmethod
    def execute(cls, mask1, mask2, threshold):
        validate_parameters(cls, locals())
        if hasattr(mask1, "cpu"):
            mask1_np = mask1.cpu().numpy()
        else:
            mask1_np = np.array(mask1)
        if hasattr(mask2, "cpu"):
            mask2_np = mask2.cpu().numpy()
        else:
            mask2_np = np.array(mask2)
        if len(mask1_np.shape) == 3:
            mask1_np = mask1_np[0]
        if len(mask2_np.shape) == 3:
            mask2_np = mask2_np[0]
        if mask1_np.shape[0] < 1 or mask2_np.shape[0] < 1 or mask1_np.size == 0 or mask2_np.size == 0:
            raise ValueError("相似度比较需要非空二维或三维 MASK")
        # 审查 M16：非有限值在二值化前拒绝——NaN/Inf 曾被 >0.5 比较静默映射为背景/前景，
        # 使两个损坏掩码"完全一致"得到满分。
        if not np.isfinite(mask1_np).all() or not np.isfinite(mask2_np).all():
            raise ValueError("相似度比较的 MASK 只能包含有限数值，不能含 NaN 或 Inf")
        h1, w1 = mask1_np.shape
        h2, w2 = mask2_np.shape
        if h1 != h2 or w1 != w2:
            target_h = min(h1, h2)
            target_w = min(w1, w2)
            mask1_resized = cv2.resize(mask1_np, (target_w, target_h), interpolation=cv2.INTER_NEAREST)
            mask2_resized = cv2.resize(mask2_np, (target_w, target_h), interpolation=cv2.INTER_NEAREST)
        else:
            mask1_resized = mask1_np
            mask2_resized = mask2_np
        binary_mask1 = (mask1_resized > 0.5).astype(np.uint8)
        binary_mask2 = (mask2_resized > 0.5).astype(np.uint8)
        intersection = np.logical_and(binary_mask1, binary_mask2).sum()
        union = np.logical_or(binary_mask1, binary_mask2).sum()
        if union == 0:
            iou_score = 100.0
        else:
            iou_score = intersection / union * 100.0
        dist_transform = cv2.distanceTransform(255 - binary_mask2 * 255, cv2.DIST_L2, 5)
        if binary_mask1.sum() > 0:
            avg_distance = dist_transform[binary_mask1 > 0].mean()
            scale = 5.0
            distance_score = np.exp(-avg_distance / scale) * 100.0
        else:
            distance_score = 100.0 if binary_mask2.sum() == 0 else 0.0
        contours1, _ = cv2.findContours(binary_mask1 * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contours2, _ = cv2.findContours(binary_mask2 * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if len(contours1) > 0 and len(contours2) > 0:
            # 缺陷修复：前景面积 >10 的过滤可能清空候选（小掩码），此前置 0 使
            # 完全相同的小掩码只得到 80 分。候选为空时回退全部轮廓计算 Hu。
            candidates1 = [c for c in contours1 if cv2.contourArea(c) > 10] or list(contours1)
            candidates2 = [c for c in contours2 if cv2.contourArea(c) > 10] or list(contours2)
            hu_scores = []
            for c1 in candidates1:
                hu1 = cv2.HuMoments(cv2.moments(c1))
                hu1 = -np.sign(hu1) * np.log10(np.abs(hu1) + 1e-10)
                best_match = float("inf")
                for c2 in candidates2:
                    hu2 = cv2.HuMoments(cv2.moments(c2))
                    hu2 = -np.sign(hu2) * np.log10(np.abs(hu2) + 1e-10)
                    distance = np.linalg.norm(hu1 - hu2)
                    best_match = min(best_match, distance)
                if best_match < float("inf"):
                    hu_scores.append(best_match)
            if len(hu_scores) > 0:
                avg_hu_distance = np.mean(hu_scores)
                contour_score = np.exp(-avg_hu_distance / 2.0) * 100.0
            else:
                contour_score = 0.0
        else:
            contour_score = 100.0 if len(contours1) == 0 and len(contours2) == 0 else 0.0
        similarity_score = iou_score * 0.4 + distance_score * 0.4 + contour_score * 0.2
        similarity_score = max(0.0, min(100.0, similarity_score))
        is_similar = bool(similarity_score < threshold)
        return io.NodeOutput(is_similar, similarity_score)
