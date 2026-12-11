"""LAB/RGB 统计迁移算法（M3 拆分，2026-12-11）：reinhard、线性回归、直方图、小波；
纯 numpy/cv2 函数，无 IO 与协议逻辑。"""
from __future__ import annotations

import cv2
import numpy as np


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
    # t→r 回归：以目标协方差为分母（等价 np.linalg.lstsq(pixels_t, pixels_r)）。
    # 旧实现以参考协方差为分母解出 r→t 回归再反向施加，方向错误（审查 B0，2026-12-11 修复）。
    A, _residuals, _rank, _sv = np.linalg.lstsq(pixels_t, pixels_r, rcond=None)
    b = np.mean(pixels_r - pixels_t @ A, axis=0)
    result_flat = pixels_t @ A + b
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
