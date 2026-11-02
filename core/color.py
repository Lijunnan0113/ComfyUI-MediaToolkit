from __future__ import annotations

import importlib
import json
import logging
from pathlib import Path

import cv2
import numpy as np
import torch

logger = logging.getLogger(__name__)
CHART_RESOURCE = Path(__file__).resolve().parents[1] / "resources" / "color_charts" / "CC24_sRGB_finlayson2015.npy"
GRAY_PRESET = np.array(
    [[242, 242, 242], [218, 218, 218], [192, 192, 192], [166, 166, 166], [138, 138, 138], [112, 112, 112]],
    dtype=np.float64,
)


def rgb_u8(tensor):
    array = tensor.cpu().numpy() if hasattr(tensor, "cpu") else np.asarray(tensor)
    while array.ndim > 3:
        array = array[0]
    if array.dtype != np.uint8:
        array = (np.clip(array, 0, 1) * 255).astype(np.uint8)
    if array.ndim == 2 or array.shape[2] == 1:
        array = cv2.cvtColor(array, cv2.COLOR_GRAY2RGB)
    elif array.shape[2] == 4:
        array = cv2.cvtColor(array, cv2.COLOR_RGBA2RGB)
    if array.ndim != 3 or array.shape[2] != 3 or (not array.shape[0]) or (not array.shape[1]):
        raise ValueError("图像必须包含非空 RGB、RGBA 或灰度像素")
    return array


def rgb_tensor(array):
    return torch.from_numpy(array.astype(np.float32) / 255.0).unsqueeze(0)


def srgb_to_linear(values):
    values = np.clip(values, 0, 1)
    small = values <= 0.04045
    result = np.empty_like(values)
    result[small] = values[small] / 12.92
    result[~small] = ((values[~small] + 0.055) / 1.055) ** 2.4
    return result


def linear_to_srgb(values):
    values = np.clip(values, 0, 1)
    small = values <= 0.0031308
    result = np.empty_like(values)
    result[small] = values[small] * 12.92
    result[~small] = 1.055 * values[~small] ** (1 / 2.4) - 0.055
    return result


def parse_rgb_values(text):
    values = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.replace(",", " ").replace("\t", " ").split()
        if len(parts) >= 3:
            try:
                values.append([float(value) for value in parts[:3]])
            except ValueError:
                continue
    result = np.asarray(values, dtype=np.float64).reshape(-1, 3)
    if not np.isfinite(result).all() or np.any(result < 0) or np.any(result > 255):
        raise ValueError("标准 RGB 值必须是 0 至 255 内的有限数值")
    return result


def histogram_match(target_lab, ref_lab, strength):
    result = np.empty_like(target_lab)
    for channel in range(3):
        target = target_lab[..., channel].ravel()
        reference = ref_lab[..., channel].ravel()
        _, inverse, counts = np.unique(target, return_inverse=True, return_counts=True)
        reference_values, reference_counts = np.unique(reference, return_counts=True)
        target_cdf = np.cumsum(counts, dtype=np.float64) / target.size
        reference_cdf = np.cumsum(reference_counts, dtype=np.float64) / reference.size
        mapped_values = np.interp(target_cdf, reference_cdf, reference_values)
        matched = mapped_values[inverse].reshape(target_lab.shape[:2])
        if strength < 1:
            matched = matched * strength + target_lab[..., channel].astype(np.float32) * (1 - strength)
        result[..., channel] = np.clip(matched, 0, 255)
    return result.astype(np.uint8)


def extract_neutral_mean(image_linear, threshold):
    deviation = np.std(image_linear, axis=2)
    mask = deviation < threshold / 255.0
    if mask.sum() < 100:
        count = min(deviation.size, max(100, int(deviation.size * 0.1)))
        indices = np.argpartition(deviation.ravel(), count - 1)[:count]
        mask = np.zeros_like(deviation, dtype=bool)
        mask.ravel()[indices] = True
        logger.debug("中性像素不足，选择 %s 个通道标准差最小的候选像素", count)
    return (image_linear[mask].mean(axis=0), mask.sum())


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
        logger.debug(f"[ColorMatrix] 色卡检测: {w}x{h} → {dst_w}x{dst_h}, 角点: {corners.tolist()}")
        return (rectified, corners, True)
    except (ValueError, TypeError, AttributeError, RuntimeError, cv2.error, np.linalg.LinAlgError) as e:
        logger.debug(f"[ColorMatrix] 色卡检测失败 ({e}), 回退到全图网格采样")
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
    if detected:
        dh, dw = (h, w)
    else:
        dh, dw = (h, w)
    margin_x = int(dw * 0.05)
    margin_y = int(dh * 0.05)
    region_w = dw - 2 * margin_x
    region_h = dh - 2 * margin_y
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
    thresh = np.percentile(col_edge, 95)
    peak_mask = col_edge > thresh
    peak_groups = []
    in_peak = False
    start = 0
    for x in range(w):
        if peak_mask[x] and (not in_peak):
            start = x
            in_peak = True
        elif not peak_mask[x] and in_peak:
            peak_groups.append((start, x - 1))
            in_peak = False
    if in_peak:
        peak_groups.append((start, w - 1))
    if len(peak_groups) < 2:
        raise ValueError(f"垂直分隔条不足（检测到 {len(peak_groups)} 个边缘）")
    divider_centers = [(g[0] + g[1]) // 2 for g in peak_groups]
    min_divider_gap = max(60, w // 18)
    merged_dividers = []
    i = 0
    while i < len(divider_centers):
        j = i
        while j + 1 < len(divider_centers) and divider_centers[j + 1] - divider_centers[j] < min_divider_gap:
            j += 1
        merged_dividers.append((divider_centers[i], divider_centers[j]))
        i = j + 1
    if len(merged_dividers) < expected_count - 1:
        thresh = np.percentile(col_edge, 85)
        peak_mask = col_edge > thresh
        peak_groups = []
        in_peak = False
        start = 0
        for x in range(w):
            if peak_mask[x] and (not in_peak):
                start = x
                in_peak = True
            elif not peak_mask[x] and in_peak:
                peak_groups.append((start, x - 1))
                in_peak = False
        if in_peak:
            peak_groups.append((start, w - 1))
        divider_centers = [(g[0] + g[1]) // 2 for g in peak_groups]
        merged_dividers = []
        i = 0
        while i < len(divider_centers):
            j = i
            while j + 1 < len(divider_centers) and divider_centers[j + 1] - divider_centers[j] < min_divider_gap:
                j += 1
            merged_dividers.append((divider_centers[i], divider_centers[j]))
            i = j + 1
    if len(merged_dividers) < expected_count - 1:
        raise ValueError(
            f"分隔条不足：检测到 {len(merged_dividers)}，需要 ≥ {expected_count - 1}（{expected_count} 个方块）"
        )
    strip_col_edge = col_edge
    divider_bounds = []
    for left_center, right_center in merged_dividers:
        left_bound = left_center
        while left_bound > 0 and strip_col_edge[left_bound] > thresh * 0.3:
            left_bound -= 1
        right_bound = right_center
        while right_bound < w - 1 and strip_col_edge[right_bound] > thresh * 0.3:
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
        f"[WhiteBalance] 梯度检测: 卡片带 row {strip_top}-{strip_bottom}, {len(divider_bounds)} 个分隔条, {len(rois)} 个方块"
    )
    return (rois, strip_top, strip_bottom)


def sample_rgb_roi(img, cx, cy, half):
    x1, x2 = (max(0, cx - half), min(img.shape[1], cx + half))
    y1, y2 = (max(0, cy - half), min(img.shape[0], cy + half))
    patch = img[y1:y2, x1:x2]
    return patch.mean(axis=(0, 1)).astype(np.float64)


def solve_white_balance(src, tgt):
    eps = 1e-10
    gains_per_patch = tgt / (src + eps)
    luminance = np.max(tgt, axis=1)
    weights = luminance**2
    weights /= weights.sum() + eps
    gains_raw = gains_per_patch.T @ weights
    lum_coeffs = np.array([0.2126, 0.7152, 0.0722])
    lum_gain = np.dot(gains_raw, lum_coeffs)
    gains = gains_raw / max(lum_gain, eps)
    return np.diag(gains)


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
        arr = np.stack([arr] * 3, axis=-1)
    return arr


def reinhard_lab(target_lab, ref_lab, strength):
    target_lab = target_lab.astype(np.float32)
    ref_lab = ref_lab.astype(np.float32)
    t_mean = np.mean(target_lab, axis=(0, 1))
    t_std = np.std(target_lab, axis=(0, 1))
    r_mean = np.mean(ref_lab, axis=(0, 1))
    r_std = np.std(ref_lab, axis=(0, 1))
    t_std = np.where(t_std < 1e-06, 1e-06, t_std)
    r_std = np.where(r_std < 1e-06, 1e-06, r_std)
    result = (target_lab - t_mean) * (r_std / t_std) + r_mean
    result = np.clip(result, 0, 255).astype(np.uint8)
    if strength < 1.0:
        result = (result.astype(np.float32) * strength + target_lab * (1 - strength)).astype(np.uint8)
    return result


def linear_correct(target_rgb, ref_rgb, strength):
    target_rgb = target_rgb.astype(np.float32)
    ref_rgb = ref_rgb.astype(np.float32)
    h, w, c = target_rgb.shape
    pixels_t = target_rgb.reshape(-1, c)
    pixels_r = ref_rgb.reshape(-1, c)
    t_mean = np.mean(pixels_t, axis=0)
    r_mean = np.mean(pixels_r, axis=0)
    r_centered = pixels_r - r_mean
    cov = r_centered.T @ r_centered
    U, S, Vt = np.linalg.svd(cov)
    S_inv = np.zeros_like(S)
    S_inv[S > 1e-06] = 1.0 / S[S > 1e-06]
    cov_inv = Vt.T @ np.diag(S_inv) @ U.T
    A = pixels_t.T @ r_centered @ cov_inv
    b = r_mean - A @ t_mean
    result_flat = (A @ pixels_t.T).T + b
    result = result_flat.reshape(h, w, c)
    result = np.clip(result, 0, 255).astype(np.uint8)
    if strength < 1.0:
        result = (result.astype(np.float32) * strength + target_rgb * (1 - strength)).astype(np.uint8)
    return result


def gaussian_pyramid(img, levels):
    pyramid = [img]
    for _ in range(levels - 1):
        img = cv2.pyrDown(img)
        pyramid.append(img)
    return pyramid


def laplacian_pyramid(gaussian_pyramid):
    pyramid = []
    for i in range(len(gaussian_pyramid) - 1):
        h, w = gaussian_pyramid[i].shape[:2]
        expanded = cv2.pyrUp(gaussian_pyramid[i + 1], dstsize=(w, h))
        laplacian = gaussian_pyramid[i].astype(np.float32) - expanded.astype(np.float32)
        pyramid.append(laplacian)
    pyramid.append(gaussian_pyramid[-1].astype(np.float32))
    return pyramid


def reconstruct_pyramid(laplacian_pyramid):
    img = laplacian_pyramid[-1]
    for i in range(len(laplacian_pyramid) - 2, -1, -1):
        h, w = laplacian_pyramid[i].shape[:2]
        img = cv2.pyrUp(img, dstsize=(w, h))
        img = img.astype(np.float32) + laplacian_pyramid[i]
    return img


def wavelet_transfer(target_lab, ref_lab, strength):
    target_lab = target_lab.astype(np.float32)
    ref_lab = ref_lab.astype(np.float32)
    h, w = target_lab.shape[:2]
    min_dim = min(h, w)
    levels = max(1, int(np.floor(np.log2(min_dim))) - 3)
    levels = min(levels, 5)
    result = np.zeros_like(target_lab)
    for c in range(3):
        t_ch = target_lab[:, :, c]
        r_ch = ref_lab[:, :, c]
        t_gauss = gaussian_pyramid(t_ch, levels)
        r_gauss = gaussian_pyramid(r_ch, levels)
        t_lap = laplacian_pyramid(t_gauss)
        r_lap = laplacian_pyramid(r_gauss)
        for i in range(len(t_lap)):
            t_mean = np.mean(t_lap[i])
            t_std = np.std(t_lap[i])
            r_mean = np.mean(r_lap[i])
            r_std = np.std(r_lap[i])
            t_std_scaled = max(t_std, 1e-06)
            r_std_scaled = max(r_std, 1e-06)
            transferred = (t_lap[i] - t_mean) * (r_std_scaled / t_std_scaled) + r_mean
            if strength < 1.0:
                transferred = transferred * strength + t_lap[i] * (1 - strength)
            t_lap[i] = transferred
        result[:, :, c] = reconstruct_pyramid(t_lap)
    result = np.clip(result, 0, 255).astype(np.uint8)
    return result


def calibrate_colors(reference, target, mask=None, method="reinhard_lab", strength=1.0):
    ref_img = calibration_rgb_u8(reference)
    tgt_img = calibration_rgb_u8(target)
    if tgt_img.shape != ref_img.shape:
        ref_img = cv2.resize(ref_img, (tgt_img.shape[1], tgt_img.shape[0]), interpolation=cv2.INTER_AREA)
    if mask is None:
        mask_np = np.ones((tgt_img.shape[0], tgt_img.shape[1]), dtype=np.uint8) * 255
    else:
        if hasattr(mask, "cpu"):
            mask_np = mask.cpu().numpy()
        else:
            mask_np = np.array(mask)
        if len(mask_np.shape) == 3:
            mask_np = mask_np[0]
        if len(mask_np.shape) > 2:
            mask_np = mask_np[:, :, 0]
        mask_np = (np.clip(mask_np, 0.0, 1.0) * 255).astype(np.uint8)
    if mask_np.shape[:2] != tgt_img.shape[:2]:
        mask_np = cv2.resize(mask_np, (tgt_img.shape[1], tgt_img.shape[0]), interpolation=cv2.INTER_NEAREST)
    if method in ("reinhard_lab", "histogram_match", "wavelet"):
        tgt_lab = cv2.cvtColor(tgt_img, cv2.COLOR_RGB2LAB)
        ref_lab = cv2.cvtColor(ref_img, cv2.COLOR_RGB2LAB)
        if method == "reinhard_lab":
            calibrated_lab = reinhard_lab(tgt_lab, ref_lab, strength)
        elif method == "wavelet":
            calibrated_lab = wavelet_transfer(tgt_lab, ref_lab, strength)
        else:
            calibrated_lab = histogram_match(tgt_lab, ref_lab, strength)
        calibrated_rgb = cv2.cvtColor(calibrated_lab, cv2.COLOR_LAB2RGB)
    else:
        calibrated_rgb = linear_correct(tgt_img, ref_img, strength)
    mask_float = mask_np.astype(np.float32) / 255.0
    if len(mask_float.shape) == 2:
        mask_float = mask_float[:, :, np.newaxis]
    result_rgb = calibrated_rgb.astype(np.float32) * mask_float + tgt_img.astype(np.float32) * (1.0 - mask_float)
    result_rgb = np.clip(result_rgb, 0, 255).astype(np.uint8)
    return (rgb_tensor(result_rgb),)


def match_neutral_colors(source_image, reference_image, neutral_threshold=12.0, sample_ratio=1.0):
    src_rgb = rgb_u8(source_image)
    ref_rgb = rgb_u8(reference_image)
    h_src, w_src = src_rgb.shape[:2]
    h_ref, w_ref = ref_rgb.shape[:2]
    if sample_ratio < 1.0:
        new_h_s = max(100, int(h_src * sample_ratio))
        new_w_s = max(100, int(w_src * sample_ratio))
        src_down = cv2.resize(src_rgb, (new_w_s, new_h_s), interpolation=cv2.INTER_AREA)
        new_h_r = max(100, int(h_ref * sample_ratio))
        new_w_r = max(100, int(w_ref * sample_ratio))
        ref_down = cv2.resize(ref_rgb, (new_w_r, new_h_r), interpolation=cv2.INTER_AREA)
        logger.debug(f"[RefMatch] 降采样: {w_src}×{h_src} → {new_w_s}×{new_h_s}")
    else:
        src_down = src_rgb
        ref_down = ref_rgb
    src_f = src_down.astype(np.float64) / 255.0
    ref_f = ref_down.astype(np.float64) / 255.0
    src_lin = srgb_to_linear(src_f)
    ref_lin = srgb_to_linear(ref_f)
    src_neutral, src_n = extract_neutral_mean(src_lin, neutral_threshold)
    ref_neutral, ref_n = extract_neutral_mean(ref_lin, neutral_threshold)
    logger.debug(f"[RefMatch] 中性像素: src={src_n}, ref={ref_n}")
    logger.debug(f"[RefMatch] 源中性区 linear: R={src_neutral[0]:.4f}, G={src_neutral[1]:.4f}, B={src_neutral[2]:.4f}")
    logger.debug(
        f"[RefMatch] 参考中性区 linear: R={ref_neutral[0]:.4f}, G={ref_neutral[1]:.4f}, B={ref_neutral[2]:.4f}"
    )
    eps = 1e-10
    gains = ref_neutral / (src_neutral + eps)
    M = np.diag(gains)
    lum_coeffs = np.array([0.2126, 0.7152, 0.0722])
    lum_gain = np.dot(gains, lum_coeffs)
    logger.debug(f"[RefMatch] 增益: R={gains[0]:.4f}, G={gains[1]:.4f}, B={gains[2]:.4f}")
    src_full_f = src_rgb.astype(np.float64) / 255.0
    src_full_lin = srgb_to_linear(src_full_f)
    corrected_lin = src_full_lin @ M.T
    corrected_srgb = linear_to_srgb(corrected_lin)
    corrected = np.clip(corrected_srgb * 255.0, 0, 255).astype(np.uint8)
    std_down = np.std(src_lin, axis=2)
    neutral_mask = std_down < neutral_threshold / 255.0
    if neutral_mask.sum() > 100:
        src_down_corrected_lin = src_lin @ M.T
        src_down_corrected_lin = np.clip(src_down_corrected_lin, 0, 1)
        matched_neu = src_down_corrected_lin[neutral_mask]
        matched_neu_mean = matched_neu.mean(axis=0)
        match_error = float(np.abs(matched_neu_mean - ref_neutral).mean())
    else:
        match_error = float(np.abs(src_neutral * gains - ref_neutral).mean())
    gain_json = json.dumps(
        {
            "type": "reference_color_match",
            "neutral_threshold": neutral_threshold,
            "gain_R": float(gains[0]),
            "gain_G": float(gains[1]),
            "gain_B": float(gains[2]),
            "matrix": M.tolist(),
            "src_neutral_pixels": int(src_n),
            "ref_neutral_pixels": int(ref_n),
            "match_error_mean": match_error,
        },
        indent=2,
    )
    info_json = json.dumps(
        {
            "src_neutral_RGB_linear": [float(x) for x in src_neutral],
            "ref_neutral_RGB_linear": [float(x) for x in ref_neutral],
            "src_neutral_pixels": int(src_n),
            "ref_neutral_pixels": int(ref_n),
            "gain_R": float(gains[0]),
            "gain_G": float(gains[1]),
            "gain_B": float(gains[2]),
            "exposure_change_pct": float((lum_gain - 1) * 100),
            "match_error_mean_pct": match_error * 100,
        },
        indent=2,
    )
    logger.debug(f"[RefMatch] 曝光变化: {(lum_gain - 1) * 100:+.1f}%, 匹配误差: {match_error * 100:.2f}%")
    return (rgb_tensor(corrected), gain_json, info_json)


_ROOT_TERMS = (
    (1, 0, 0, 1),
    (0, 1, 0, 1),
    (0, 0, 1, 1),
    (1, 1, 0, 2),
    (0, 1, 1, 2),
    (1, 0, 1, 2),
    (1, 2, 0, 3),
    (0, 1, 2, 3),
    (1, 0, 2, 3),
    (2, 1, 0, 3),
    (0, 2, 1, 3),
    (2, 0, 1, 3),
    (1, 1, 1, 3),
    (3, 1, 0, 4),
    (3, 0, 1, 4),
    (1, 3, 0, 4),
    (0, 3, 1, 4),
    (1, 0, 3, 4),
    (0, 1, 3, 4),
    (2, 1, 1, 4),
    (1, 2, 1, 4),
    (1, 1, 2, 4),
)
_ROOT_COUNTS = (0, 3, 6, 13, 22)


def basis_definition(degree):
    if isinstance(degree, bool) or not isinstance(degree, int) or degree not in (1, 2, 3, 4):
        raise ValueError("多项式阶数必须是 1 至 4 的整数")
    return [{"powers": list(term[:3]), "root": term[3]} for term in _ROOT_TERMS[: _ROOT_COUNTS[int(degree)]]]


def root_features(rgb, degree):
    rgb = np.maximum(np.asarray(rgb, dtype=np.float64), 0)
    if rgb.ndim != 2 or rgb.shape[1] != 3 or (not np.isfinite(rgb).all()):
        raise ValueError("基函数输入必须是有限 RGB 三元组数组")
    definitions = basis_definition(degree)
    features = []
    for term in definitions:
        product = np.prod(rgb ** np.asarray(term["powers"]), axis=1)
        features.append(product ** (1 / term["root"]))
    return np.stack(features, axis=1)


def colour_library():
    try:
        return importlib.import_module("colour")
    except ImportError:
        return None


def verify_colour_basis(library, degree):
    rgb = np.array([[0.11, 0.43, 0.77], [0.83, 0.19, 0.05], [0, 0, 0], [1, 1, 1]], dtype=np.float64)
    library_features = library.characterisation.polynomial_expansion_Finlayson2015(
        rgb, degree=degree, root_polynomial_expansion=True
    )
    if not np.allclose(library_features, root_features(rgb, degree), rtol=1e-12, atol=1e-15):
        raise ValueError("colour-science 的有序基函数与本包协议不一致")


def solve_color_correction(source, target, degree):
    library = colour_library()
    if library is not None:
        try:
            verify_colour_basis(library, degree)
            matrix = np.asarray(
                library.matrix_colour_correction(
                    source, target, method="Finlayson 2015", degree=degree, root_polynomial_expansion=True
                ),
                dtype=np.float64,
            )
            corrected = library.apply_matrix_colour_correction(
                source, matrix, method="Finlayson 2015", degree=degree, root_polynomial_expansion=True
            )
            return (matrix, corrected, f"colour-science:{library.__version__}")
        except (ValueError, TypeError, AttributeError, RuntimeError, cv2.error, np.linalg.LinAlgError) as error:
            logger.warning("colour-science 求解不可用，使用已声明的 NumPy SVD 路径：%s", error)
    features = root_features(source, degree)
    u, singular_values, vt = np.linalg.svd(features, full_matrices=False)
    inverse = np.zeros_like(singular_values)
    np.divide(1, singular_values, out=inverse, where=singular_values > 1e-06)
    coefficients = vt.T @ np.diag(inverse) @ u.T @ target
    return (coefficients.T, features @ coefficients, "numpy-svd-cutoff-1e-6")


def apply_color_matrix(rgb, matrix, degree):
    library = colour_library()
    if library is not None:
        try:
            verify_colour_basis(library, degree)
            return library.apply_matrix_colour_correction(
                rgb, matrix, method="Finlayson 2015", degree=degree, root_polynomial_expansion=True
            )
        except (ValueError, TypeError, AttributeError, RuntimeError, cv2.error, np.linalg.LinAlgError) as error:
            logger.warning("colour-science 应用不可用，使用协议有序基函数：%s", error)
    return root_features(rgb, degree) @ matrix.T


_MATRIX_COLOR_SPACES = {"color_correction": "srgb_encoded", "white_balance": "linear_srgb"}


def matrix_color_space(matrix_type):
    if matrix_type not in _MATRIX_COLOR_SPACES:
        raise ValueError("矩阵用途必须是色卡校正或白平衡")
    return _MATRIX_COLOR_SPACES[matrix_type]


def serialize_matrix(matrix, matrix_type, degree=1, **metadata):
    space = matrix_color_space(matrix_type)
    matrix = np.asarray(matrix, dtype=np.float64)
    definition = basis_definition(degree)
    if matrix.shape != (3, len(definition)) or not np.isfinite(matrix).all():
        raise ValueError("矩阵维度或有限数值不符合颜色基函数定义")
    info = {
        "schema_version": 1,
        "protocol": "MediaToolkit.color_matrix",
        "matrix_type": matrix_type,
        "color_space": space,
        "basis_id": "finlayson2015-root-rgb.v1",
        "degree": degree,
        "basis": definition,
        "matrix_shape": list(matrix.shape),
        "matrix": matrix.tolist(),
        **metadata,
    }
    reserved = {
        "schema_version",
        "protocol",
        "matrix_type",
        "color_space",
        "basis_id",
        "degree",
        "basis",
        "matrix_shape",
        "matrix",
    }
    if reserved.intersection(metadata):
        raise ValueError("矩阵元数据不能覆盖协议字段")
    if matrix_type == "white_balance" and degree != 1:
        raise ValueError("白平衡矩阵必须使用一阶 RGB 基函数")
    return json.dumps(info, ensure_ascii=False, indent=2, allow_nan=False)


def parse_matrix(text, expected_type):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("校正矩阵为空，请重新计算矩阵")
    try:
        info = json.loads(text)
    except (json.JSONDecodeError, TypeError) as error:
        raise ValueError("校正矩阵不是有效 JSON，请重新计算矩阵") from error
    if (
        not isinstance(info, dict)
        or type(info.get("schema_version")) is not int
        or info.get("schema_version") != 1
        or (info.get("protocol") != "MediaToolkit.color_matrix")
    ):
        raise ValueError("矩阵缺少受支持的版本协议，无法证明旧空间和基函数，请重新计算矩阵")
    space = matrix_color_space(expected_type)
    if info.get("matrix_type") != expected_type or info.get("color_space") != space:
        raise ValueError("矩阵用途或真实颜色空间不匹配，请使用对应计算节点重新计算")
    degree = info.get("degree")
    definition = basis_definition(degree)
    if expected_type == "white_balance" and degree != 1:
        raise ValueError("白平衡矩阵必须使用一阶 RGB 基函数")
    if info.get("basis_id") != "finlayson2015-root-rgb.v1" or info.get("basis") != definition:
        raise ValueError("矩阵有序基函数身份不匹配，请重新计算矩阵")
    try:
        matrix = np.asarray(info.get("matrix"), dtype=np.float64)
    except (TypeError, ValueError) as error:
        raise ValueError("矩阵系数必须是有限数值") from error
    shape = (3, len(definition))
    if info.get("matrix_shape") != list(shape) or matrix.shape != shape or (not np.isfinite(matrix).all()):
        raise ValueError(f"矩阵必须包含有限的 {shape[0]}×{shape[1]} 系数及一致形状声明")
    return (matrix, int(degree))


def fit_error_outputs(corrected, target):
    errors = np.abs(np.clip(corrected, 0, 1) - target)
    mean_error, max_error = (float(errors.mean()), float(errors.max()))
    text = json.dumps(
        {
            "mean_pct": mean_error * 100,
            "max_pct": max_error * 100,
            "per_channel_mean_pct": (errors.mean(axis=0) * 100).tolist(),
            "per_patch_errors": errors.tolist(),
        },
        indent=2,
        allow_nan=False,
    )
    return (mean_error, max_error, text)


def compute_color_matrix(
    source_image,
    poly_order=2,
    chart_rows=4,
    chart_cols=6,
    sample_radius=10,
    use_preset=True,
    detect_chart=True,
    target_values="",
    reverse_rows="",
):
    image = rgb_u8(source_image)
    original = image
    corners, detected = (None, False)
    if detect_chart:
        image, corners, detected = detect_chart_quad(image)
    source = sample_chart_patches(image, chart_rows, chart_cols, sample_radius) / 255.0
    if target_values and target_values.strip():
        target = parse_rgb_values(target_values)
        if not len(target):
            raise ValueError("标准色值未包含有效的 RGB 三元组")
    elif use_preset:
        if not CHART_RESOURCE.is_file():
            raise FileNotFoundError(f"缺少包内 ColorChecker 标准资源：{CHART_RESOURCE}")
        target = np.load(CHART_RESOURCE, allow_pickle=False)
    else:
        return ("", "[]", "请提供 target_values 或启用 use_preset", rgb_tensor(np.zeros((64, 64, 3), dtype=np.uint8)))
    if target.max() > 10:
        target = target / 255.0
    count = min(len(source), len(target))
    source, target = (source[:count], target[:count])
    if reverse_rows and reverse_rows.strip():
        rows = [int(value.strip()) for value in reverse_rows.split(",") if value.strip().isdigit()]
        for row in rows:
            start, end = (row * chart_cols, (row + 1) * chart_cols)
            if 0 <= row < chart_rows and end <= count:
                source[start:end] = source[start:end][::-1]
    if count < 3:
        return ("", "[]", f"色块不足({count}<3)", rgb_tensor(np.zeros((64, 64, 3), dtype=np.uint8)))
    matrix, corrected, backend = solve_color_correction(source, target, poly_order)
    mean_error, max_error, errors = fit_error_outputs(corrected, target)
    matrix_json = serialize_matrix(
        matrix,
        "color_correction",
        poly_order,
        method="Finlayson 2015",
        root_polynomial_expansion=True,
        producer_backend=backend,
        num_features=matrix.shape[1],
        fit_error_mean=mean_error,
        fit_error_max=max_error,
    )
    samples = json.dumps((source * 255).tolist(), indent=2, allow_nan=False)
    debug = draw_chart_grid(original, chart_rows, chart_cols, sample_radius, corners, detected)
    logger.info("色卡校正：%s 个采样，%s 阶，求解路径 %s", count, poly_order, backend)
    return (matrix_json, samples, errors, rgb_tensor(debug))


def compute_white_balance(
    source_image, num_patches=6, sample_shrink=0.15, use_preset=True, reverse_patches=False, custom_ref_values=""
):
    image = rgb_u8(source_image)
    strip_top = strip_bottom = 0
    try:
        rois, strip_top, strip_bottom = detect_gray_patches(image, num_patches, sample_shrink)
    except (ValueError, TypeError, AttributeError, RuntimeError, cv2.error, np.linalg.LinAlgError) as error:
        logger.debug("灰阶检测失败，使用原底部网格采样规则：%s", error)
        rois = gray_grid_rois(image, num_patches, sample_shrink)
    source_gamma = np.array([sample_rgb_roi(image.astype(np.float64), cx, cy, half) for cx, cy, half in rois])
    if custom_ref_values and custom_ref_values.strip():
        target = parse_rgb_values(custom_ref_values)[:num_patches]
        if not len(target):
            target = GRAY_PRESET[:num_patches].copy()
    else:
        target = GRAY_PRESET[:num_patches].copy()
    if reverse_patches:
        source_gamma = source_gamma[::-1]
    count = min(len(source_gamma), len(target))
    source_gamma, target = (source_gamma[:count], target[:count])
    if count < 3:
        return ("", "[]", f"色块不足({count}<3)", rgb_tensor(np.zeros((64, 64, 3), dtype=np.uint8)))
    source_linear = srgb_to_linear(source_gamma / 255)
    target_linear = srgb_to_linear(target / 255)
    matrix = solve_white_balance(source_linear, target_linear)
    mean_error, max_error, errors = fit_error_outputs(source_linear @ matrix.T, target_linear)
    matrix_json = serialize_matrix(
        matrix, "white_balance", num_patches=count, fit_error_mean=mean_error, fit_error_max=max_error
    )
    samples = json.dumps(source_gamma.tolist(), indent=2, allow_nan=False)
    debug = draw_gray_grid(image, rois, strip_top, strip_bottom)
    logger.info("白平衡校正：%s 个灰阶采样，在线性 sRGB 空间求解", count)
    return (matrix_json, samples, errors, rgb_tensor(debug))


def correct_color_image(image, correction_matrix):
    image = rgb_u8(image)
    matrix, degree = parse_matrix(correction_matrix, "color_correction")
    corrected = apply_color_matrix(image.astype(np.float64).reshape(-1, 3) / 255, matrix, degree)
    corrected = np.clip(corrected.reshape(image.shape), 0, 1) * 255
    return rgb_tensor(corrected.astype(np.uint8))


def correct_white_balance(image, white_balance_matrix):
    image = rgb_u8(image)
    matrix, _ = parse_matrix(white_balance_matrix, "white_balance")
    linear = srgb_to_linear(image.astype(np.float64) / 255)
    corrected = linear_to_srgb(linear @ matrix.T)
    return rgb_tensor((np.clip(corrected, 0, 1) * 255).astype(np.uint8))
