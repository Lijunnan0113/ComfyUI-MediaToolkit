"""色彩校正编排层（M3 拆分，2026-12-11）。

原 950 行单文件按职责拆为：
- ``color_chart``：色卡/灰阶卡几何检测与采样（detect_chart_quad、detect_gray_patches、采样与调试绘制）
- ``color_transfer``：统计迁移算法（reinhard_lab、linear_correct、histogram_match、wavelet_transfer）
- ``matrix_protocol``：有序基函数与矩阵协议（root_features、serialize_matrix、parse_matrix、SVD 求解）

本模块保留节点编排入口（calibrate_colors、match_neutral_colors、compute_*、correct_*）
并**重新导出全部公共名**——节点导入面（``from ...core.color import X``）、离线转换工具
（按路径加载 core/color.py）与冻结契约引用均不变。srgb 线性空间转换与首帧转换转发
core.tensors / 本模块局部定义。
"""

from __future__ import annotations

import json
import logging

import cv2
import numpy as np

from .color_chart import (
    CHART_RESOURCE,
    GRAY_PRESET,
    MIN_SOURCE_LINEAR,
    calibration_rgb_u8,
    detect_chart_quad,
    detect_gray_patches,
    draw_chart_grid,
    draw_gray_grid,
    gray_grid_rois,
    order_chart_corners,
    sample_chart_patches,
    sample_rgb_roi,
)
from .color_transfer import (
    gaussian_pyramid,
    histogram_match,
    laplacian_pyramid,
    linear_correct,
    reconstruct_pyramid,
    reinhard_lab,
    wavelet_transfer,
)
from .matrix_protocol import (
    apply_color_matrix,
    basis_definition,
    colour_library,
    fit_error_outputs,
    matrix_color_space,
    parse_matrix,
    root_features,
    serialize_matrix,
    solve_color_correction,
    verify_colour_basis,
)
from .tensors import first_image_uint8_rgb, uint8_rgb_to_image

logger = logging.getLogger(__name__)

__all__ = [
    "CHART_RESOURCE",
    "GRAY_PRESET",
    "MIN_SOURCE_LINEAR",
    "apply_color_matrix",
    "basis_definition",
    "calibrate_colors",
    "calibration_rgb_u8",
    "colour_library",
    "compute_color_matrix",
    "compute_white_balance",
    "correct_color_image",
    "correct_white_balance",
    "detect_chart_quad",
    "detect_gray_patches",
    "draw_chart_grid",
    "draw_gray_grid",
    "extract_neutral_mean",
    "fit_error_outputs",
    "gaussian_pyramid",
    "gray_grid_rois",
    "histogram_match",
    "laplacian_pyramid",
    "linear_correct",
    "match_neutral_colors",
    "matrix_color_space",
    "order_chart_corners",
    "parse_matrix",
    "parse_rgb_values",
    "reconstruct_pyramid",
    "reinhard_lab",
    "rgb_tensor",
    "rgb_u8",
    "root_features",
    "sample_chart_patches",
    "sample_rgb_roi",
    "serialize_matrix",
    "solve_color_correction",
    "solve_white_balance",
    "srgb_to_linear",
    "linear_to_srgb",
    "verify_colour_basis",
    "wavelet_transfer",
]


def rgb_u8(tensor):
    """首帧转 uint8 RGB；与 core.tensors.first_image_uint8_rgb 同一算法，转发以避免双实现漂移。"""
    return first_image_uint8_rgb(tensor)


def rgb_tensor(array):
    """uint8 RGB 数组转 [1,H,W,C] float32 张量；转发 core.tensors 避免双实现漂移（审查 M0）。"""
    return uint8_rgb_to_image(array)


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
    for line_number, line in enumerate(text.strip().splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.replace(",", " ").replace("\t", " ").split()
        if len(parts) < 3:
            raise ValueError(f"标准 RGB 第 {line_number} 行不是三个数值：{line!r}")
        try:
            values.append([float(value) for value in parts[:3]])
        except ValueError as error:
            raise ValueError(f"标准 RGB 第 {line_number} 行包含非数值：{line!r}") from error
    result = np.asarray(values, dtype=np.float64).reshape(-1, 3)
    if not np.isfinite(result).all() or np.any(result < 0) or np.any(result > 255):
        raise ValueError("标准 RGB 值必须是 0 至 255 内的有限数值")
    return result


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


def solve_white_balance(src, tgt):
    # 任一 patch 出现近零通道（<1/255 线性值）时该块不可信：直接除会得到 ~1e10 增益并
    # 在亮度归一化后主导全部通道（审查 B1）。显式排除并告警；全部无效或权重全零时明确报错。
    valid = np.all(src > MIN_SOURCE_LINEAR, axis=1)
    dropped = int((~valid).sum())
    if dropped:
        logger.warning("白平衡采样含 %s 个近黑/无效块（任一通道 < 1/255 线性值），已排除", dropped)
    if not valid.any():
        raise ValueError("白平衡源采样全部为近黑块（任一通道 < 1/255 线性值），无法估计增益；请检查灰阶条曝光或遮挡")
    src = src[valid]
    tgt = tgt[valid]
    weights = np.max(tgt, axis=1) ** 2
    total_weight = weights.sum()
    if total_weight <= 0:
        raise ValueError("白平衡目标标准值全为 0，无法估计增益；请提供有效的目标灰阶值")
    weights = weights / total_weight
    gains_per_patch = tgt / src
    gains_raw = gains_per_patch.T @ weights
    lum_coeffs = np.array([0.2126, 0.7152, 0.0722])
    lum_gain = np.dot(gains_raw, lum_coeffs)
    gains = gains_raw / lum_gain
    return np.diag(gains)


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
        logger.debug("[RefMatch] 降采样: %s×%s → %s×%s", w_src, h_src, new_w_s, new_h_s)
    else:
        src_down = src_rgb
        ref_down = ref_rgb
    src_f = src_down.astype(np.float64) / 255.0
    ref_f = ref_down.astype(np.float64) / 255.0
    src_lin = srgb_to_linear(src_f)
    ref_lin = srgb_to_linear(ref_f)
    src_neutral, src_n = extract_neutral_mean(src_lin, neutral_threshold)
    ref_neutral, ref_n = extract_neutral_mean(ref_lin, neutral_threshold)
    # 源中性区近黑时直接除会产出 ~1e9 量级增益并饱和整图（审查 B2）；显式拒绝。
    if np.any(src_neutral < MIN_SOURCE_LINEAR):
        raise ValueError(
            "源图中性区过暗（均值 < 1/255 线性值），无法估计白平衡增益；"
            f"实测 src_neutral_linear={src_neutral.tolist()}，请检查源图曝光"
        )
    logger.debug("[RefMatch] 中性像素: src=%s, ref=%s", src_n, ref_n)
    logger.debug("[RefMatch] 源中性区 linear: R=%.4f, G=%.4f, B=%.4f", src_neutral[0], src_neutral[1], src_neutral[2])
    logger.debug(
        "[RefMatch] 参考中性区 linear: R=%.4f, G=%.4f, B=%.4f",
        ref_neutral[0],
        ref_neutral[1],
        ref_neutral[2],
    )
    gains = ref_neutral / src_neutral
    M = np.diag(gains)
    lum_coeffs = np.array([0.2126, 0.7152, 0.0722])
    lum_gain = np.dot(gains, lum_coeffs)
    logger.debug("[RefMatch] 增益: R=%.4f, G=%.4f, B=%.4f", gains[0], gains[1], gains[2])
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
    logger.debug("[RefMatch] 曝光变化: %+.1f%%, 匹配误差: %.2f%%", (lum_gain - 1) * 100, match_error * 100)
    return (rgb_tensor(corrected), gain_json, info_json)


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
    corners = None
    detected = False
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
        target = np.load(CHART_RESOURCE, allow_pickle=False)  # QC25 .prk 24×3 标准色卡
    else:
        return ("", "[]", "请提供 target_values 或启用 use_preset", rgb_tensor(np.zeros((64, 64, 3), dtype=np.uint8)))
    if target.max() > 10:
        target = target / 255.0
    count = min(len(source), len(target))
    source, target = (source[:count], target[:count])
    if reverse_rows and reverse_rows.strip():
        # 审查 M12：曾静默丢弃非法项且特殊 Unicode 数字触发未捕获 ValueError；显式解析。
        rows = []
        for value in reverse_rows.split(","):
            if not value.strip():
                continue
            try:
                rows.append(int(value.strip()))
            except ValueError as error:
                raise ValueError(f"reverse_rows 必须是逗号分隔的零起始行号，无法解析项：{value.strip()!r}") from error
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
    debug = draw_chart_grid(rgb_u8(source_image), chart_rows, chart_cols, sample_radius, corners, detected)
    logger.info("色卡校正：%s 个采样，%s 阶，求解路径 %s", count, poly_order, backend)
    return (matrix_json, samples, errors, rgb_tensor(debug))


def compute_white_balance(
    source_image, num_patches=6, sample_shrink=0.15, use_preset=True, reverse_patches=False, custom_ref_values=""
):
    # use_preset 由节点 Schema 传入（契约控件）：True 时自定义值为空回退内置灰阶（与
    # False 同一有效行为，见 tooltip）。曾登记为死参数（审查 L0），因节点以位置参数调用
    # 保留形参；语义由 custom_ref_values 分支体现，不单独读取。
    _ = use_preset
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
