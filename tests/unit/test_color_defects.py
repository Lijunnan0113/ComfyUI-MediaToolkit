import json

import cv2
import numpy as np
import pytest
import torch
from mediatoolkit.core.color import (
    GRAY_PRESET,
    detect_gray_patches,
    extract_neutral_mean,
    histogram_match,
    linear_correct,
    root_features,
    solve_white_balance,
)


def test_histogram_identity_preserves_pixel_positions():  # D-C01
    image = np.repeat(np.array([[200, 10], [100, 50]], dtype=np.uint8)[..., None], 3, axis=2)
    np.testing.assert_array_equal(histogram_match(image, image, 1.0), image)


def test_small_neutral_image_uses_available_pixels():  # D-C02
    mean, count = extract_neutral_mean(np.full((8, 8, 3), 0.5), 12.0)
    np.testing.assert_array_equal(mean, [0.5, 0.5, 0.5])
    assert count == 64


def test_linear_correct_solves_target_to_reference_direction():
    """B0 回归（2026-12-11）：t→r 回归须以目标协方差为分母，输出逼近参考而非反向。"""
    rng = np.random.default_rng(20261211)
    target = (rng.random((50000, 3)).astype(np.float32) * 200 + 20).reshape(200, 250, 3)
    mapping = np.array(
        [[1.105, 0.099, 0.0], [0.277, 0.909, 0.201], [0.0, 0.422, 1.143]], dtype=np.float32
    )
    flat_target = target.reshape(-1, 3)
    reference = np.clip(flat_target @ mapping + rng.normal(0, 2.0, (50000, 3)).astype(np.float32), 0, 255)
    ref_img = reference.reshape(200, 250, 3)

    output = linear_correct(target, ref_img, 1.0).reshape(-1, 3).astype(np.float32)
    fixed_mae = np.abs(output - reference).mean()
    identity_mae = np.abs(flat_target - reference).mean()
    # 修复前实际施加正确映射之逆，MAE ≈ 45（与恒等映射同量级）；修复后应远低于恒等。
    assert fixed_mae < identity_mae / 5


def test_root_basis_is_homogeneous_at_every_degree():
    rgb = np.array([[0.2, 0.3, 0.4], [0.1, 0.6, 0.8], [0, 0, 0]])
    for degree in range(1, 5):
        np.testing.assert_allclose(
            root_features(rgb * 0.5, degree),
            root_features(rgb, degree) * 0.5,
            rtol=1e-13,
            atol=1e-15,
        )


def test_solve_white_balance_excludes_near_black_patches(caplog):
    """B1 回归（2026-12-11）：近零源块须排除告警。

    旧实现用 eps=1e-10 兜底：单块单通道为零时坏块增益 ~1e9 主导归一化，
    把 G/B 通道增益清零（整图变红）；排除后应与剔除该块的干净输入完全一致。
    """
    target = GRAY_PRESET[:6] / 255
    source = target * 0.5
    source[2] = 0.0  # 第 3 块全零（旧实现 → diag=[4.7, ~0, ~0]）
    with caplog.at_level("WARNING"):
        matrix = solve_white_balance(source, target)
    assert "近黑" in caplog.text
    clean = np.delete(source, 2, axis=0)
    clean_target = np.delete(target, 2, axis=0)
    np.testing.assert_array_equal(matrix, solve_white_balance(clean, clean_target))


def test_solve_white_balance_rejects_all_degenerate_inputs():
    """B1 回归：全部块近黑 / 目标标准值全零须 ValueError，不静默输出退化矩阵。"""
    with pytest.raises(ValueError, match="近黑"):
        solve_white_balance(np.zeros((6, 3)), GRAY_PRESET[:6] / 255)
    with pytest.raises(ValueError, match="全为 0"):
        solve_white_balance(GRAY_PRESET[:6] / 255, np.zeros((6, 3)))


def test_match_neutral_colors_rejects_dark_neutral_region():
    """B2 回归（2026-12-11）：源中性区近黑须 ValueError，不输出 1e9 量级增益与饱和图。"""
    from mediatoolkit.nodes.color.match_neutral_colors import MatchNeutralColors

    reference = torch.full((1, 35, 42, 3), 0.494)
    with pytest.raises(ValueError, match="中性区过暗"):
        MatchNeutralColors.execute(torch.zeros(1, 30, 40, 3), reference)
    with pytest.raises(ValueError, match="中性区过暗"):
        MatchNeutralColors.execute(torch.full((1, 30, 40, 3), 2 / 255), reference)


def test_root_basis_column_order_matches_declared_basis_without_colour():
    """B5 回归（2026-12-11）：E-03 有序基函数身份须有执行中校验，不依赖 colour 库。

    D-C03 登记 2 阶顺序 RG,GB,RB；对单位向量逐列锁定 root_features 输出列与
    basis_definition(degree) 声明的有序基一一对应——项序错位时本用例必失败。
    """
    from mediatoolkit.core.color import basis_definition

    unit = np.eye(3)
    for degree in (1, 2, 3, 4):
        definitions = basis_definition(degree)
        features = root_features(unit, degree)
        assert features.shape == (3, len(definitions))
        for column, term in enumerate(definitions):
            r, g, b = term["powers"]
            product = unit[:, 0] ** r * unit[:, 1] ** g * unit[:, 2] ** b
            expected = np.zeros(3) if product.sum() == 0 else product ** (1 / term["root"])
            np.testing.assert_array_equal(features[:, column], expected)


def _chart_with_quad_border():
    """白底 + 黑边框四边形 + 内部彩色块网格；detect_chart_quad 的可控主路径输入。

    色块须含通道差异（纯灰块会使特征矩阵秩 1，被 M4 秩检查正确拒绝）。
    """
    img = np.full((240, 320, 3), 235, dtype=np.uint8)
    cv2.rectangle(img, (40, 30), (280, 210), (30, 30, 30), thickness=3)
    patch_colors = [
        (200, 60, 60), (60, 200, 60), (60, 60, 200),
        (220, 180, 40), (140, 60, 180), (60, 180, 180),
    ]
    for index, (cx, cy) in enumerate(
        (80 + col * 80, 70 + row * 70) for row in range(2) for col in range(3)
    ):
        cv2.rectangle(img, (cx - 20, cy - 20), (cx + 20, cy + 20), patch_colors[index], thickness=-1)
    return img


def test_chart_quad_detection_covers_default_enabled_path():
    """B6 回归（2026-12-11）：detect_chart=True（节点默认）的四边形检测主路径须有执行断言。

    检测成功时 debug 画绿色角点多边形；回退时画红色全图网格；两路径采样网格不同，
    求解矩阵不同。任何角点排序/透视校正回归都会被本用例暴露。
    """
    from mediatoolkit.core.color import detect_chart_quad, order_chart_corners
    from mediatoolkit.nodes.color.compute_color_correction import ComputeColorCorrection

    img = _chart_with_quad_border()
    rectified, corners, detected = detect_chart_quad(img)
    assert detected and corners is not None
    assert rectified.shape[0] > 1 and rectified.shape[1] > 1
    # 角点顺序: tl, tr, br, bl（和最小/最大 + 剩余按 x 排序）
    ordered = order_chart_corners(corners)
    assert ordered[0].sum() <= ordered[2].sum()
    assert ordered[0][0] < ordered[1][0] and ordered[3][0] < ordered[2][0]

    tensor = torch.from_numpy(img.astype(np.float32) / 255).unsqueeze(0)
    target_values = "240 240 240\n128 128 128\n60 60 60"
    out = ComputeColorCorrection.execute(tensor, 1, 2, 3, 5, False, True, target_values)
    debug = (out.result[3].numpy()[0] * 255).astype(np.uint8)
    green = int(np.all(np.abs(debug.astype(int) - np.array([0, 255, 0])) < 30, axis=-1).sum())
    assert green > 100  # 角点多边形已绘制

    out_fallback = ComputeColorCorrection.execute(tensor, 1, 2, 3, 5, False, False, target_values)
    debug_fallback = (out_fallback.result[3].numpy()[0] * 255).astype(np.uint8)
    red = int(np.all(np.abs(debug_fallback.astype(int) - np.array([255, 0, 0])) < 30, axis=-1).sum())
    assert red > 100  # 回退网格已绘制
    assert not np.array_equal(np.array(json.loads(out.result[0])["matrix"]), np.array(json.loads(out_fallback.result[0])["matrix"]))


def test_dark_uint8_chart_uses_same_normalized_space_as_consumer(monkeypatch):  # D-C04
    import torch
    from mediatoolkit.core import matrix_protocol
    from mediatoolkit.nodes.color.apply_color_correction import ApplyColorCorrection
    from mediatoolkit.nodes.color.compute_color_correction import ComputeColorCorrection

    patches = np.array([[[2, 1, 1], [1, 2, 1], [1, 1, 2]]], dtype=np.uint8)
    image_array = np.repeat(np.repeat(patches, 30, axis=0), 30, axis=1)
    image = torch.from_numpy(image_array.astype(np.float64) / 255).unsqueeze(0)
    # 审计 T1：被测求解/应用路径读 matrix_protocol.colour_library，须 patch 该模块全局。
    monkeypatch.setattr(matrix_protocol, "colour_library", lambda: None)
    outputs = ComputeColorCorrection.execute(image, 1, 1, 3, 1, False, False, "120 60 60\n60 120 60\n60 60 120")
    corrected = ApplyColorCorrection.execute(image, outputs.result[0]).result[0]
    actual = corrected.numpy()[0, 15, [15, 45, 75]] * 255
    expected = np.array([[120, 60, 60], [60, 120, 60], [60, 60, 120]])
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1.00001)


def test_detect_gray_patches_success_path_finds_all_dividers():
    """M21（2026-12-11）：梯度检测成功路径零覆盖——唯一白平衡数值基线走的是回退分支。

    构造带水平分割行、六个被亮分隔条隔开的灰块图：断言 ROI 数量、顺序与中心落位。
    """
    img = np.full((200, 480, 3), 128, dtype=np.uint8)
    for y in range(100):
        img[y, :] = (y * 2, 255 - y, 128)
    noise = np.random.default_rng(7).integers(-10, 11, img.shape, dtype=np.int16)
    img = np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    patch_centers = [40 + i * 80 for i in range(6)]
    for i, cx in enumerate(patch_centers):
        cv2.rectangle(img, (cx - 30, 130), (cx + 30, 190), (int(40 + i * 40),) * 3, thickness=-1)
    for i in range(5):
        x = 80 + i * 80
        img[125:195, x - 5 : x + 5] = 255

    rois, strip_top, strip_bottom = detect_gray_patches(img, 6, 0.15)
    assert strip_top >= 125 and strip_bottom <= 195
    assert len(rois) == 6
    detected_centers = [cx for cx, _cy, _half in rois]
    for detected, expected in zip(detected_centers, patch_centers):
        assert abs(detected - expected) <= 15
    assert detected_centers == sorted(detected_centers)


def test_detect_gray_patches_rejects_missing_dividers():
    """M21：锁定分隔条不足 raise 分支（均一图无梯度）。"""
    uniform = np.full((200, 480, 3), 128, dtype=np.uint8)
    with pytest.raises(ValueError, match="分隔条不足|垂直分隔条不足"):
        detect_gray_patches(uniform, 6, 0.15)


def test_reverse_rows_reorders_patches_and_rejects_invalid_items():
    """审计 C1（F7）：M12 reverse_rows 分支零覆盖——合法行翻转与非法项报错。

    色块须含通道差异（纯灰块特征矩阵秩 1，被 M4 秩检查拒绝）。
    """
    from mediatoolkit.nodes.color.compute_color_correction import ComputeColorCorrection

    patches = np.zeros((3, 4, 3), dtype=np.uint8)
    patches[0] = (30, 60, 90)
    patches[1] = (200, 150, 80)
    patches[2] = (90, 200, 110)
    # 行内两列取不同色（否则行翻转前后源序列不可区分）；再逐列加深第二列。
    patches[:, 1] = np.clip(patches[:, 0].astype(int) + 25, 0, 255).astype(np.uint8)
    image = torch.from_numpy((np.repeat(np.repeat(patches, 8, axis=0), 8, axis=1) / 255).astype(np.float32)).unsqueeze(0)
    # 6 行目标对齐 3 行×2 列全部采样（count 截断取前 count 个，不足会退化为秩亏子集）。
    targets = "30 60 90\n55 85 115\n200 150 80\n225 175 105\n90 200 110\n115 225 135"
    reversed_matrix, reversed_samples, _, _ = ComputeColorCorrection.execute(
        image, 1, 3, 2, 4, False, False, targets, "1"
    )
    forward_matrix, forward_samples, _, _ = ComputeColorCorrection.execute(
        image, 1, 3, 2, 4, False, False, targets, ""
    )
    assert reversed_matrix != forward_matrix  # 行翻转改变源/目标配对，矩阵必然不同
    with pytest.raises(ValueError, match="reverse_rows"):
        ComputeColorCorrection.execute(image, 1, 3, 2, 4, False, False, targets, "1,x")


def test_white_balance_reverse_patches_and_sample_ratio_paths():
    """审计 C1（F7）：reverse_patches 翻转与 sample_ratio<1.0 降采样路径零覆盖。"""
    from mediatoolkit.nodes.color.compute_white_balance import ComputeWhiteBalance
    from mediatoolkit.nodes.color.match_neutral_colors import MatchNeutralColors

    rng = np.random.default_rng(9)
    grid = rng.integers(60, 200, (6, 3), dtype=np.uint8)
    grid = np.repeat(grid[:, None, :], 10, axis=1)  # (6,10,3)：每行 10 列同值
    image = torch.from_numpy((np.repeat(np.repeat(grid, 10, axis=0), 10, axis=1) / 255).astype(np.float32)).unsqueeze(0)
    reversed_text, _, _, _ = ComputeWhiteBalance.execute(image, 6, 0.15, False, True, "")
    forward_text, _, _, _ = ComputeWhiteBalance.execute(image, 6, 0.15, False, False, "")
    assert json.loads(reversed_text)["matrix"] is not None
    # 加权增益聚合对 patch 置换不变（gains_raw = gains_per_patch.T @ weights 的数学性质），
    # reverse_patches 的可观察面是分支执行与误差统计有效，不承诺矩阵差异。
    assert json.loads(reversed_text)["fit_error_mean"] >= 0
    assert json.loads(forward_text)["fit_error_mean"] >= 0

    # sample_ratio<1.0 降采样：大幅缩小图仍可求解（图 ≥100px 时按比例缩）。
    source = torch.full((1, 120, 120, 3), 0.4)
    reference = torch.full((1, 120, 120, 3), 0.6)
    output, gains, _ = MatchNeutralColors.execute(source, reference, sample_ratio=0.5)
    assert output.shape == (1, 120, 120, 3)
    assert np.isfinite(json.loads(gains)["matrix"]).all()


def test_white_balance_custom_ref_values_and_insufficient_patches_status():
    """审计 C1（F7）：custom_ref_values 正常解析与色块不足状态返回零覆盖。"""
    from mediatoolkit.nodes.color.compute_white_balance import ComputeWhiteBalance

    image = torch.ones((1, 8, 8, 3)) * 0.5
    matrix, samples, error, debug = ComputeWhiteBalance.execute(image, 3, 0.15, False, False, "200 200 200\n100 100 100\n50 50 50")
    info = json.loads(matrix)
    assert info["color_space"] == "linear_srgb" and len(info["matrix"][0]) == 3
    assert json.loads(samples) and len(json.loads(samples)) == 3

    # 色块不足：灰阶检测与网格回退均无法在 <3 个不同采样下求解时返回状态文本。
    # 现实现网格回退总能取 3 个 ROI，故该状态分支仅在采样与目标截断后 count<3 时出现；
    # 用 6 块图配 2 行自定义目标触发 min 截断到 2。
    uniform = torch.ones((1, 60, 90, 3)) * 0.5
    status_matrix, status_samples, status_error, status_debug = ComputeWhiteBalance.execute(
        uniform, 6, 0.15, False, False, "120 120 120\n120 120 120"
    )
    assert status_matrix == "" and status_error.startswith("色块不足")
