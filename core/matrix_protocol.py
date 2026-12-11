"""校正矩阵协议（M3 拆分，2026-12-11）：有序 Finlayson2015 基函数、colour-science 桥、
SVD 求解、协议序列化与解析；供生产与消费两端共享。"""
from __future__ import annotations

import importlib
import json
import logging

import cv2
import numpy as np


logger = logging.getLogger(__name__)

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
    # 审查 M4：色块数少于基函数数时 SVD 静默输出最小范数解，矩阵不可信；显式拒绝。
    effective_rank = int((singular_values > 1e-06).sum())
    if effective_rank < features.shape[1]:
        raise ValueError(
            f"色块数不足以求解 {features.shape[1]} 列基函数（有效秩 {effective_rank}）；"
            "请补充色块或降低多项式阶数"
        )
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
