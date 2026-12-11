"""色卡/灰阶卡的几何检测与采样（M3 拆分，2026-12-11）：四边形检测、角点排序、
网格采样、灰阶条带检测与调试绘制；无统计迁移与矩阵协议逻辑。"""
from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np


logger = logging.getLogger(__name__)

CHART_RESOURCE = Path(__file__).resolve().parents[1] / "resources" / "color_charts" / "CC24_sRGB_finlayson2015.npy"

GRAY_PRESET = np.array(
    [[242, 242, 242], [218, 218, 218], [192, 192, 192], [166, 166, 166], [138, 138, 138], [112, 112, 112]],
    dtype=np.float64,
)
# 源采样有效下限（线性空间）：低于它的通道视为近黑/遮挡，直接除会产出天文数字增益（审查 B1/B2）。

MIN_SOURCE_LINEAR = 1.0 / 255.0


def detect_chart_quad(img):
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape[:2]
    img_area = w * h
    try:
        blurred = cv2.GaussianBlur(gray, (3, 3), 0)
        edges1 = cv2.Canny(blurred, 20, 60)
        kernel_morph = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
        gradient = cv2.morphologyEx(blurred, cv2.MORPH_GRADIENT, kernel_morph)
        _, edges2 = cv2.threshold(gradient, 15, 255, cv2.THRESH_BINARY)
        adapt = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 3)
        edges = cv2.bitwise_or(edges1, edges2)
        edges = cv2.bitwise_or(edges, adapt)
        kernel_close = cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11))
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel_close, iterations=2)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            raise ValueError("未找到轮廓")
        quads = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < img_area * 0.02:
                continue
            if area > img_area * 0.9:
                continue
            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                pts = approx.reshape(4, 2)
                w_est = max(np.linalg.norm(pts[1] - pts[0]), np.linalg.norm(pts[2] - pts[3]))
                h_est = max(np.linalg.norm(pts[3] - pts[0]), np.linalg.norm(pts[2] - pts[1]))
                aspect = max(w_est, h_est) / (min(w_est, h_est) + 1)
                if aspect < 8:
                    quads.append((area, approx.reshape(4, 2)))
        if not quads:
            raise ValueError(f"未找到有效四边形（检测到{len(contours)}个轮廓）")
        quads.sort(key=lambda x: x[0], reverse=True)
        _, corners = quads[0]
        corners = order_chart_corners(corners)
        tl, tr, br, bl = corners
        width_top = np.linalg.norm(tr - tl)
        width_bot = np.linalg.norm(br - bl)
        dst_w = int(max(width_top, width_bot))
        height_left = np.linalg.norm(bl - tl)
        height_right = np.linalg.norm(br - tr)
        dst_h = int(max(height_left, height_right))
        dst_pts = np.float32([[0, 0], [dst_w - 1, 0], [dst_w - 1, dst_h - 1], [0, dst_h - 1]])
        M = cv2.getPerspectiveTransform(corners.astype(np.float32), dst_pts)
        rectified = cv2.warpPerspective(img, M, (dst_w, dst_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        logger.debug("[ColorMatrix] 色卡检测: %sx%s → %sx%s, 角点: %s", w, h, dst_w, dst_h, corners.tolist())
        return (rectified, corners, True)
    except (ValueError, TypeError, AttributeError, RuntimeError, cv2.error, np.linalg.LinAlgError) as e:
        logger.debug("[ColorMatrix] 色卡检测失败 (%s)，回退到全图网格采样", e)
        return (img, None, False)

def order_chart_corners(pts):
    s = pts.sum(axis=1)
    tl = pts[np.argmin(s)]
    br = pts[np.argmax(s)]
    remaining = pts[(pts != tl).all(axis=1) & (pts != br).all(axis=1)]
    if remaining.shape[0] < 2:
        idx = np.argsort(s)
        return np.array(
            [pts[idx[0]], pts[idx[2] if len(idx) > 2 else 1], pts[idx[-1]], pts[idx[1] if len(idx) > 1 else 0]],
            dtype=np.float32,
        )
    if remaining[0][0] > remaining[1][0]:
        tr, bl = (remaining[0], remaining[1])
    else:
        tr, bl = (remaining[1], remaining[0])
    return np.array([tl, tr, br, bl], dtype=np.float32)

def sample_chart_patches(img, rows, cols, radius):
    h, w = img.shape[:2]
    margin_x = int(w * 0.05)
    margin_y = int(h * 0.05)
    region_w = w - 2 * margin_x
    region_h = h - 2 * margin_y
    patch_w = region_w / cols
    patch_h = region_h / rows
    samples = []
    for r in range(rows):
        for c in range(cols):
            cx = int(margin_x + (c + 0.5) * patch_w)
            cy = int(margin_y + (r + 0.5) * patch_h)
            x1 = max(0, cx - radius)
            y1 = max(0, cy - radius)
            x2 = min(w, cx + radius)
            y2 = min(h, cy + radius)
            patch = img[y1:y2, x1:x2]
            samples.append(patch.mean(axis=(0, 1)))
    return np.array(samples, dtype=np.float64)

def draw_chart_grid(img, rows, cols, radius, corners, detected):
    debug = img.copy()
    h, w = debug.shape[:2]
    if detected and corners is not None:
        cv2.polylines(debug, [corners.astype(np.int32)], True, (0, 255, 0), 3)
    margin_x = int(w * 0.05)
    margin_y = int(h * 0.05)
    region_w = w - 2 * margin_x
    region_h = h - 2 * margin_y
    patch_w = region_w / cols
    patch_h = region_h / rows
    for r in range(rows):
        for c in range(cols):
            cx = int(margin_x + (c + 0.5) * patch_w)
            cy = int(margin_y + (r + 0.5) * patch_h)
            if not detected:
                color = (255, 0, 0)
                cv2.circle(debug, (cx, cy), 3, color, -1)
                cv2.rectangle(
                    debug,
                    (max(0, cx - radius), max(0, cy - radius)),
                    (min(w, cx + radius), min(h, cy + radius)),
                    color,
                    1,
                )
            else:
                cv2.circle(debug, (cx, cy), 3, (0, 255, 0), -1)
                cv2.rectangle(
                    debug,
                    (max(0, cx - radius), max(0, cy - radius)),
                    (min(w, cx + radius), min(h, cy + radius)),
                    (0, 200, 0),
                    1,
                )
    status = "DETECTED" if detected else "GRID (no detection)"
    color = (0, 255, 0) if detected else (100, 100, 255)
    cv2.putText(debug, status, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
    return debug

def detect_gray_patches(img, expected_count, shrink):
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape[:2]
    v_grad = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=5)
    row_edge = np.abs(v_grad).mean(axis=1)
    mid_y = h // 2
    split_row = mid_y + int(np.argmax(row_edge[mid_y:]))
    strip_margin = max(5, h // 50)
    strip_top = split_row + strip_margin
    strip_bottom = h - strip_margin
    if strip_bottom - strip_top < h * 0.08:
        raise ValueError(f"卡片带太窄 ({strip_bottom - strip_top}px)")
    strip = gray[strip_top:strip_bottom, :]
    h_grad = cv2.Sobel(strip, cv2.CV_64F, 1, 0, ksize=5)
    col_edge = np.abs(h_grad).mean(axis=0)

    def _divider_bounds(percentile):
        peak_mask = col_edge > np.percentile(col_edge, percentile)
        groups = []
        in_peak = False
        start = 0
        for x in range(w):
            if peak_mask[x] and (not in_peak):
                start = x
                in_peak = True
            elif not peak_mask[x] and in_peak:
                groups.append((start, x - 1))
                in_peak = False
        if in_peak:
            groups.append((start, w - 1))
        if len(groups) < 2:
            raise ValueError(f"垂直分隔条不足（检测到 {len(groups)} 个边缘）")
        centers = [(g[0] + g[1]) // 2 for g in groups]
        min_divider_gap = max(60, w // 18)
        merged = []
        i = 0
        while i < len(centers):
            j = i
            while j + 1 < len(centers) and centers[j + 1] - centers[j] < min_divider_gap:
                j += 1
            merged.append((centers[i], centers[j]))
            i = j + 1
        return merged

    merged_dividers = _divider_bounds(95)
    if len(merged_dividers) < expected_count - 1:
        merged_dividers = _divider_bounds(85)
    if len(merged_dividers) < expected_count - 1:
        raise ValueError(
            f"分隔条不足：检测到 {len(merged_dividers)}，需要 ≥ {expected_count - 1}（{expected_count} 个方块）"
        )
    # 分隔条扩展阈值沿用主路径（95 分位）；原实现中该变量为分支局部名，这里显式化。
    expansion_threshold = np.percentile(col_edge, 95)
    strip_col_edge = col_edge
    divider_bounds = []
    for left_center, right_center in merged_dividers:
        left_bound = left_center
        while left_bound > 0 and strip_col_edge[left_bound] > expansion_threshold * 0.3:
            left_bound -= 1
        right_bound = right_center
        while right_bound < w - 1 and strip_col_edge[right_bound] > expansion_threshold * 0.3:
            right_bound += 1
        divider_bounds.append((max(0, left_bound), min(w - 1, right_bound)))
    if len(divider_bounds) > expected_count - 1:
        widths = [right_bound - left_bound for left_bound, right_bound in divider_bounds]
        median_w = np.median(widths)
        scored = sorted(enumerate(divider_bounds), key=lambda x: abs(x[1][1] - x[1][0] - median_w))
        divider_bounds = [d for _, d in scored[: expected_count - 1]]
    divider_bounds.sort(key=lambda d: d[0])
    patch_ranges = []
    patch_ranges.append((0, divider_bounds[0][0]))
    for i in range(len(divider_bounds) - 1):
        patch_ranges.append((divider_bounds[i][1], divider_bounds[i + 1][0]))
    patch_ranges.append((divider_bounds[-1][1], w))
    cy = (strip_top + strip_bottom) // 2
    rois = []
    for c1, c2 in patch_ranges:
        patch_w = c2 - c1
        margin = max(3, int(patch_w * shrink))
        inner_c1 = c1 + margin
        inner_c2 = c2 - margin
        inner_top = strip_top + margin
        inner_bottom = strip_bottom - margin
        cx = (inner_c1 + inner_c2) // 2
        half_w = (inner_c2 - inner_c1) // 2
        half_h = (inner_bottom - inner_top) // 2
        half = max(3, min(half_w, half_h))
        rois.append((cx, cy, half))
    logger.debug(
        "[WhiteBalance] 梯度检测: 卡片带 row %s-%s, %s 个分隔条, %s 个方块",
        strip_top,
        strip_bottom,
        len(divider_bounds),
        len(rois),
    )
    return (rois, strip_top, strip_bottom)

def sample_rgb_roi(img, cx, cy, half):
    x1, x2 = (max(0, cx - half), min(img.shape[1], cx + half))
    y1, y2 = (max(0, cy - half), min(img.shape[0], cy + half))
    patch = img[y1:y2, x1:x2]
    return patch.mean(axis=(0, 1)).astype(np.float64)

def gray_grid_rois(img, count, shrink=0.15):
    h, w = img.shape[:2]
    strip_top = int(h * 0.7)
    strip_bottom = int(h * 0.95)
    cy = (strip_top + strip_bottom) // 2
    region_w = w - int(w * 0.08) * 2
    patch_w = region_w / count
    half = int(patch_w * (1 - shrink) / 2)
    rois = []
    for i in range(count):
        cx = int(w * 0.08 + (i + 0.5) * patch_w)
        rois.append((cx, cy, max(half, 3)))
    return rois

def draw_gray_grid(img, rois, strip_top=0, strip_bottom=0):
    debug = img.copy()
    if strip_top and strip_bottom:
        cv2.line(debug, (0, strip_top), (debug.shape[1], strip_top), (0, 255, 255), 2)
        cv2.line(debug, (0, strip_bottom), (debug.shape[1], strip_bottom), (0, 255, 255), 2)
    for i, (cx, cy, half) in enumerate(rois):
        x1, x2 = (cx - half, cx + half)
        y1, y2 = (cy - half, cy + half)
        cv2.rectangle(debug, (x1, y1), (x2, y2), (0, 255, 0), 2)
        cv2.circle(debug, (cx, cy), 4, (0, 0, 255), -1)
        cv2.putText(debug, str(i), (cx - 12, cy - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    return debug

def calibration_rgb_u8(tensor):
    if hasattr(tensor, "cpu"):
        tensor = tensor.cpu()
    arr = tensor.numpy()
    while len(arr.shape) > 3:
        arr = arr[0]
    if arr.dtype != np.uint8:
        arr = (np.clip(arr, 0.0, 1.0) * 255).astype(np.uint8)
    if len(arr.shape) == 2:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGB)
    elif arr.shape[2] == 4:
        arr = cv2.cvtColor(arr, cv2.COLOR_RGBA2RGB)
    elif arr.shape[2] == 1:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGB)
    elif arr.shape[2] == 3:
        pass
    elif arr.shape[0] in (1, 3, 4):
        arr = np.transpose(arr, (1, 2, 0))
        if arr.shape[2] == 1:
            arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGB)
    else:
        # 审查 M1：未知通道布局曾静默 np.stack 复制出 4 维数组；显式拒绝。
        raise ValueError(f"校正图像通道布局不支持（实际 shape={arr.shape}）；须为 [B,H,W,C] 或 [C,H,W]")
    return arr
