import json
from pathlib import Path

import numpy as np
import pytest
import torch
from mediatoolkit.core import color, matrix_protocol
from mediatoolkit.nodes.color.apply_color_correction import ApplyColorCorrection
from mediatoolkit.nodes.color.apply_white_balance import ApplyWhiteBalance
from mediatoolkit.nodes.color.calibrate_colors import CalibrateColorsFromReference
from mediatoolkit.nodes.color.compute_color_correction import ComputeColorCorrection
from mediatoolkit.nodes.color.compute_white_balance import ComputeWhiteBalance
from mediatoolkit.nodes.color.match_neutral_colors import MatchNeutralColors
from mediatoolkit.nodes.color.rgb_to_hex import RGBToHex
from mediatoolkit.nodes.color.sample_corner_rgb import SampleCornerRGB

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NODES = (
    ComputeColorCorrection,
    ApplyColorCorrection,
    ComputeWhiteBalance,
    ApplyWhiteBalance,
    CalibrateColorsFromReference,
    MatchNeutralColors,
    SampleCornerRGB,
    RGBToHex,
)


def result(node_output):
    return node_output.result


@pytest.mark.parametrize("method", ["reinhard_lab", "linear_correct", "wavelet"])
@pytest.mark.parametrize("strength", [0.0, 0.65, 1.0])
def test_calibration_unchanged_baseline(method, strength):
    with np.load(FIXTURES / "color_baseline.npz") as values:
        output = result(
            CalibrateColorsFromReference.execute(
                torch.from_numpy(values["reference"]),
                torch.from_numpy(values["target"]),
                method,
                strength,
                torch.from_numpy(values["mask"]),
            )
        )[0]
        np.testing.assert_array_equal(output.numpy(), values[f"calibrate_{method}_{strength}"])
        assert output.dtype == torch.float32 and output.device.type == "cpu"
        assert output.shape == (1, 37, 41, 3)


def test_reference_match_unchanged_baseline():
    with np.load(FIXTURES / "color_baseline.npz") as values:
        output, gains, _ = result(
            MatchNeutralColors.execute(
                torch.from_numpy(values["neutral_source"]),
                torch.from_numpy(values["neutral_reference"]),
            )
        )
        np.testing.assert_array_equal(output.numpy(), values["neutral_matched"])
        np.testing.assert_array_equal(json.loads(gains)["matrix"], values["neutral_gains"])


def test_white_balance_e02_preserves_actual_space_and_numeric_baseline():
    with np.load(FIXTURES / "color_baseline.npz") as values:
        matrix, samples, _, debug = result(ComputeWhiteBalance.execute(torch.from_numpy(values["gray_chart"])))
        info = json.loads(matrix)
        assert info["color_space"] == "linear_srgb"
        assert "linearize_gamma" not in info
        # CI 多环境（numpy/OpenBLAS 版本差异）实测矩阵尾数差 ≤2.3e-16；基线比对放宽到浮点容差。
        np.testing.assert_array_almost_equal(info["matrix"], values["white_matrix"], decimal=15)
        np.testing.assert_array_almost_equal(json.loads(samples), values["white_samples"], decimal=15)
        # white_debug 是 OpenCV 标注可视化（polylines/circle/putText），跨 OpenCV 后端的
        # 线宽/抗锯齿渲染不同：CI 实测差异像素占 0.36%、单像素最大差 0.188（标注线整格
        # 偏移+半透明混合）。数值契约只覆盖：形状/dtype/值域/差异占比上限（0.5%）与
        # 单像素差上限（0.2）；矩阵/samples 仍为 decimal=15 严格基线。
        debug_actual = debug.numpy()
        debug_expected = values["white_debug"]
        assert debug_actual.shape == debug_expected.shape and debug_actual.dtype == debug_expected.dtype
        assert float(debug_actual.min()) >= 0.0 and float(debug_actual.max()) <= 1.0
        annotation_delta = np.abs(debug_actual.astype(np.float64) - debug_expected.astype(np.float64))
        mismatch_ratio = float((annotation_delta > 0.02).mean())
        assert mismatch_ratio <= 0.005, (mismatch_ratio, annotation_delta.max())
        assert float(annotation_delta.max()) <= 0.2, float(annotation_delta.max())
        output = result(ApplyWhiteBalance.execute(torch.from_numpy(values["target"]), matrix))[0]
        np.testing.assert_array_almost_equal(output.numpy(), values["white_corrected"], decimal=15)
    assert "linearize_gamma" not in [entry.id for entry in ComputeWhiteBalance.define_schema().inputs]
    # 审计 T3：E-02"旧两种 gamma 值等价"的执行验证在 test_workflow_conversion.py
    # （test_e02_positional_widgets_preserves_following_parameters 参数化两种取值）；
    # 此处 fixture 值仅作出处记录。
    assert json.loads((FIXTURES / "color_baseline.json").read_text(encoding="utf-8"))[
        "white_balance_both_gamma_values_equal"
    ]


@pytest.mark.parametrize("degree", [1, 2, 3, 4])
def test_root_basis_matches_installed_colour_science(degree):
    colour = pytest.importorskip("colour")
    rgb = np.random.default_rng(41).random((64, 3))
    expected = colour.characterisation.polynomial_expansion_Finlayson2015(
        rgb, degree=degree, root_polynomial_expansion=True
    )
    np.testing.assert_allclose(color.root_features(rgb, degree), expected, rtol=1e-13, atol=1e-15)
    np.testing.assert_array_equal(
        color.root_features(np.zeros((2, 3)), degree),
        np.zeros((2, (3, 6, 13, 22)[degree - 1])),
    )


@pytest.mark.parametrize("producer_has_library", [False, True])
@pytest.mark.parametrize("consumer_has_library", [False, True])
@pytest.mark.parametrize("degree", [1, 2, 3, 4])
def test_protocol_roundtrip_library_presence_combinations(
    monkeypatch, producer_has_library, consumer_has_library, degree
):
    """审计 T1 修复：patch 目标须是 matrix_protocol（被测函数的实际模块全局）。

    M3 重构把 solve_color_correction/apply_color_matrix 挪到 core/matrix_protocol.py，
    函数体读 matrix_protocol 的全局名；patch color.colour_library 只改 color 模块属性，
    对实际求解路径无效。本组合（含无库回退分支）依赖 pytest.importorskip("colour")，
    仅在有 colour 的环境执行；无库环境整体跳过，回退分支由 fake colour 模拟另行覆盖
    （见 test_no_library_fallback_uses_protocol_basis_without_colour）。
    """
    library = pytest.importorskip("colour")
    random = np.random.default_rng(55)
    source = random.uniform(0.01, 0.9, (120, 3))
    features = color.root_features(source, degree)
    coefficients = random.uniform(0, 0.015, (3, features.shape[1]))
    coefficients[:, :3] += np.eye(3) * 0.75
    target = features @ coefficients.T
    monkeypatch.setattr(matrix_protocol, "colour_library", lambda: library if producer_has_library else None)
    matrix, fitted, backend = color.solve_color_correction(source, target, degree)
    text = color.serialize_matrix(matrix, "color_correction", degree, producer_backend=backend)
    parsed, parsed_degree = color.parse_matrix(text, "color_correction")
    monkeypatch.setattr(matrix_protocol, "colour_library", lambda: library if consumer_has_library else None)
    corrected = color.apply_color_matrix(source, parsed, parsed_degree)
    np.testing.assert_allclose(fitted, target, rtol=1e-10, atol=1e-11)
    np.testing.assert_allclose(corrected, target, rtol=1e-10, atol=1e-11)
    assert backend.startswith("colour-science:") == producer_has_library


def test_no_library_fallback_uses_protocol_basis_without_colour(monkeypatch):
    """审计 T1 配套：无库回退分支（solve/apply 的 numpy 路径）在不依赖真实 colour 安装时必须可执行。

    M3 重构后该分支从未被任何环境执行过（组合用例在无库环境跳过、有库环境 patch 失效）；
    本用例直接 patch matrix_protocol.colour_library 返回 None，机械验证回退路径：
    backend 为 numpy-svd 且经 serialize→parse→apply 往返仍满足最小二乘。
    """
    random = np.random.default_rng(77)
    source = random.uniform(0.01, 0.9, (40, 3))
    features = color.root_features(source, 2)
    coefficients = random.uniform(0, 0.015, (3, features.shape[1]))
    coefficients[:, :3] += np.eye(3) * 0.6
    target = features @ coefficients.T
    monkeypatch.setattr(matrix_protocol, "colour_library", lambda: None)
    matrix, fitted, backend = color.solve_color_correction(source, target, 2)
    assert backend == "numpy-svd-cutoff-1e-6"
    np.testing.assert_allclose(fitted, target, rtol=1e-10, atol=1e-11)
    text = color.serialize_matrix(matrix, "color_correction", 2)
    parsed, parsed_degree = color.parse_matrix(text, "color_correction")
    corrected = color.apply_color_matrix(source, parsed, parsed_degree)
    np.testing.assert_allclose(corrected, target, rtol=1e-10, atol=1e-11)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda info: info.pop("schema_version"),
        lambda info: info.update(color_space="linear_srgb"),
        lambda info: info.update(basis_id="unproven"),
        lambda info: info["basis"].reverse(),
        lambda info: info.update(matrix_shape=[3, 6]),
        lambda info: info.update(matrix=[[float("nan"), 0, 0], [0, 1, 0], [0, 0, 1]]),
        lambda info: info.update(matrix=[1, 2, 3]),
    ],
)
def test_protocol_rejects_unknown_or_inconsistent_matrices(mutate):
    info = json.loads(color.serialize_matrix(np.eye(3), "color_correction"))
    mutate(info)
    with pytest.raises(ValueError):
        color.parse_matrix(json.dumps(info), "color_correction")


def test_old_matrix_not_guessed():
    with pytest.raises(ValueError, match="重新计算"):
        color.parse_matrix(json.dumps({"matrix": np.eye(3).tolist(), "degree": 1}), "color_correction")


def test_neutral_small_images_return_finite_results():
    source = torch.full((2, 8, 8, 3), 0.5)
    reference = torch.full((1, 7, 7, 3), 0.6)
    output, gains, _ = result(MatchNeutralColors.execute(source, reference))
    assert output.shape == (1, 8, 8, 3)
    assert np.isfinite(json.loads(gains)["matrix"]).all()


def test_histogram_repeated_values_remain_equal_and_monotonic():
    target = np.repeat(np.array([[200, 10], [200, 50]], dtype=np.uint8)[..., None], 3, axis=2)
    reference = np.repeat(np.array([[120, 40], [180, 80]], dtype=np.uint8)[..., None], 3, axis=2)
    output = color.histogram_match(target, reference, 1)
    assert output[0, 0, 0] == output[1, 0, 0]
    assert output[0, 1, 0] <= output[1, 1, 0] <= output[0, 0, 0]
    np.testing.assert_array_equal(color.histogram_match(target, reference, 0), target)


def test_rgb_hex_priority_and_corner_sampling():
    assert result(RGBToHex.execute()) == ("#FFFFFF",)
    assert result(RGBToHex.execute(0, 0, 0, 0)) == ("#000000",)
    assert result(RGBToHex.execute(0x123456, 0, 0, 0)) == ("#123456",)
    image = torch.zeros((2, 4, 5, 4), dtype=torch.float64)
    image[0, ..., :3] = torch.tensor([0.25, 0.5, 0.75])
    image[1] = 1
    assert result(SampleCornerRGB.execute(image)) == (64, 128, 191)


def test_schema_native_v3_explanations_and_order():
    for node in NODES:
        schema = node.define_schema()
        assert schema.node_id.startswith("MediaToolkit_") and schema.description
        assert "CHW" not in schema.display_name
        assert not schema.is_output_node and not schema.is_input_list
        assert isinstance(node.__dict__["define_schema"], classmethod)
        assert isinstance(node.__dict__["execute"], classmethod)
        assert all(entry.tooltip for entry in schema.inputs + schema.outputs)
    assert [entry.id for entry in ComputeColorCorrection.define_schema().outputs] == [
        "correction_matrix",
        "sample_rgb",
        "fit_error",
        "debug_grid",
    ]
    assert [entry.id for entry in ComputeWhiteBalance.define_schema().outputs] == [
        "white_balance_matrix",
        "sample_rgb",
        "fit_error",
        "debug_grid",
    ]


@pytest.mark.parametrize("value", [-1, 256, float("nan"), True, 1.5])
def test_rgb_inputs_validate_connected_api_values(value):
    with pytest.raises(ValueError):
        RGBToHex.execute(0, value, 0, 0)


def test_missing_target_preserves_status_outputs():
    outputs = result(ComputeColorCorrection.execute(torch.ones((2, 8, 8, 3)), use_preset=False, detect_chart=False))
    assert outputs[:3] == ("", "[]", "请提供 target_values 或启用 use_preset")
    assert outputs[3].shape == (1, 64, 64, 3)


@pytest.mark.parametrize("producer_has_library", [False, True])
@pytest.mark.parametrize("consumer_has_library", [False, True])
@pytest.mark.parametrize("degree", [1, 2, 3, 4])
def test_nodes_chart_json_apply_first_frame(monkeypatch, producer_has_library, consumer_has_library, degree):
    """审计 T1 修复：同 test_protocol_roundtrip，patch 打在 matrix_protocol；有 colour 环境才执行。"""
    library = pytest.importorskip("colour")
    patches = np.random.default_rng(81).integers(1, 255, (8, 8, 3), dtype=np.uint8)
    chart_array = np.repeat(np.repeat(patches, 30, axis=0), 30, axis=1)
    chart = torch.from_numpy(chart_array.astype(np.float32) / 255).unsqueeze(0)
    chart_batch = torch.cat((chart, torch.zeros_like(chart)))
    source = color.rgb_u8(chart_batch)
    samples = color.sample_chart_patches(source, 8, 8, 2)
    singular_values = np.linalg.svd(color.root_features(samples / 255, degree), compute_uv=False)
    assert singular_values[-1] > 1e-6
    target_values = "\n".join(" ".join(str(value) for value in row) for row in samples)
    monkeypatch.setattr(matrix_protocol, "colour_library", lambda: library if producer_has_library else None)
    matrix_text, sample_text, error_text, debug = result(
        ComputeColorCorrection.execute(chart_batch, degree, 8, 8, 2, False, False, target_values)
    )
    np.testing.assert_allclose(json.loads(sample_text), samples, rtol=1e-14, atol=1e-12)
    assert json.loads(error_text)["max_pct"] < 1e-7
    assert debug.shape == chart.shape
    monkeypatch.setattr(matrix_protocol, "colour_library", lambda: library if consumer_has_library else None)
    output = result(ApplyColorCorrection.execute(chart_batch, matrix_text))[0]
    assert output.shape == chart.shape
    # 数学恒等映射在uint8截断边界允许至多一个码值；不改变原内部量化方式。
    np.testing.assert_allclose(output.numpy(), source[None].astype(np.float32) / 255, rtol=0, atol=1 / 255 + 1e-7)


def test_missing_preset_does_not_generate_or_write_resource(monkeypatch, tmp_path):
    missing = tmp_path / "missing.npy"
    monkeypatch.setattr(color, "CHART_RESOURCE", missing)
    with pytest.raises(FileNotFoundError, match="缺少包内"):
        ComputeColorCorrection.execute(torch.ones((1, 8, 8, 3)), detect_chart=False)
    assert not missing.exists()


@pytest.mark.parametrize("text", ["NaN 120 130", "Infinity 120 130", "-1 120 130", "256 120 130"])
def test_nonfinite_and_out_of_range_custom_targets_fail(text):
    with pytest.raises(ValueError, match="有限数值"):
        ComputeWhiteBalance.execute(torch.ones((1, 8, 8, 3)), custom_ref_values=text)


@pytest.mark.parametrize("bad_line", ["badline!!!", "1 2", "x y z"])
def test_malformed_target_line_fails_instead_of_shifting_patches(bad_line):
    # 缺陷回归：坏行曾被静默跳过，后续色块拿到前一行的目标值造成错位。
    text = "242 242 242\n{}\n218 218 218".format(bad_line)
    with pytest.raises(ValueError, match="行"):
        color.parse_rgb_values(text)


def test_extra_columns_and_comments_keep_legacy_semantics():
    assert len(color.parse_rgb_values("242 242 242\n1, 2, 3, x\n# 注释\n\n218 218 218\n")) == 3


def test_protocol_cannot_be_overridden_or_boolean_versioned():
    with pytest.raises(ValueError, match="覆盖协议"):
        color.serialize_matrix(np.eye(3), "color_correction", color_space="linear_srgb")
    info = json.loads(color.serialize_matrix(np.eye(3), "color_correction"))
    info["schema_version"] = True
    with pytest.raises(ValueError):
        color.parse_matrix(json.dumps(info), "color_correction")


def test_protocol_rejects_cross_matrix_type():
    text = color.serialize_matrix(np.eye(3), "white_balance")
    with pytest.raises(ValueError, match="用途"):
        ApplyColorCorrection.execute(torch.ones((1, 2, 2, 3)), text)
