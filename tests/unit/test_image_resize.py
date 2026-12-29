"""Gemini 图像尺寸适配：阶段 01～03 核心计算单元测试（GR-01 至 GR-06）。

本文件独立维护预期分辨率、几何位置与像素参考计算，不从被测实现反推预期结果，
也不导入外部节点包。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import torch
import torch.nn.functional as F
from mediatoolkit.core import image_resize
from mediatoolkit.core.image_resize import (
    AUTO_PRESET_OPTIONS,
    DEFAULT_FIT,
    DEFAULT_PAD_COLOR,
    DEFAULT_PRESET_SIZE,
    FIT_OPTIONS,
    GEMINI_RESOLUTIONS,
    PRESET_OPTIONS,
    GeminiResolution,
    ResizeGeometry,
    compute_native_size,
    compute_resize_geometry,
    parse_pad_color,
    resize_image_for_gemini,
    resolve_target_size,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_AUTO_OPTIONS = (
    "auto",
    "auto (0.5k)",
    "auto (1k)",
    "auto (2k)",
    "auto (4k)",
    "auto (1k | 2k)",
    "auto (2k | 4k)",
)

# 独立转录自 GR-02 尺寸表：按 0.5k -> 1k -> 2k -> 4k，每档按 8:1 -> 1:8 行序排列。
EXPECTED_RESOLUTIONS = (
    # 0.5k (512)
    ("0.5k", "8:1", 1456, 176),
    ("0.5k", "4:1", 1024, 256),
    ("0.5k", "21:9", 784, 336),
    ("0.5k", "16:9", 688, 384),
    ("0.5k", "3:2", 632, 424),
    ("0.5k", "4:3", 600, 448),
    ("0.5k", "5:4", 576, 464),
    ("0.5k", "1:1", 512, 512),
    ("0.5k", "4:5", 464, 576),
    ("0.5k", "3:4", 448, 600),
    ("0.5k", "2:3", 424, 632),
    ("0.5k", "9:16", 384, 688),
    ("0.5k", "1:4", 256, 1024),
    ("0.5k", "1:8", 176, 1456),
    # 1k
    ("1k", "8:1", 2928, 352),
    ("1k", "4:1", 2064, 512),
    ("1k", "21:9", 1584, 672),
    ("1k", "16:9", 1376, 768),
    ("1k", "3:2", 1264, 848),
    ("1k", "4:3", 1200, 896),
    ("1k", "5:4", 1152, 928),
    ("1k", "1:1", 1024, 1024),
    ("1k", "4:5", 928, 1152),
    ("1k", "3:4", 896, 1200),
    ("1k", "2:3", 848, 1264),
    ("1k", "9:16", 768, 1376),
    ("1k", "1:4", 512, 2064),
    ("1k", "1:8", 352, 2928),
    # 2k
    ("2k", "8:1", 5856, 704),
    ("2k", "4:1", 4128, 1024),
    ("2k", "21:9", 3168, 1344),
    ("2k", "16:9", 2752, 1536),
    ("2k", "3:2", 2528, 1696),
    ("2k", "4:3", 2400, 1792),
    ("2k", "5:4", 2304, 1856),
    ("2k", "1:1", 2048, 2048),
    ("2k", "4:5", 1856, 2304),
    ("2k", "3:4", 1792, 2400),
    ("2k", "2:3", 1696, 2528),
    ("2k", "9:16", 1536, 2752),
    ("2k", "1:4", 1024, 4128),
    ("2k", "1:8", 704, 5856),
    # 4k
    ("4k", "8:1", 11712, 1408),
    ("4k", "4:1", 8256, 2048),
    ("4k", "21:9", 6336, 2688),
    ("4k", "16:9", 5504, 3072),
    ("4k", "3:2", 5056, 3392),
    ("4k", "4:3", 4800, 3584),
    ("4k", "5:4", 4608, 3712),
    ("4k", "1:1", 4096, 4096),
    ("4k", "4:5", 3712, 4608),
    ("4k", "3:4", 3584, 4800),
    ("4k", "2:3", 3392, 5056),
    ("4k", "9:16", 3072, 5504),
    ("4k", "1:4", 2048, 8256),
    ("4k", "1:8", 1408, 11712),
)

EXPECTED_FIXED_OPTIONS = tuple(f"[{tier}] {w}x{h} ({ratio})" for tier, ratio, w, h in EXPECTED_RESOLUTIONS)


def test_preset_table_and_options_match_gr02_and_gr03():
    assert len(EXPECTED_RESOLUTIONS) == 56
    assert len(GEMINI_RESOLUTIONS) == 56
    actual_rows = tuple((item.tier, item.ratio, item.width, item.height) for item in GEMINI_RESOLUTIONS)
    assert actual_rows == EXPECTED_RESOLUTIONS

    assert AUTO_PRESET_OPTIONS == EXPECTED_AUTO_OPTIONS
    assert DEFAULT_PRESET_SIZE == "auto (2k | 4k)"
    assert len(PRESET_OPTIONS) == 63
    assert len(set(PRESET_OPTIONS)) == 63
    assert PRESET_OPTIONS[:7] == EXPECTED_AUTO_OPTIONS
    assert PRESET_OPTIONS[7:] == EXPECTED_FIXED_OPTIONS


@pytest.mark.parametrize(("tier", "ratio", "width", "height"), EXPECTED_RESOLUTIONS)
def test_every_fixed_preset_hits_exact_dimensions(tier, ratio, width, height):
    label = f"[{tier}] {width}x{height} ({ratio})"
    assert resolve_target_size(label, 640, 480) == (width, height)
    assert resolve_target_size(label, 480, 640) == (width, height)


@pytest.mark.parametrize(("tier", "ratio", "width", "height"), EXPECTED_RESOLUTIONS)
def test_every_table_entry_matches_itself_in_auto_modes(tier, ratio, width, height):
    assert resolve_target_size("auto", width, height) == (width, height)
    assert resolve_target_size(f"auto ({tier})", width, height) == (width, height)
    if tier in ("1k", "2k"):
        assert resolve_target_size("auto (1k | 2k)", width, height) == (width, height)
    if tier in ("2k", "4k"):
        assert resolve_target_size("auto (2k | 4k)", width, height) == (width, height)


@pytest.mark.parametrize(
    "legacy_or_alias",
    [
        "[0.5k] 624x416 (3:2)",
        "[0.5k] 592x448 (4:3)",
        "[0.5k] 448x592 (3:4)",
        "[0.5k] 416x624 (2:3)",
        "[1k] 384x3072 (1:8)",
        "[2k] 1024x4096 (1:4)",
        "[2k] 768x6144 (1:8)",
        "",
        "auto (3k)",
        " [1k] 1024x1024 (1:1) ",
        None,
        123,
        ["auto"],
    ],
)
def test_superseded_512_presets_aliases_and_unknown_options_are_rejected(legacy_or_alias):
    assert legacy_or_alias not in PRESET_OPTIONS
    with pytest.raises(ValueError, match="preset_size"):
        resolve_target_size(legacy_or_alias, 1024, 1024)


@pytest.mark.parametrize(
    ("source_width", "source_height", "expected"),
    [
        (1, 1, (512, 512)),
        (512, 512, (512, 512)),
        (724, 724, (512, 512)),
        (1024, 512, (688, 384)),  # 512*1024 exact midpoint tie -> 0.5k
        (725, 725, (1024, 1024)),
        (1024, 1024, (1024, 1024)),
        (1448, 1448, (1024, 1024)),
        (2048, 1024, (1376, 768)),  # 1024*2048 exact midpoint tie -> 1k
        (1449, 1449, (2048, 2048)),
        (2048, 2048, (2048, 2048)),
        (2896, 2896, (2048, 2048)),
        (2897, 2897, (4096, 4096)),
        (4096, 4096, (4096, 4096)),
        (10000, 10000, (4096, 4096)),
    ],
)
def test_bare_auto_tier_selection_and_boundaries(source_width, source_height, expected):
    assert resolve_target_size("auto", source_width, source_height) == expected


def test_gr03_typical_landscape_and_portrait_scenarios():
    assert resolve_target_size("auto", 1920, 1080) == (1376, 768)
    assert resolve_target_size("auto (0.5k)", 1920, 1080) == (688, 384)
    assert resolve_target_size("auto (1k | 2k)", 1920, 1080) == (1376, 768)
    assert resolve_target_size("auto (2k | 4k)", 1920, 1080) == (2752, 1536)

    assert resolve_target_size("auto (2k | 4k)", 4032, 3024) == (4800, 3584)
    assert resolve_target_size("auto (1k | 2k)", 4032, 3024) == (2400, 1792)

    # 竖图镜像对称
    assert resolve_target_size("auto", 1080, 1920) == (768, 1376)
    assert resolve_target_size("auto (0.5k)", 1080, 1920) == (384, 688)
    assert resolve_target_size("auto (1k | 2k)", 1080, 1920) == (768, 1376)
    assert resolve_target_size("auto (2k | 4k)", 1080, 1920) == (1536, 2752)
    assert resolve_target_size("auto (2k | 4k)", 3024, 4032) == (3584, 4800)


@pytest.mark.parametrize(
    ("preset_size", "source_width", "source_height", "expected"),
    [
        # 规格与设计文档样例：2050x1000 容差内面积更近选 1584x672；2000x1000 超出容差选 1376x768
        ("auto (1k)", 2050, 1000, (1584, 672)),
        ("auto (1k)", 2000, 1000, (1376, 768)),
        # 紧邻 0.02 容差边界：gap(2035x1000)=0.019605 <= 0.02；gap(2034x1000)=0.020588 > 0.02
        ("auto (1k)", 2035, 1000, (1584, 672)),
        ("auto (1k)", 2034, 1000, (1376, 768)),
        # 竖向不含 9:21（非对称比例表），1000x2035 仍落入 9:16；9:16 与 2:3 间的 0.02 容差边界
        ("auto (1k)", 1000, 2035, (768, 1376)),
        ("auto (1k)", 1815, 3000, (768, 1376)),
        ("auto (1k)", 1818, 3000, (848, 1264)),
        ("auto (1k)", 618, 1000, (768, 1376)),
        ("auto (1k)", 619, 1000, (848, 1264)),
        # 0.5k 校准项（600x448 与 576x464）在 0.02 容差内由面积反超比例更近者
        ("auto (0.5k)", 258, 200, (576, 464)),
        ("auto (0.5k)", 1289, 1000, (600, 448)),
    ],
)
def test_aspect_ratio_tolerance_and_area_tie_break(preset_size, source_width, source_height, expected):
    assert resolve_target_size(preset_size, source_width, source_height) == expected


def test_candidate_scopes_order_and_dual_tier_area_ties():
    assert [(c.tier, c.ratio) for c in image_resize._auto_candidates("auto", 1920 * 1080)] == [
        (t, r) for t, r, _, _ in EXPECTED_RESOLUTIONS if t == "1k"
    ]
    for tier in ("0.5k", "1k", "2k", "4k"):
        assert [(c.tier, c.ratio) for c in image_resize._auto_candidates(f"auto ({tier})", 100 * 100)] == [
            (t, r) for t, r, _, _ in EXPECTED_RESOLUTIONS if t == tier
        ]

    candidates_1k_2k = image_resize._auto_candidates("auto (1k | 2k)", 100 * 100)
    assert [(c.tier, c.ratio) for c in candidates_1k_2k] == [
        (t, r) for t, r, _, _ in EXPECTED_RESOLUTIONS if t in ("1k", "2k")
    ]

    candidates_2k_4k = image_resize._auto_candidates("auto (2k | 4k)", 100 * 100)
    assert [(c.tier, c.ratio) for c in candidates_2k_4k] == [
        (t, r) for t, r, _, _ in EXPECTED_RESOLUTIONS if t in ("2k", "4k")
    ]

    # 双档范围约束：超出本范围的面积仅落入各自两档内最近一档
    assert resolve_target_size("auto (1k | 2k)", 512, 512) == (1024, 1024)
    assert resolve_target_size("auto (1k | 2k)", 4096, 4096) == (2048, 2048)
    assert resolve_target_size("auto (2k | 4k)", 512, 512) == (2048, 2048)
    assert resolve_target_size("auto (2k | 4k)", 4096, 4096) == (4096, 4096)

    # 双档面积跨度：1k|2k 在 2752x768 处与 2064x512、4128x1024 面积倍数相同，取先出现的 1k
    assert resolve_target_size("auto (1k | 2k)", 2000, 1125) == (2752, 1536)
    assert resolve_target_size("auto (1k | 2k)", 2752, 768) == (2064, 512)
    assert resolve_target_size("auto (1k | 2k)", 2753, 768) == (4128, 1024)

    # 2k|4k 在 5504x1536 处与 4128x1024、8256x2048 面积倍数相同，取先出现的 2k
    assert resolve_target_size("auto (2k | 4k)", 5504, 1536) == (4128, 1024)
    assert resolve_target_size("auto (2k | 4k)", 5505, 1536) == (8256, 2048)

    # 自定义候选验证面积并列时按候选顺序取先出现者
    first = GeminiResolution("1k", "custom_a", 100, 200)
    second = GeminiResolution("1k", "custom_b", 200, 100)
    assert image_resize._match_resolution(200, 200, (first, second)) == (100, 200)
    assert image_resize._match_resolution(200, 200, (second, first)) == (200, 100)


@pytest.mark.parametrize(
    ("preset_size", "source_width", "source_height", "expected"),
    [
        # 案例 1：auto 2k/4k 面积几何中点 4096x2048（与 2048²、4096² 距离同为 2 倍）
        ("auto", 4095, 2048, (2752, 1536)),
        ("auto", 4096, 2048, (2752, 1536)),
        ("auto", 4097, 2048, (5504, 3072)),
        # 案例 2：auto (1k | 2k) 4:3 面积几何中点 1680x1280（1200*896 与 2400*1792 同为 2 倍）
        ("auto (1k | 2k)", 1679, 1280, (1200, 896)),
        ("auto (1k | 2k)", 1680, 1280, (1200, 896)),
        ("auto (1k | 2k)", 1681, 1280, (2400, 1792)),
        # 案例 3：auto (1k | 2k) 3:4 面积几何中点 1280x1680（896*1200 与 1792*2400 同为 2 倍）
        ("auto (1k | 2k)", 1279, 1680, (896, 1200)),
        ("auto (1k | 2k)", 1280, 1680, (896, 1200)),
        ("auto (1k | 2k)", 1281, 1680, (1792, 2400)),
    ],
)
def test_exact_area_midpoint_ties_and_neighbors(preset_size, source_width, source_height, expected):
    assert resolve_target_size(preset_size, source_width, source_height) == expected


@pytest.mark.parametrize(
    ("preset_size", "source_width", "source_height", "expected"),
    [
        ("auto", 10000, 10, (1456, 176)),
        ("auto", 10, 10000, (176, 1456)),
        ("auto (4k)", 10000, 10, (11712, 1408)),
        ("auto (4k)", 10, 10000, (1408, 11712)),
        ("auto (1k)", 100, 1, (2928, 352)),
        ("auto (1k)", 1, 100, (352, 2928)),
        ("auto (1k | 2k)", 20000, 100, (2928, 352)),
        ("auto (1k | 2k)", 30000, 100, (5856, 704)),
    ],
)
def test_extreme_aspect_ratios(preset_size, source_width, source_height, expected):
    assert resolve_target_size(preset_size, source_width, source_height) == expected


@pytest.mark.parametrize("bad_value", [0, -1, True, False, 1.5, "100"])
def test_invalid_dimensions_raise_value_error(bad_value):
    with pytest.raises(ValueError):
        resolve_target_size("auto", bad_value, 100)
    with pytest.raises(ValueError):
        resolve_target_size("auto", 100, bad_value)
    with pytest.raises(ValueError):
        resolve_target_size("[0.5k] 784x336 (21:9)", bad_value, 100)


def test_entry_validation_runs_once_per_dimension(monkeypatch):
    calls = []
    original = image_resize._require_positive_int

    def tracked(value, label):
        calls.append(label)
        return original(value, label)

    monkeypatch.setattr(image_resize, "_require_positive_int", tracked)
    assert resolve_target_size("auto", 1920, 1080) == (1376, 768)
    assert calls == ["source_width", "source_height"]

    calls.clear()
    assert resolve_target_size("[0.5k] 784x336 (21:9)", 640, 480) == (784, 336)
    assert calls == ["source_width", "source_height"]


def test_core_image_resize_runs_without_comfy_host():
    script = """
import sys
import torch

for blocked in ("comfy", "comfy_api", "folder_paths", "comfy_execution"):
    assert blocked not in sys.modules
from core import image_resize
for blocked in ("comfy", "comfy_api", "folder_paths", "comfy_execution"):
    assert blocked not in sys.modules
assert len(image_resize.PRESET_OPTIONS) == 63
assert image_resize.resolve_target_size("auto (2k | 4k)", 1920, 1080) == (2752, 1536)
assert image_resize.resolve_target_size("[0.5k] 784x336 (21:9)", 100, 100) == (784, 336)
out_img, out_msk, nat_img, nat_msk = image_resize.resize_image_for_gemini(
    "[0.5k] 512x512 (1:1)",
    "crop",
    image=torch.zeros((1, 4, 6, 3), dtype=torch.float32),
)
assert out_img.shape == (1, 512, 512, 3)
assert out_msk.shape == (1, 512, 512)
assert nat_img.shape == (1, 4, 4, 3)
assert nat_msk.shape == (1, 4, 4)
assert "PIL" not in sys.modules
pad_img, pad_msk, pad_nat_img, pad_nat_msk = image_resize.resize_image_for_gemini(
    "[0.5k] 512x512 (1:1)",
    "pad",
    pad_color="1.0",
    image=torch.zeros((1, 4, 6, 3), dtype=torch.float32),
)
assert pad_img.shape == (1, 512, 512, 3) and pad_nat_img.shape == (1, 6, 6, 3)
assert "PIL" not in sys.modules
named_img, _, _, _ = image_resize.resize_image_for_gemini(
    "[0.5k] 512x512 (1:1)",
    "pad",
    pad_color="red",
    image=torch.zeros((1, 4, 6, 3), dtype=torch.float32),
)
assert named_img[0, 0, 0].tolist() == [1.0, 0.0, 0.0]
for blocked in ("comfy", "comfy_api", "folder_paths", "comfy_execution"):
    assert blocked not in sys.modules
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


# ---------------------------------------------------------------------------
# 阶段 02：主画布变换与图像/掩码配对（GR-01、GR-04）
# ---------------------------------------------------------------------------

FIXED_512 = "[0.5k] 512x512 (1:1)"


def _ref_bicubic(image: torch.Tensor, target_height: int, target_width: int) -> torch.Tensor:
    nchw = image.to(dtype=torch.float32).permute(0, 3, 1, 2)
    resized = F.interpolate(nchw, size=(target_height, target_width), mode="bicubic", align_corners=False)
    return torch.clamp(resized.permute(0, 2, 3, 1), 0.0, 1.0)


def _ref_nearest(mask: torch.Tensor, target_height: int, target_width: int) -> torch.Tensor:
    # 独立映射目标像素中心，在源图的半开像素区间内取样。
    def indices(source, target):
        centers = torch.arange(target, dtype=torch.float64, device=mask.device) + 0.5
        return (centers * source / target).floor().long()

    rows = indices(mask.shape[1], target_height)
    cols = indices(mask.shape[2], target_width)
    return mask.float().index_select(1, rows).index_select(2, cols)


def _gradient_640x480() -> torch.Tensor:
    y = torch.linspace(0.1, 0.7, 480, dtype=torch.float32).view(1, 480, 1, 1)
    x = torch.linspace(0.15, 0.85, 640, dtype=torch.float32).view(1, 1, 640, 1)
    img = torch.empty((1, 480, 640, 3), dtype=torch.float32)
    img[..., 0:1] = x * 0.6 + 0.1
    img[..., 1:2] = y
    img[..., 2:3] = 0.2 + 0.3 * (1.0 - x)
    # 左右将被裁掉的各 80 列写入高对比标记，便于核对裁剪区间 [80, 560)
    img[:, :, :80, :] = torch.tensor([0.95, 0.05, 0.05], dtype=torch.float32)
    img[:, :, 560:, :] = torch.tensor([0.05, 0.05, 0.95], dtype=torch.float32)
    return img


def test_fit_constants_and_defaults():
    assert FIT_OPTIONS == ("crop", "pad", "stretch")
    assert DEFAULT_FIT == "crop"


def test_defect_a_image_only_crop_mask_covers_output_canvas_and_matches_explicit_mask():
    """缺陷 A 回归：仅输入 640x480 RGB 执行 crop -> 512x512 时，主掩码与源尺度掩码须全 1 且四输出与显式全 1 掩码一致。"""
    image = _gradient_640x480()
    out_image, out_mask, native_image, native_mask = resize_image_for_gemini(FIXED_512, "crop", image=image)

    assert out_image.shape == (1, 512, 512, 3)
    assert out_mask.shape == (1, 512, 512)
    assert native_image.shape == (1, 480, 480, 3)
    assert native_mask.shape == (1, 480, 480)
    assert out_image.dtype == torch.float32
    assert out_mask.dtype == torch.float32
    assert native_image.dtype == torch.float32
    assert native_mask.dtype == torch.float32
    assert torch.equal(out_mask, torch.ones((1, 512, 512), dtype=torch.float32))
    assert torch.equal(native_mask, torch.ones((1, 480, 480), dtype=torch.float32))

    # 精确核对裁剪区间 [80, 560) 及由主图缩放的源尺度图
    expected_image = _ref_bicubic(image[:, :, 80:560, :], 512, 512)
    torch.testing.assert_close(out_image, expected_image, atol=1e-6, rtol=0)
    torch.testing.assert_close(native_image, _ref_bicubic(out_image, 480, 480), atol=1e-6, rtol=0)

    # 丢弃区 [0, 80) 与 [560, 640) 的像素改变不影响任何输出
    alt_image = image.clone()
    alt_image[:, :, :80, :] = 0.0
    alt_image[:, :, 560:, :] = 1.0
    alt_out_image, alt_out_mask, alt_nat_image, alt_nat_mask = resize_image_for_gemini(
        FIXED_512, "crop", image=alt_image
    )
    torch.testing.assert_close(out_image, alt_out_image, atol=0, rtol=0)
    assert torch.equal(out_mask, alt_out_mask)
    torch.testing.assert_close(native_image, alt_nat_image, atol=0, rtol=0)
    assert torch.equal(native_mask, alt_nat_mask)

    # 与显式传入同尺寸全 1 MASK 时四项输出完全一致
    explicit_mask = torch.ones((1, 480, 640), dtype=torch.float32)
    explicit_image, explicit_out_mask, explicit_nat_image, explicit_nat_mask = resize_image_for_gemini(
        FIXED_512, "crop", image=image, mask=explicit_mask
    )
    assert torch.equal(out_image, explicit_image)
    assert torch.equal(out_mask, explicit_out_mask)
    assert torch.equal(native_image, explicit_nat_image)
    assert torch.equal(native_mask, explicit_nat_mask)


@pytest.mark.parametrize(
    ("fit", "expected_native"),
    [("crop", 480), ("pad", 640), ("stretch", 554)],
)
def test_defect_b_mask_only_preserves_batch_size_with_white_rgb(fit, expected_native):
    """缺陷 B 回归：仅输入 [2,480,640] 全1/全0 掩码时，四项输出批量均为 2 且中心值依次为 1、0。"""
    mask = torch.zeros((2, 480, 640), dtype=torch.float32)
    mask[0] = 1.0
    mask[1] = 0.0

    out_image, out_mask, native_image, native_mask = resize_image_for_gemini(FIXED_512, fit, mask=mask)

    assert out_image.shape == (2, 512, 512, 3)
    assert out_mask.shape == (2, 512, 512)
    assert native_image.shape == (2, expected_native, expected_native, 3)
    assert native_mask.shape == (2, expected_native, expected_native)
    assert out_image.dtype == torch.float32
    assert out_mask.dtype == torch.float32
    assert native_image.dtype == torch.float32
    assert native_mask.dtype == torch.float32
    assert torch.equal(out_image, torch.ones((2, 512, 512, 3), dtype=torch.float32))
    torch.testing.assert_close(
        native_image,
        torch.ones((2, expected_native, expected_native, 3), dtype=torch.float32),
        atol=1e-6,
        rtol=0,
    )
    assert out_mask[0, 256, 256].item() == 1.0
    assert out_mask[1, 256, 256].item() == 0.0
    assert native_mask[0, expected_native // 2, expected_native // 2].item() == 1.0
    assert native_mask[1, expected_native // 2, expected_native // 2].item() == 0.0
    assert torch.equal(native_mask, _ref_nearest(out_mask, expected_native, expected_native))

    if fit in ("crop", "stretch"):
        assert torch.equal(out_mask[0], torch.ones((512, 512), dtype=torch.float32))
        assert torch.equal(out_mask[1], torch.zeros((512, 512), dtype=torch.float32))
        assert torch.equal(native_mask[0], torch.ones((expected_native, expected_native), dtype=torch.float32))
        assert torch.equal(native_mask[1], torch.zeros((expected_native, expected_native), dtype=torch.float32))
    else:
        assert torch.equal(out_mask[0, :64, :], torch.zeros((64, 512), dtype=torch.float32))
        assert torch.equal(out_mask[0, 64:448, :], torch.ones((384, 512), dtype=torch.float32))
        assert torch.equal(out_mask[0, 448:, :], torch.zeros((64, 512), dtype=torch.float32))
        assert torch.equal(out_mask[1], torch.zeros((512, 512), dtype=torch.float32))
        assert torch.equal(native_mask[0, :80, :], torch.zeros((80, 640), dtype=torch.float32))
        assert torch.equal(native_mask[0, 80:560, :], torch.ones((480, 640), dtype=torch.float32))
        assert torch.equal(native_mask[0, 560:, :], torch.zeros((80, 640), dtype=torch.float32))
        assert torch.equal(native_mask[1], torch.zeros((640, 640), dtype=torch.float32))


def test_pad_640x480_to_512x512_exact_content_box_and_mask():
    image = _gradient_640x480()
    # 仅图像 pad：内容区 512x384 位于 [64, 448)，上下各 64 行图像为白色、掩码为 0
    out_image, out_mask, _, _ = resize_image_for_gemini(FIXED_512, "pad", image=image)
    expected_content = _ref_bicubic(image, 384, 512)

    assert out_image.shape == (1, 512, 512, 3)
    assert out_mask.shape == (1, 512, 512)
    assert torch.equal(out_image[:, :64, :, :], torch.ones((1, 64, 512, 3), dtype=torch.float32))
    assert torch.equal(out_image[:, 448:, :, :], torch.ones((1, 64, 512, 3), dtype=torch.float32))
    torch.testing.assert_close(out_image[:, 64:448, :, :], expected_content, atol=1e-6, rtol=0)

    assert torch.equal(out_mask[:, :64, :], torch.zeros((1, 64, 512), dtype=torch.float32))
    assert torch.equal(out_mask[:, 64:448, :], torch.ones((1, 384, 512), dtype=torch.float32))
    assert torch.equal(out_mask[:, 448:, :], torch.zeros((1, 64, 512), dtype=torch.float32))

    # 带显式软掩码 pad：内容区保留最近邻缩放值，新增边缘仍严格为 0
    mask = torch.full((1, 480, 640), 0.4, dtype=torch.float32)
    mask[:, :240, :320] = 0.9
    paired_image, paired_mask, _, _ = resize_image_for_gemini(FIXED_512, "pad", image=image, mask=mask)
    assert torch.equal(paired_image, out_image)
    assert torch.equal(paired_mask[:, :64, :], torch.zeros((1, 64, 512), dtype=torch.float32))
    assert torch.equal(paired_mask[:, 448:, :], torch.zeros((1, 64, 512), dtype=torch.float32))
    torch.testing.assert_close(paired_mask[:, 64:448, :], _ref_nearest(mask, 384, 512), atol=0, rtol=0)


def test_stretch_maps_full_source_rectangle_without_crop_or_pad():
    image = torch.zeros((1, 8, 12, 3), dtype=torch.float32)
    image[:, :4, :6, :] = torch.tensor([0.8, 0.2, 0.1], dtype=torch.float32)  # 左上
    image[:, :4, 6:, :] = torch.tensor([0.1, 0.8, 0.2], dtype=torch.float32)  # 右上
    image[:, 4:, :6, :] = torch.tensor([0.2, 0.1, 0.8], dtype=torch.float32)  # 左下
    image[:, 4:, 6:, :] = torch.tensor([0.7, 0.7, 0.1], dtype=torch.float32)  # 右下

    mask = torch.zeros((1, 8, 12), dtype=torch.float32)
    mask[:, :4, :6] = 0.2
    mask[:, :4, 6:] = 0.4
    mask[:, 4:, :6] = 0.6
    mask[:, 4:, 6:] = 0.8

    out_image, out_mask, _, _ = resize_image_for_gemini(FIXED_512, "stretch", image=image, mask=mask)
    torch.testing.assert_close(out_image, _ref_bicubic(image, 512, 512), atol=1e-6, rtol=0)
    assert torch.equal(out_mask, _ref_nearest(mask, 512, 512))
    # 四角均保留在对应象限，无裁剪或白边
    assert out_image[0, 64, 64, 0] > 0.7
    assert out_image[0, 64, 448, 1] > 0.7
    assert out_image[0, 448, 64, 2] > 0.7
    assert out_mask[0, 64, 64].item() == pytest.approx(0.2)
    assert out_mask[0, 64, 448].item() == pytest.approx(0.4)
    assert out_mask[0, 448, 64].item() == pytest.approx(0.6)
    assert out_mask[0, 448, 448].item() == pytest.approx(0.8)

    # 仅图像 stretch 时主掩码全 1
    _, img_only_mask, _, _ = resize_image_for_gemini(FIXED_512, "stretch", image=image)
    assert torch.equal(img_only_mask, torch.ones((1, 512, 512), dtype=torch.float32))


def test_landscape_and_portrait_orientations():
    # 横图 24x12 与竖图 12x24 适配到 512x512
    land_img = torch.zeros((1, 12, 24, 3), dtype=torch.float32)
    land_img[:, :, 6:18, :] = 0.35
    land_msk = torch.zeros((1, 12, 24), dtype=torch.float32)
    land_msk[:, :, 6:18] = 0.65

    c_img, c_msk, _, _ = resize_image_for_gemini(FIXED_512, "crop", image=land_img, mask=land_msk)
    torch.testing.assert_close(c_img, _ref_bicubic(land_img[:, :, 6:18, :], 512, 512), atol=1e-6, rtol=0)
    assert torch.equal(c_msk, torch.full((1, 512, 512), 0.65, dtype=torch.float32))

    p_img, p_msk, _, _ = resize_image_for_gemini(FIXED_512, "pad", image=land_img, mask=land_msk)
    assert torch.equal(p_img[:, :128, :, :], torch.ones((1, 128, 512, 3), dtype=torch.float32))
    assert torch.equal(p_img[:, 384:, :, :], torch.ones((1, 128, 512, 3), dtype=torch.float32))
    torch.testing.assert_close(p_img[:, 128:384, :, :], _ref_bicubic(land_img, 256, 512), atol=1e-6, rtol=0)
    assert torch.equal(p_msk[:, :128, :], torch.zeros((1, 128, 512), dtype=torch.float32))
    assert torch.equal(p_msk[:, 384:, :], torch.zeros((1, 128, 512), dtype=torch.float32))
    assert torch.equal(p_msk[:, 128:384, :128], torch.zeros((1, 256, 128), dtype=torch.float32))
    assert torch.equal(p_msk[:, 128:384, 128:384], torch.full((1, 256, 256), 0.65, dtype=torch.float32))
    assert torch.equal(p_msk[:, 128:384, 384:], torch.zeros((1, 256, 128), dtype=torch.float32))

    # 竖图 12x24 -> 512x512：crop 取中间 [6, 18) 行；pad 左右各补 128 列
    port_img = torch.zeros((1, 24, 12, 3), dtype=torch.float32)
    port_img[:, 6:18, :, :] = 0.45
    port_msk = torch.zeros((1, 24, 12), dtype=torch.float32)
    port_msk[:, 6:18, :] = 0.55

    pc_img, pc_msk, _, _ = resize_image_for_gemini(FIXED_512, "crop", image=port_img, mask=port_msk)
    torch.testing.assert_close(pc_img, _ref_bicubic(port_img[:, 6:18, :, :], 512, 512), atol=1e-6, rtol=0)
    assert torch.equal(pc_msk, torch.full((1, 512, 512), 0.55, dtype=torch.float32))

    pp_img, pp_msk, _, _ = resize_image_for_gemini(FIXED_512, "pad", image=port_img, mask=port_msk)
    assert torch.equal(pp_img[:, :, :128, :], torch.ones((1, 512, 128, 3), dtype=torch.float32))
    assert torch.equal(pp_img[:, :, 384:, :], torch.ones((1, 512, 128, 3), dtype=torch.float32))
    torch.testing.assert_close(pp_img[:, :, 128:384, :], _ref_bicubic(port_img, 512, 256), atol=1e-6, rtol=0)
    assert torch.equal(pp_msk[:, :, :128], torch.zeros((1, 512, 128), dtype=torch.float32))
    assert torch.equal(pp_msk[:, :, 384:], torch.zeros((1, 512, 128), dtype=torch.float32))
    assert torch.equal(pp_msk[:, 128:384, 128:384], torch.full((1, 256, 256), 0.55, dtype=torch.float32))

    # 结合 auto (0.5k) 验证横竖预设尺寸端到端协同
    auto_land_img, _, _, _ = resize_image_for_gemini("auto (0.5k)", "crop", image=torch.zeros((1, 12, 16, 3)))
    auto_port_img, _, _, _ = resize_image_for_gemini("auto (0.5k)", "crop", image=torch.zeros((1, 16, 12, 3)))
    assert auto_land_img.shape == (1, 448, 600, 3)
    assert auto_port_img.shape == (1, 600, 448, 3)


def test_geometry_odd_remainders_rounding_and_min_side_one():
    # 横向奇数裁切余量：10 - 5 = 5 -> left=2，右侧丢弃 3
    assert compute_resize_geometry(10, 5, 5, 5, "crop") == ResizeGeometry(
        fit="crop",
        target_width=5,
        target_height=5,
        crop_left=2,
        crop_top=0,
        crop_width=5,
        crop_height=5,
        content_width=5,
        content_height=5,
        pad_left=0,
        pad_top=0,
    )
    # 纵向奇数裁切余量：10 - 5 = 5 -> top=2，下侧丢弃 3
    assert compute_resize_geometry(5, 10, 5, 5, "crop") == ResizeGeometry(
        fit="crop",
        target_width=5,
        target_height=5,
        crop_left=0,
        crop_top=2,
        crop_width=5,
        crop_height=5,
        content_width=5,
        content_height=5,
        pad_left=0,
        pad_top=0,
    )
    # 横向奇数补边余量：9 - 6 = 3 -> pad_left=1，右侧补 2
    assert compute_resize_geometry(8, 12, 9, 9, "pad") == ResizeGeometry(
        fit="pad",
        target_width=9,
        target_height=9,
        crop_left=0,
        crop_top=0,
        crop_width=8,
        crop_height=12,
        content_width=6,
        content_height=9,
        pad_left=1,
        pad_top=0,
    )
    # 纵向奇数补边余量：9 - 6 = 3 -> pad_top=1，下侧补 2
    assert compute_resize_geometry(12, 8, 9, 9, "pad") == ResizeGeometry(
        fit="pad",
        target_width=9,
        target_height=9,
        crop_left=0,
        crop_top=0,
        crop_width=12,
        crop_height=8,
        content_width=9,
        content_height=6,
        pad_left=0,
        pad_top=1,
    )
    # Python round（round half to even）：crop round(3 * 0.5) == 2；pad round(3 * 0.5) == 2
    assert compute_resize_geometry(5, 3, 1, 2, "crop").crop_width == 2
    assert compute_resize_geometry(6, 3, 3, 3, "pad").content_height == 2
    # 最短边至少为 1
    assert compute_resize_geometry(100, 2, 1, 100, "crop").crop_width == 1
    assert compute_resize_geometry(2, 100, 100, 1, "crop").crop_height == 1
    assert compute_resize_geometry(1000, 2, 100, 100, "pad").content_height == 1
    assert compute_resize_geometry(1000, 2, 100, 100, "pad").pad_top == 49
    assert compute_resize_geometry(2, 1000, 100, 100, "pad").content_width == 1
    assert compute_resize_geometry(2, 1000, 100, 100, "pad").pad_left == 49


def test_half_pixel_crop_rounds_to_even_in_both_orientations():
    landscape = compute_resize_geometry(1920, 1372, 600, 448, "crop")
    portrait = compute_resize_geometry(1372, 1920, 448, 600, "crop")
    # 1372 × 600 / 448 = 1837.5
    assert landscape.crop_width == portrait.crop_height == 1838
    assert landscape.crop_left == portrait.crop_top == 41


def test_half_pixel_pad_rounds_up_to_even():
    # 967.5 向上取偶数。默认选档得到 4128×1024。
    geometry = compute_resize_geometry(3584, 840, 4128, 1024, "pad")
    assert (geometry.content_height, geometry.pad_top) == (968, 28)


def test_half_pixel_pad_rounds_down_on_output_canvas():
    # 238.5 向下取偶数，内容占 [197, 435)。
    image = torch.ones(1, 432, 768, 3)
    output, mask, _, _ = resize_image_for_gemini("[0.5k] 424x632 (2:3)", "pad", "0", image=image)
    expected = torch.zeros(1, 632, 424)
    expected[:, 197:435] = 1
    assert torch.equal(mask, expected)
    torch.testing.assert_close(output[..., 0], expected, atol=1e-6, rtol=0)


def test_odd_crop_and_pad_remainders_on_tensors():
    # 横向奇数裁切余量 3：1459x176 -> [0.5k] 1456x176 (8:1)，crop_left = 1，左侧丢 1 列、右侧丢 2 列
    img_h = torch.full((1, 176, 1459, 3), 0.5, dtype=torch.float32)
    img_h[:, :, 0, :] = torch.tensor([1.0, 0.0, 0.0])  # 左侧丢弃
    img_h[:, :, 1, :] = torch.tensor([0.0, 1.0, 0.0])  # 保留最左列
    img_h[:, :, 1456, :] = torch.tensor([0.0, 0.0, 1.0])  # 保留最右列
    img_h[:, :, 1457:, :] = torch.tensor([1.0, 1.0, 0.0])  # 右侧丢弃两列

    msk_h = torch.full((1, 176, 1459), 0.5, dtype=torch.float32)
    msk_h[:, :, 0] = 0.1
    msk_h[:, :, 1] = 0.2
    msk_h[:, :, 1456] = 0.8
    msk_h[:, :, 1457:] = 0.9

    out_img_h, out_msk_h, _, _ = resize_image_for_gemini("[0.5k] 1456x176 (8:1)", "crop", image=img_h, mask=msk_h)
    torch.testing.assert_close(out_img_h, _ref_bicubic(img_h[:, :, 1:1457, :], 176, 1456), atol=1e-6, rtol=0)
    assert out_msk_h[0, 0, 0].item() == pytest.approx(0.2)
    assert out_msk_h[0, 0, 1455].item() == pytest.approx(0.8)

    # 纵向奇数裁切余量 3：512x515 -> [0.5k] 512x512 (1:1)，crop_top = 1，上侧丢 1 行、下侧丢 2 行
    msk_v = torch.full((1, 515, 512), 0.5, dtype=torch.float32)
    msk_v[:, 0, :] = 0.1
    msk_v[:, 1, :] = 0.3
    msk_v[:, 512, :] = 0.7
    msk_v[:, 513:, :] = 0.9
    _, out_msk_v, _, _ = resize_image_for_gemini(FIXED_512, "crop", mask=msk_v)
    assert out_msk_v[0, 0, 0].item() == pytest.approx(0.3)
    assert out_msk_v[0, 511, 0].item() == pytest.approx(0.7)

    # 横向奇数补边余量 3：509x512 -> 512x512，pad_left = 1，左侧 1 列补白、右侧 2 列补白
    pad_img_h = torch.zeros((1, 512, 509, 3), dtype=torch.float32)
    pad_msk_h = torch.full((1, 512, 509), 0.6, dtype=torch.float32)
    out_pi_h, out_pm_h, _, _ = resize_image_for_gemini(FIXED_512, "pad", image=pad_img_h, mask=pad_msk_h)
    assert torch.equal(out_pi_h[:, :, :1, :], torch.ones((1, 512, 1, 3), dtype=torch.float32))
    assert torch.equal(out_pi_h[:, :, 1:510, :], torch.zeros((1, 512, 509, 3), dtype=torch.float32))
    assert torch.equal(out_pi_h[:, :, 510:, :], torch.ones((1, 512, 2, 3), dtype=torch.float32))
    assert torch.equal(out_pm_h[:, :, :1], torch.zeros((1, 512, 1), dtype=torch.float32))
    assert torch.equal(out_pm_h[:, :, 1:510], torch.full((1, 512, 509), 0.6, dtype=torch.float32))
    assert torch.equal(out_pm_h[:, :, 510:], torch.zeros((1, 512, 2), dtype=torch.float32))

    # 纵向奇数补边余量 3：512x509 -> 512x512，pad_top = 1，上侧 1 行补白、下侧 2 行补白
    pad_img_v = torch.zeros((1, 509, 512, 3), dtype=torch.float32)
    pad_msk_v = torch.full((1, 509, 512), 0.6, dtype=torch.float32)
    out_pi_v, out_pm_v, _, _ = resize_image_for_gemini(FIXED_512, "pad", image=pad_img_v, mask=pad_msk_v)
    assert torch.equal(out_pi_v[:, :1, :, :], torch.ones((1, 1, 512, 3), dtype=torch.float32))
    assert torch.equal(out_pi_v[:, 1:510, :, :], torch.zeros((1, 509, 512, 3), dtype=torch.float32))
    assert torch.equal(out_pi_v[:, 510:, :, :], torch.ones((1, 2, 512, 3), dtype=torch.float32))
    assert torch.equal(out_pm_v[:, :1, :], torch.zeros((1, 1, 512), dtype=torch.float32))
    assert torch.equal(out_pm_v[:, 1:510, :], torch.full((1, 509, 512), 0.6, dtype=torch.float32))
    assert torch.equal(out_pm_v[:, 510:, :], torch.zeros((1, 2, 512), dtype=torch.float32))


@pytest.mark.parametrize("fit", ["crop", "pad", "stretch"])
def test_black_white_two_frame_soft_mask_pairing(fit):
    """对照用例：黑白两帧配 0.75、0.25 软掩码，逐帧保留图像颜色与软掩码数值。"""
    image = torch.zeros((2, 48, 64, 3), dtype=torch.float32)
    image[1] = 1.0
    mask = torch.empty((2, 48, 64), dtype=torch.float32)
    mask[0] = 0.75
    mask[1] = 0.25

    out_image, out_mask, nat_image, nat_mask = resize_image_for_gemini(FIXED_512, fit, image=image, mask=mask)

    assert out_image.shape == (2, 512, 512, 3)
    assert out_mask.shape == (2, 512, 512)
    assert out_image[0, 256, 256].tolist() == [0.0, 0.0, 0.0]
    assert out_image[1, 256, 256].tolist() == [1.0, 1.0, 1.0]
    assert out_mask[0, 256, 256].item() == pytest.approx(0.75)
    assert out_mask[1, 256, 256].item() == pytest.approx(0.25)

    nat_side = {"crop": 48, "pad": 64, "stretch": 55}[fit]
    assert nat_image.shape == (2, nat_side, nat_side, 3)
    assert nat_mask.shape == (2, nat_side, nat_side)
    assert nat_image[0, nat_side // 2, nat_side // 2, 0].item() == pytest.approx(0.0, abs=1e-6)
    assert nat_image[1, nat_side // 2, nat_side // 2, 0].item() == pytest.approx(1.0, abs=1e-6)
    assert nat_mask[0, nat_side // 2, nat_side // 2].item() == pytest.approx(0.75)
    assert nat_mask[1, nat_side // 2, nat_side // 2].item() == pytest.approx(0.25)

    if fit == "pad":
        assert torch.equal(out_image[:, :64, :, :], torch.ones((2, 64, 512, 3), dtype=torch.float32))
        assert torch.equal(out_image[:, 448:, :, :], torch.ones((2, 64, 512, 3), dtype=torch.float32))
        assert torch.equal(out_mask[:, :64, :], torch.zeros((2, 64, 512), dtype=torch.float32))
        assert torch.equal(out_mask[:, 448:, :], torch.zeros((2, 64, 512), dtype=torch.float32))
        assert torch.equal(nat_mask[:, :8, :], torch.zeros((2, 8, 64), dtype=torch.float32))
        assert torch.equal(nat_mask[:, 56:, :], torch.zeros((2, 8, 64), dtype=torch.float32))


@pytest.mark.parametrize("fit", FIT_OPTIONS)
def test_pixel_center_downsampling_keeps_single_column_and_soft_value(fit):
    image = torch.zeros(1, 1536, 1536, 3)
    image[:, :, 301] = 1
    mask = image[..., 0] * 0.75
    output, out_mask, _, _ = resize_image_for_gemini(FIXED_512, fit, image=image, mask=mask)

    expected = torch.zeros(1, 512, 512)
    expected[:, :, 100] = 1
    assert torch.equal(output[..., 0], expected)
    assert torch.equal(out_mask, expected * 0.75)


def test_mask_center_on_pixel_boundary_selects_right_neighbor():
    # (26 + 0.5) × 480 / 424 = 30，浮点缩放因子可能把采样点推回第 29 列。
    mask = torch.zeros(1, 720, 480)
    mask[:, :, 30] = 1
    _, out_mask, _, _ = resize_image_for_gemini("[0.5k] 424x632 (2:3)", "stretch", mask=mask)
    expected = torch.zeros(1, 632, 424)
    expected[:, :, 26] = 1
    assert torch.equal(out_mask, expected)


def test_asymmetric_markers_and_soft_mask_spatial_alignment():
    """用非对称、非居中标记同时验证图像与掩码空间定位一致性。"""
    # 源图 80x40（宽大于高），适配到 512x512：
    # - crop：取中间 40x40 区域 col [20, 60) 放大到 512x512
    # - pad：整图缩放到 512x256，居中于行 [128, 384)
    # - stretch：整图直接缩放到 512x512
    image = torch.full((1, 40, 80, 3), 0.1, dtype=torch.float32)
    mask = torch.full((1, 40, 80), 0.1, dtype=torch.float32)

    # 标记 A：位于被裁掉的左侧区域 col [4, 16)，row [4, 16)
    image[:, 4:16, 4:16, :] = torch.tensor([0.9, 0.1, 0.1], dtype=torch.float32)
    mask[:, 4:16, 4:16] = 0.9

    # 标记 B：位于裁切窗左上象限内非居中位置 row [4, 16), col [24, 36) -> 裁切后相对 [4..16, 4..16) -> 目标约 [51..205, 51..205)
    image[:, 4:16, 24:36, :] = torch.tensor([0.1, 0.9, 0.1], dtype=torch.float32)
    mask[:, 4:16, 24:36] = 0.35

    # 标记 C：位于裁切窗右下象限非居中位置 row [28, 36), col [48, 56) -> 裁切后相对 [28..36, 28..36) -> 目标约 [358..461, 358..461)
    image[:, 28:36, 48:56, :] = torch.tensor([0.1, 0.2, 0.95], dtype=torch.float32)
    mask[:, 28:36, 48:56] = 0.85

    crop_img, crop_msk, _, _ = resize_image_for_gemini(FIXED_512, "crop", image=image, mask=mask)
    torch.testing.assert_close(crop_img, _ref_bicubic(image[:, :, 20:60, :], 512, 512), atol=1e-6, rtol=0)
    assert torch.equal(crop_msk, _ref_nearest(mask[:, :, 20:60], 512, 512))
    # 标记 A 不在裁切结果中；标记 B 在左上象限 (128, 128)，标记 C 在右下象限 (410, 410)
    assert crop_img[0, 128, 128, 1] > 0.85 and crop_msk[0, 128, 128].item() == pytest.approx(0.35)
    assert crop_img[0, 410, 410, 2] > 0.90 and crop_msk[0, 410, 410].item() == pytest.approx(0.85)
    assert crop_msk[0, 128, 410].item() == pytest.approx(0.1)

    pad_img, pad_msk, _, _ = resize_image_for_gemini(FIXED_512, "pad", image=image, mask=mask)
    torch.testing.assert_close(pad_img[:, 128:384, :, :], _ref_bicubic(image, 256, 512), atol=1e-6, rtol=0)
    assert torch.equal(pad_msk[:, :128, :], torch.zeros((1, 128, 512), dtype=torch.float32))
    assert torch.equal(pad_msk[:, 384:, :], torch.zeros((1, 128, 512), dtype=torch.float32))
    assert torch.equal(pad_msk[:, 128:384, :], _ref_nearest(mask, 256, 512))
    # 标记 A 出现在 pad 内容区左上位置 (row ≈ 128 + 64 = 192, col ≈ 64)
    assert pad_img[0, 192, 64, 0] > 0.85 and pad_msk[0, 192, 64].item() == pytest.approx(0.9)
    assert pad_img[0, 192, 192, 1] > 0.85 and pad_msk[0, 192, 192].item() == pytest.approx(0.35)

    stretch_img, stretch_msk, _, _ = resize_image_for_gemini(FIXED_512, "stretch", image=image, mask=mask)
    torch.testing.assert_close(stretch_img, _ref_bicubic(image, 512, 512), atol=1e-6, rtol=0)
    assert torch.equal(stretch_msk, _ref_nearest(mask, 512, 512))
    assert stretch_img[0, 128, 64, 0] > 0.85 and stretch_msk[0, 128, 64].item() == pytest.approx(0.9)
    assert stretch_img[0, 410, 333, 2] > 0.90 and stretch_msk[0, 410, 333].item() == pytest.approx(0.85)


@pytest.mark.parametrize("fit", ["crop", "pad", "stretch"])
def test_all_zero_mask_stays_all_zero(fit):
    image = torch.full((2, 32, 48, 3), 0.7, dtype=torch.float32)
    mask = torch.zeros((2, 32, 48), dtype=torch.float32)

    out_image, out_mask, nat_image, nat_mask = resize_image_for_gemini(FIXED_512, fit, image=image, mask=mask)
    assert out_image.shape == (2, 512, 512, 3)
    assert torch.equal(out_mask, torch.zeros((2, 512, 512), dtype=torch.float32))
    assert nat_image.shape[:1] == (2,)
    assert torch.equal(nat_mask, torch.zeros_like(nat_mask))


def test_rgb_and_rgba_preserve_channels_and_alpha_never_changes_mask():
    # RGBA 48x32：左半透明 alpha=0.0，右半半透明 alpha=0.5，RGB=(0.2, 0.4, 0.6)
    rgba = torch.zeros((1, 32, 48, 4), dtype=torch.float32)
    rgba[..., 0] = 0.2
    rgba[..., 1] = 0.4
    rgba[..., 2] = 0.6
    rgba[:, :, 24:, 3] = 0.5

    # crop（仅图像）：alpha 被保留，但掩码仍全 1（不从 alpha 推导）
    crop_rgba, crop_msk, crop_nat_rgba, crop_nat_msk = resize_image_for_gemini(FIXED_512, "crop", image=rgba)
    assert crop_rgba.shape == (1, 512, 512, 4)
    assert crop_nat_rgba.shape == (1, 32, 32, 4)
    torch.testing.assert_close(crop_rgba, _ref_bicubic(rgba[:, :, 8:40, :], 512, 512), atol=1e-6, rtol=0)
    torch.testing.assert_close(crop_nat_rgba, _ref_bicubic(crop_rgba, 32, 32), atol=1e-6, rtol=0)
    assert crop_rgba[0, 256, 64, 3].item() == pytest.approx(0.0)
    assert crop_rgba[0, 256, 448, 3].item() == pytest.approx(0.5)
    assert torch.equal(crop_msk, torch.ones((1, 512, 512), dtype=torch.float32))
    assert torch.equal(crop_nat_msk, torch.ones((1, 32, 32), dtype=torch.float32))

    # pad（仅图像）：48x32 -> 512x341，pad_top=(512-341)//2=85，内容行 [85, 426)
    # 补边为不透明白色 (1,1,1,1)，内容区保留插值 alpha，内容区掩码全为 1（含 alpha=0 处）
    pad_rgba, pad_msk, pad_nat_rgba, pad_nat_msk = resize_image_for_gemini(FIXED_512, "pad", image=rgba)
    assert pad_rgba.shape == (1, 512, 512, 4)
    assert pad_nat_rgba.shape == (1, 48, 48, 4)
    assert torch.equal(pad_rgba[:, :85, :, :], torch.ones((1, 85, 512, 4), dtype=torch.float32))
    assert torch.equal(pad_rgba[:, 426:, :, :], torch.ones((1, 86, 512, 4), dtype=torch.float32))
    torch.testing.assert_close(pad_rgba[:, 85:426, :, :], _ref_bicubic(rgba, 341, 512), atol=1e-6, rtol=0)
    torch.testing.assert_close(pad_nat_rgba, _ref_bicubic(pad_rgba, 48, 48), atol=1e-6, rtol=0)
    assert pad_rgba[0, 256, 64, 3].item() == pytest.approx(0.0)
    assert pad_rgba[0, 256, 448, 3].item() == pytest.approx(0.5)
    assert torch.equal(pad_msk[:, :85, :], torch.zeros((1, 85, 512), dtype=torch.float32))
    assert torch.equal(pad_msk[:, 85:426, :], torch.ones((1, 341, 512), dtype=torch.float32))
    assert torch.equal(pad_msk[:, 426:, :], torch.zeros((1, 86, 512), dtype=torch.float32))
    assert torch.equal(pad_nat_msk, _ref_nearest(pad_msk, 48, 48))

    # stretch（配对掩码）：alpha 不改写用户传入的软掩码
    explicit_mask = torch.full((1, 32, 48), 0.3, dtype=torch.float32)
    stretch_rgba, stretch_msk, stretch_nat_rgba, stretch_nat_msk = resize_image_for_gemini(
        FIXED_512, "stretch", image=rgba, mask=explicit_mask
    )
    torch.testing.assert_close(stretch_rgba, _ref_bicubic(rgba, 512, 512), atol=1e-6, rtol=0)
    assert torch.equal(stretch_msk, torch.full((1, 512, 512), 0.3, dtype=torch.float32))
    torch.testing.assert_close(stretch_nat_rgba, _ref_bicubic(stretch_rgba, 39, 39), atol=1e-6, rtol=0)
    assert torch.equal(stretch_nat_msk, torch.full((1, 39, 39), 0.3, dtype=torch.float32))


def test_shared_geometry_computed_once_for_paired_inputs(monkeypatch):
    geo_calls = 0
    size_calls = 0
    orig_geo = image_resize._compute_resize_geometry
    orig_size = image_resize._resolve_target_size_validated

    def tracked_geo(*args, **kwargs):
        nonlocal geo_calls
        geo_calls += 1
        return orig_geo(*args, **kwargs)

    def tracked_size(*args, **kwargs):
        nonlocal size_calls
        size_calls += 1
        return orig_size(*args, **kwargs)

    monkeypatch.setattr(image_resize, "_compute_resize_geometry", tracked_geo)
    monkeypatch.setattr(image_resize, "_resolve_target_size_validated", tracked_size)
    image = torch.zeros((1, 32, 48, 3), dtype=torch.float32)
    mask = torch.ones((1, 32, 48), dtype=torch.float32)
    resize_image_for_gemini(FIXED_512, "pad", image=image, mask=mask)
    assert geo_calls == 1
    assert size_calls == 1


def test_input_validation_errors():
    # 两者均为空
    with pytest.raises(ValueError, match="图像或掩码"):
        resize_image_for_gemini(FIXED_512, "crop")

    # 批量、宽度、高度不一致
    with pytest.raises(ValueError, match="不一致"):
        resize_image_for_gemini(FIXED_512, "crop", image=torch.zeros((2, 16, 16, 3)), mask=torch.ones((1, 16, 16)))
    with pytest.raises(ValueError, match="不一致"):
        resize_image_for_gemini(FIXED_512, "crop", image=torch.zeros((1, 16, 20, 3)), mask=torch.ones((1, 16, 16)))
    with pytest.raises(ValueError, match="不一致"):
        resize_image_for_gemini(FIXED_512, "crop", image=torch.zeros((1, 20, 16, 3)), mask=torch.ones((1, 16, 16)))

    # 非法通道、维度、数值、类型、选项
    for bad_channels in (1, 2, 5):
        with pytest.raises(ValueError, match="通道"):
            resize_image_for_gemini(FIXED_512, "crop", image=torch.zeros((1, 16, 16, bad_channels)))

    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "crop", image=torch.zeros((16, 16, 3)))
    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "crop", mask=torch.zeros((16, 16)))
    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "crop", mask=torch.zeros((1, 1, 16, 16)))
    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "crop", image=torch.zeros((1, 16, 16, 3), dtype=torch.uint8))
    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "crop", image=torch.full((1, 16, 16, 3), -0.1))
    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "crop", mask=torch.full((1, 16, 16), 1.1))
    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "crop", image=torch.full((1, 16, 16, 3), float("nan")))
    with pytest.raises(ValueError):
        resize_image_for_gemini(FIXED_512, "fill", image=torch.zeros((1, 16, 16, 3)))
    with pytest.raises(ValueError):
        resize_image_for_gemini("auto (3k)", "crop", image=torch.zeros((1, 16, 16, 3)))


@pytest.mark.parametrize("dtype", [torch.float16, torch.bfloat16, torch.float32, torch.float64])
def test_output_dtype_batch_order_and_device_preservation(dtype):
    image = torch.zeros((3, 12, 16, 3), dtype=dtype)
    image[0] = 0.2
    image[1] = 0.5
    image[2] = 0.8
    mask = torch.zeros((3, 12, 16), dtype=dtype)
    mask[0] = 0.1
    mask[1] = 0.5
    mask[2] = 0.9

    out_img, out_msk, nat_img, nat_msk = resize_image_for_gemini(FIXED_512, "pad", image=image, mask=mask)
    for tensor in (out_img, out_msk, nat_img, nat_msk):
        assert tensor.dtype == torch.float32
    assert out_img.device == image.device
    assert nat_img.device == image.device
    assert out_msk.device == mask.device
    assert nat_msk.device == mask.device
    assert out_img.shape == (3, 512, 512, 3)
    assert out_msk.shape == (3, 512, 512)
    assert nat_img.shape == (3, 16, 16, 3)
    assert nat_msk.shape == (3, 16, 16)
    for idx, (img_val, msk_val) in enumerate(((0.2, 0.1), (0.5, 0.5), (0.8, 0.9))):
        assert out_img[idx, 256, 256, 0].item() == pytest.approx(img_val, abs=1e-2)
        assert out_msk[idx, 256, 256].item() == pytest.approx(msk_val, abs=1e-2)
        assert nat_img[idx, 8, 8, 0].item() == pytest.approx(img_val, abs=1e-2)
        assert nat_msk[idx, 8, 8].item() == pytest.approx(msk_val, abs=1e-2)

    if torch.cuda.is_available():
        cuda_dev = torch.device("cuda")
        c_img = image.to(device=cuda_dev)
        c_msk = mask.to(device=cuda_dev)
        out_c_img, out_c_msk, nat_c_img, nat_c_msk = resize_image_for_gemini(FIXED_512, "pad", image=c_img)
        assert all(
            t.device == c_img.device and t.dtype == torch.float32
            for t in (out_c_img, out_c_msk, nat_c_img, nat_c_msk)
        )

        out_m_img, out_m_msk, nat_m_img, nat_m_msk = resize_image_for_gemini(FIXED_512, "crop", mask=c_msk)
        assert all(
            t.device == c_msk.device and t.dtype == torch.float32
            for t in (out_m_img, out_m_msk, nat_m_img, nat_m_msk)
        )

        # 图像与掩码位于不同设备时，各自保留原设备
        cpu_img = torch.zeros((1, 8, 8, 3), dtype=torch.float32, device="cpu")
        cuda_msk = torch.ones((1, 8, 8), dtype=torch.float32, device=cuda_dev)
        mixed_img, mixed_msk, mixed_nat_img, mixed_nat_msk = resize_image_for_gemini(
            FIXED_512, "stretch", image=cpu_img, mask=cuda_msk
        )
        assert mixed_img.device == cpu_img.device
        assert mixed_nat_img.device == cpu_img.device
        assert mixed_msk.device == cuda_msk.device
        assert mixed_nat_msk.device == cuda_msk.device


# ---------------------------------------------------------------------------
# 阶段 03：补边颜色/模式与源尺度副本（GR-05、GR-06）
# ---------------------------------------------------------------------------


def test_pad_color_defaults_and_valid_formats():
    assert DEFAULT_PAD_COLOR == "1.0"

    # 灰度 0~1
    assert parse_pad_color("0") == (0.0, 0.0, 0.0)
    assert parse_pad_color("0.5") == pytest.approx((0.5, 0.5, 0.5))
    assert parse_pad_color("1") == (1.0, 1.0, 1.0)
    assert parse_pad_color(" 1.0 ") == (1.0, 1.0, 1.0)
    assert parse_pad_color(".25") == pytest.approx((0.25, 0.25, 0.25))

    # 逗号分隔 RGB：三项均在 [0, 1] 时直接使用；否则统一按 0~255 换算
    assert parse_pad_color("1,0,0") == (1.0, 0.0, 0.0)
    assert parse_pad_color("0.2, 0.4, 0.6") == pytest.approx((0.2, 0.4, 0.6))
    assert parse_pad_color("1, 1, 1") == (1.0, 1.0, 1.0)
    assert parse_pad_color("255,128,0") == pytest.approx((1.0, 128.0 / 255.0, 0.0))
    assert parse_pad_color("2, 0, 0") == pytest.approx((2.0 / 255.0, 0.0, 0.0))
    assert parse_pad_color("0.5, 1.5, 0.5") == pytest.approx((0.5 / 255.0, 1.5 / 255.0, 0.5 / 255.0))

    # #RGB 与 #RRGGBB
    assert parse_pad_color("#000") == (0.0, 0.0, 0.0)
    assert parse_pad_color("#f0a") == pytest.approx((1.0, 0.0, 170.0 / 255.0))
    assert parse_pad_color("#FFF") == (1.0, 1.0, 1.0)
    assert parse_pad_color("#804020") == pytest.approx((128.0 / 255.0, 64.0 / 255.0, 32.0 / 255.0))

    # Pillow 颜色名
    assert parse_pad_color("red") == (1.0, 0.0, 0.0)
    assert parse_pad_color("RebeccaPurple") == pytest.approx((102.0 / 255.0, 51.0 / 255.0, 153.0 / 255.0))
    assert parse_pad_color("black") == (0.0, 0.0, 0.0)
    assert parse_pad_color("white") == (1.0, 1.0, 1.0)

    # 特殊模式与空串
    assert parse_pad_color("edge") == "edge"
    assert parse_pad_color("EDGE") == "edge"
    assert parse_pad_color("average") == "average"
    assert parse_pad_color("extend") == "extend"
    assert parse_pad_color("mirror") == "mirror"
    assert parse_pad_color("transparent") == "transparent"
    assert parse_pad_color("TRANSPARENT") == "transparent"
    assert parse_pad_color("") == "transparent"
    assert parse_pad_color("   ") == "transparent"


@pytest.mark.parametrize(
    "invalid_color",
    [
        # 上游私有单字母及短缩写不移植
        "r",
        "g",
        "b",
        "w",
        "k",
        "e",
        "a",
        "ex",
        "mr",
        # 未知名称与未扩展语法
        "not_a_color",
        "rgb(255,0,0)",
        "rgba(255,0,0,1)",
        "hsl(0,100%,50%)",
        "(1,0,0)",
        "#1234",
        "#11223344",
        # 数值越界与非有限值
        "-0.1",
        "1.1",
        "255",
        "nan",
        "inf",
        "-inf",
        "-1,0,0",
        "0.5,-0.1,0.5",
        "256,0,0",
        "nan,0,0",
        "inf,0,0",
        # 非法分隔与格式
        "1,0",
        "1,0,0,1",
        "1,0,",
        "#12",
        "#12345",
        "#zzzzzz",
        "#1_2",
        "#+12",
        "0.5_0",
        None,
        1.0,
    ],
)
def test_pad_color_rejects_invalid_or_unsupported_values(invalid_color):
    with pytest.raises(ValueError, match="pad_color"):
        parse_pad_color(invalid_color)


def test_pad_color_parsed_only_when_consumed(monkeypatch):
    calls = 0
    original = image_resize.parse_pad_color

    def tracked(value):
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(image_resize, "parse_pad_color", tracked)

    rgb = torch.full((1, 16, 24, 3), 0.3, dtype=torch.float32)
    mask = torch.full((1, 16, 24), 0.6, dtype=torch.float32)

    # 已有 IMAGE 的 crop、stretch 不解析颜色，即使传入非法颜色或空串也不阻断或转 RGBA
    for fit in ("crop", "stretch"):
        out_img, out_msk, nat_img, nat_msk = resize_image_for_gemini(
            FIXED_512, fit, pad_color="not_a_color", image=rgb, mask=mask
        )
        assert out_img.shape == (1, 512, 512, 3)
        assert out_msk.shape == (1, 512, 512)
        assert nat_img.shape[3] == 3
        assert nat_msk.shape == nat_img.shape[:3]

        out_img_empty, _, nat_img_empty, _ = resize_image_for_gemini(
            FIXED_512, fit, pad_color="", image=rgb
        )
        assert out_img_empty.shape == (1, 512, 512, 3)
        assert nat_img_empty.shape[3] == 3
    assert calls == 0

    # 已有 IMAGE 的 pad 消费颜色：即使宽高比相同（补边边距为 0），非法颜色仍应拒绝
    same_ratio_img = torch.full((1, 512, 512, 3), 0.4, dtype=torch.float32)
    with pytest.raises(ValueError, match="pad_color"):
        resize_image_for_gemini(FIXED_512, "pad", pad_color="not_a_color", image=same_ratio_img)
    assert calls == 1

    # 仅 MASK 输入在所有变换下都消费颜色
    for fit in ("crop", "pad", "stretch"):
        with pytest.raises(ValueError, match="pad_color"):
            resize_image_for_gemini(FIXED_512, fit, pad_color="not_a_color", mask=mask)


@pytest.mark.parametrize("fit", ["crop", "pad", "stretch"])
@pytest.mark.parametrize(
    ("pad_color", "expected_rgb"),
    [
        ("0.25", (0.25, 0.25, 0.25)),
        ("255, 128, 0", (1.0, 128.0 / 255.0, 0.0)),
        ("#0f8", (0.0, 1.0, 136.0 / 255.0)),
        ("rebeccapurple", (102.0 / 255.0, 51.0 / 255.0, 153.0 / 255.0)),
        ("edge", (1.0, 1.0, 1.0)),
        ("average", (1.0, 1.0, 1.0)),
        ("extend", (1.0, 1.0, 1.0)),
        ("mirror", (1.0, 1.0, 1.0)),
        ("transparent", (1.0, 1.0, 1.0)),
        ("", (1.0, 1.0, 1.0)),
    ],
)
def test_mask_only_paired_rgb_uses_explicit_color_or_white(fit, pad_color, expected_rgb):
    mask = torch.zeros((2, 12, 16), dtype=torch.float32)
    mask[0] = 1.0
    mask[1, 3:9, 4:12] = 0.5

    out_img, out_msk, nat_img, nat_msk = resize_image_for_gemini(FIXED_512, fit, pad_color=pad_color, mask=mask)
    assert out_img.shape == (2, 512, 512, 3)
    assert nat_img.shape[3] == 3
    assert out_msk.shape == (2, 512, 512)
    assert nat_msk.shape == nat_img.shape[:3]

    color_t = torch.tensor(expected_rgb, dtype=torch.float32).view(1, 1, 1, 3)
    torch.testing.assert_close(out_img, color_t.expand_as(out_img), atol=1e-6, rtol=0)
    torch.testing.assert_close(nat_img, color_t.expand_as(nat_img), atol=1e-6, rtol=0)


def _asymmetric_pad_fixture_vertical() -> torch.Tensor:
    """2 帧 [2, 509, 512, 3]：pad 至 512x512 时内容尺寸恰好相同（pad_top=1, pad_bottom=2），四边像素各不相同。"""
    img = torch.full((2, 509, 512, 3), 0.5, dtype=torch.float32)
    # 帧 0：顶行左半 (1,0,0) 右半 (0,1,0) -> 行均值 (0.5, 0.5, 0.0)
    #       底行左半 (0,0,1) 右半 (0.4,0.4,0.4) -> 行均值 (0.2, 0.2, 0.7)
    img[0, 0, :256, :] = torch.tensor([1.0, 0.0, 0.0])
    img[0, 0, 256:, :] = torch.tensor([0.0, 1.0, 0.0])
    img[0, -1, :256, :] = torch.tensor([0.0, 0.0, 1.0])
    img[0, -1, 256:, :] = torch.tensor([0.4, 0.4, 0.4])
    # 帧 1：完全不同的边缘与中间值，验证各帧独立计算
    img[1, :, :, :] = 0.2
    img[1, 0, :, :] = torch.tensor([0.8, 0.1, 0.3])
    img[1, -1, :, :] = torch.tensor([0.1, 0.9, 0.2])
    return img


def _asymmetric_pad_fixture_horizontal() -> torch.Tensor:
    """2 帧 [2, 512, 509, 3]：pad 至 512x512 时 pad_left=1, pad_right=2。"""
    img = torch.full((2, 512, 509, 3), 0.3, dtype=torch.float32)
    img[0, :256, 0, :] = torch.tensor([0.9, 0.1, 0.1])
    img[0, 256:, 0, :] = torch.tensor([0.1, 0.1, 0.9])
    img[0, :256, -1, :] = torch.tensor([0.1, 0.9, 0.1])
    img[0, 256:, -1, :] = torch.tensor([0.5, 0.5, 0.5])

    img[1, :, :, :] = 0.7
    img[1, :, 0, :] = torch.tensor([0.2, 0.8, 0.4])
    img[1, :, -1, :] = torch.tensor([0.6, 0.2, 0.8])
    return img


def test_pad_constant_edge_average_extend_and_batch_isolation():
    v_img = _asymmetric_pad_fixture_vertical()
    h_img = _asymmetric_pad_fixture_horizontal()

    # 1. 常量颜色 RGB
    c_img, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="255, 128, 0", image=v_img)
    expected_orange = torch.tensor([1.0, 128.0 / 255.0, 0.0], dtype=torch.float32)
    torch.testing.assert_close(c_img[:, :1, :, :], expected_orange.view(1, 1, 1, 3).expand(2, 1, 512, 3))
    torch.testing.assert_close(c_img[:, 510:, :, :], expected_orange.view(1, 1, 1, 3).expand(2, 2, 512, 3))
    torch.testing.assert_close(c_img[:, 1:510, :, :], v_img, atol=1e-6, rtol=0)

    # 2. edge：上下补边取对应边缘均值且不跨帧平均
    ev_img, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="edge", image=v_img)
    torch.testing.assert_close(
        ev_img[0, :1, :, :],
        torch.tensor([0.5, 0.5, 0.0]).view(1, 1, 3).expand(1, 512, 3),
        atol=1e-5,
        rtol=0,
    )
    torch.testing.assert_close(
        ev_img[0, 510:, :, :],
        torch.tensor([0.2, 0.2, 0.7]).view(1, 1, 3).expand(2, 512, 3),
        atol=1e-5,
        rtol=0,
    )
    torch.testing.assert_close(
        ev_img[1, :1, :, :],
        torch.tensor([0.8, 0.1, 0.3]).view(1, 1, 3).expand(1, 512, 3),
        atol=1e-5,
        rtol=0,
    )
    torch.testing.assert_close(
        ev_img[1, 510:, :, :],
        torch.tensor([0.1, 0.9, 0.2]).view(1, 1, 3).expand(2, 512, 3),
        atol=1e-5,
        rtol=0,
    )

    # edge 左右补边（含奇数余量 left=1, right=2）
    eh_img, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="edge", image=h_img)
    torch.testing.assert_close(
        eh_img[0, :, :1, :],
        torch.tensor([0.5, 0.1, 0.5]).view(1, 1, 3).expand(512, 1, 3),
        atol=1e-5,
        rtol=0,
    )
    torch.testing.assert_close(
        eh_img[0, :, 510:, :],
        torch.tensor([0.3, 0.7, 0.3]).view(1, 1, 3).expand(512, 2, 3),
        atol=1e-5,
        rtol=0,
    )
    torch.testing.assert_close(
        eh_img[1, :, :1, :],
        torch.tensor([0.2, 0.8, 0.4]).view(1, 1, 3).expand(512, 1, 3),
        atol=1e-5,
        rtol=0,
    )
    torch.testing.assert_close(
        eh_img[1, :, 510:, :],
        torch.tensor([0.6, 0.2, 0.8]).view(1, 1, 3).expand(512, 2, 3),
        atol=1e-5,
        rtol=0,
    )

    # 3. average：逐帧仅对缩放内容区求均值，新增边缘不参与平均
    av_img, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="average", image=v_img)
    mean_frame0 = v_img[0].mean(dim=(0, 1))
    mean_frame1 = v_img[1].mean(dim=(0, 1))
    assert not torch.allclose(mean_frame0, mean_frame1)
    torch.testing.assert_close(av_img[0, :1, :, :], mean_frame0.view(1, 1, 3).expand(1, 512, 3), atol=1e-5, rtol=0)
    torch.testing.assert_close(av_img[0, 510:, :, :], mean_frame0.view(1, 1, 3).expand(2, 512, 3), atol=1e-5, rtol=0)
    torch.testing.assert_close(av_img[1, :1, :, :], mean_frame1.view(1, 1, 3).expand(1, 512, 3), atol=1e-5, rtol=0)
    torch.testing.assert_close(av_img[1, 510:, :, :], mean_frame1.view(1, 1, 3).expand(2, 512, 3), atol=1e-5, rtol=0)

    # 4. extend：沿边复制最近边界像素，保留边界空间变化（左右半不同，不均化）
    exv_img, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="extend", image=v_img)
    torch.testing.assert_close(exv_img[:, :1, :, :], v_img[:, :1, :, :], atol=1e-6, rtol=0)
    torch.testing.assert_close(exv_img[:, 510:, :, :], v_img[:, -1:, :, :].expand(2, 2, 512, 3), atol=1e-6, rtol=0)
    assert exv_img[0, 0, 10, 0].item() == pytest.approx(1.0, abs=1e-6)
    assert exv_img[0, 0, 400, 1].item() == pytest.approx(1.0, abs=1e-6)

    exh_img, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="extend", image=h_img)
    torch.testing.assert_close(exh_img[:, :, :1, :], h_img[:, :, :1, :], atol=1e-6, rtol=0)
    torch.testing.assert_close(exh_img[:, :, 510:, :], h_img[:, :, -1:, :].expand(2, 512, 2, 3), atol=1e-6, rtol=0)
    assert exh_img[0, 10, 0, 0].item() == pytest.approx(0.9, abs=1e-6)
    assert exh_img[0, 400, 0, 2].item() == pytest.approx(0.9, abs=1e-6)


def test_pad_mirror_short_sequences_single_pixel_axes_and_multi_period():
    # 独立列出短序列预期镜像结果（不从被测实现反推），反射时不重复边界端点
    # 序列 [0.1, 0.2, 0.3, 0.4]：left=2 -> [0.3, 0.2]，right=3 -> [0.3, 0.2, 0.1]
    seq4 = torch.tensor([0.1, 0.2, 0.3, 0.4], dtype=torch.float32).view(1, 1, 4, 1)
    padded_4_short = image_resize._pad_mirror(seq4, pad_top=0, pad_bottom=0, pad_left=2, pad_right=3)
    assert padded_4_short.view(-1).tolist() == pytest.approx([0.3, 0.2, 0.1, 0.2, 0.3, 0.4, 0.3, 0.2, 0.1])

    # 超出长度（大于一个完整反射周期）：left=6, right=6
    padded_4_wide = image_resize._pad_mirror(seq4, pad_top=0, pad_bottom=0, pad_left=6, pad_right=6)
    assert padded_4_wide.view(-1).tolist() == pytest.approx(
        [0.1, 0.2, 0.3, 0.4, 0.3, 0.2, 0.1, 0.2, 0.3, 0.4, 0.3, 0.2, 0.1, 0.2, 0.3, 0.4]
    )

    # 长度为 2 的短序列 [0.2, 0.8] + 奇数补边余量 left=3, right=4
    seq2 = torch.tensor([0.2, 0.8], dtype=torch.float32).view(1, 2, 1, 1)
    padded_2 = image_resize._pad_mirror(seq2, pad_top=3, pad_bottom=4, pad_left=0, pad_right=0)
    assert padded_2.view(-1).tolist() == pytest.approx([0.8, 0.2, 0.8, 0.2, 0.8, 0.2, 0.8, 0.2, 0.8])

    # 端到端单像素高度（1x512 -> 512x512，pad_top=255, pad_bottom=256）：重复该单行，不挂起
    row1 = torch.linspace(0.1, 0.9, 512, dtype=torch.float32).view(1, 1, 512, 1).expand(1, 1, 512, 3).clone()
    out_row1, msk_row1, nat_row1, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="mirror", image=row1)
    assert out_row1.shape == (1, 512, 512, 3)
    torch.testing.assert_close(out_row1, row1.expand(1, 512, 512, 3), atol=1e-6, rtol=0)
    assert torch.equal(msk_row1[:, :255, :], torch.zeros((1, 255, 512), dtype=torch.float32))
    assert torch.equal(msk_row1[:, 255:256, :], torch.ones((1, 1, 512), dtype=torch.float32))
    assert torch.equal(msk_row1[:, 256:, :], torch.zeros((1, 256, 512), dtype=torch.float32))
    assert nat_row1.shape == (1, 512, 512, 3)

    # 端到端单像素宽度（512x1 -> 512x512，pad_left=255, pad_right=256）
    col1 = torch.linspace(0.2, 0.8, 512, dtype=torch.float32).view(1, 512, 1, 1).expand(1, 512, 1, 3).clone()
    out_col1, msk_col1, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="mirror", image=col1)
    torch.testing.assert_close(out_col1, col1.expand(1, 512, 512, 3), atol=1e-6, rtol=0)
    assert torch.equal(msk_col1[:, :, 255:256], torch.ones((1, 512, 1), dtype=torch.float32))

    # 端到端超宽多周期反射 + 奇数余量（512x3 -> 512x512，pad_left=254, pad_right=255）
    strip = torch.zeros((2, 512, 3, 3), dtype=torch.float32)
    strip[0, :, 0, :] = 0.1
    strip[0, :, 1, :] = 0.5
    strip[0, :, 2, :] = 0.9
    strip[1, :, 0, :] = 0.8
    strip[1, :, 1, :] = 0.4
    strip[1, :, 2, :] = 0.2
    out_strip, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="mirror", image=strip)
    # 周期 4：[254..256] 为内容 [c0, c1, c2]；向左 [253, 252, 251, 250] 为 [c1, c2, c1, c0]
    assert out_strip[0, 100, 253, 0].item() == pytest.approx(0.5, abs=1e-6)
    assert out_strip[0, 100, 252, 0].item() == pytest.approx(0.9, abs=1e-6)
    assert out_strip[0, 100, 251, 0].item() == pytest.approx(0.5, abs=1e-6)
    assert out_strip[0, 100, 250, 0].item() == pytest.approx(0.1, abs=1e-6)
    # 向右 [257, 258, 259, 260] 为 [c1, c0, c1, c2]，最右端 511 对应索引 (511-254)=257 -> 257%4=1 -> c1
    assert out_strip[0, 100, 257, 0].item() == pytest.approx(0.5, abs=1e-6)
    assert out_strip[0, 100, 258, 0].item() == pytest.approx(0.1, abs=1e-6)
    assert out_strip[0, 100, 511, 0].item() == pytest.approx(0.5, abs=1e-6)
    assert out_strip[1, 100, 253, 0].item() == pytest.approx(0.4, abs=1e-6)
    assert out_strip[1, 100, 252, 0].item() == pytest.approx(0.2, abs=1e-6)


@pytest.mark.parametrize("transparent_value", ["transparent", ""])
def test_pad_transparent_rgb_and_semi_transparent_rgba(transparent_value):
    # RGB 512x509 -> 512x512：转为 RGBA，内容区 alpha=1，左右补边为透明黑 (0,0,0,0)
    rgb = torch.full((1, 512, 509, 3), 0.6, dtype=torch.float32)
    out_rgba, out_msk, nat_rgba, nat_msk = resize_image_for_gemini(
        FIXED_512, "pad", pad_color=transparent_value, image=rgb
    )
    assert out_rgba.shape == (1, 512, 512, 4)
    assert nat_rgba.shape == (1, 512, 512, 4)
    assert torch.equal(out_rgba[:, :, :1, :], torch.zeros((1, 512, 1, 4), dtype=torch.float32))
    assert torch.equal(out_rgba[:, :, 510:, :], torch.zeros((1, 512, 2, 4), dtype=torch.float32))
    torch.testing.assert_close(out_rgba[:, :, 1:510, :3], rgb, atol=1e-6, rtol=0)
    assert torch.equal(out_rgba[:, :, 1:510, 3], torch.ones((1, 512, 509), dtype=torch.float32))
    torch.testing.assert_close(nat_rgba, _ref_bicubic(out_rgba, 512, 512), atol=1e-6, rtol=0)
    assert torch.equal(out_msk[:, :, :1], torch.zeros((1, 512, 1), dtype=torch.float32))
    assert torch.equal(out_msk[:, :, 1:510], torch.ones((1, 512, 509), dtype=torch.float32))
    assert torch.equal(out_msk[:, :, 510:], torch.zeros((1, 512, 2), dtype=torch.float32))
    assert torch.equal(nat_msk, _ref_nearest(out_msk, 512, 512))

    # 即使 RGB 宽高与目标完全一致（补边边距为 0），选择 transparent/空串仍应输出 RGBA（alpha=1）
    exact_rgb = torch.full((1, 512, 512, 3), 0.3, dtype=torch.float32)
    exact_rgba, _, exact_nat_rgba, _ = resize_image_for_gemini(
        FIXED_512, "pad", pad_color=transparent_value, image=exact_rgb
    )
    assert exact_rgba.shape == (1, 512, 512, 4)
    assert exact_nat_rgba.shape == (1, 512, 512, 4)
    assert torch.equal(exact_rgba[..., 3], torch.ones((1, 512, 512), dtype=torch.float32))

    # 半透明 RGBA 输入（509x512 -> 512x512，pad_top=1, pad_bottom=2）
    rgba = torch.zeros((1, 509, 512, 4), dtype=torch.float32)
    rgba[..., :3] = 0.4
    rgba[:, :250, :, 3] = 0.25
    rgba[:, 250:, :, 3] = 0.75

    # transparent 保留内容 alpha，新增区域为透明黑
    tr_rgba, _, _, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color=transparent_value, image=rgba)
    assert torch.equal(tr_rgba[:, :1, :, :], torch.zeros((1, 1, 512, 4), dtype=torch.float32))
    assert torch.equal(tr_rgba[:, 510:, :, :], torch.zeros((1, 2, 512, 4), dtype=torch.float32))
    torch.testing.assert_close(tr_rgba[:, 1:251, :, 3], torch.full((1, 250, 512), 0.25), atol=1e-6, rtol=0)
    torch.testing.assert_close(tr_rgba[:, 251:510, :, 3], torch.full((1, 259, 512), 0.75), atol=1e-6, rtol=0)

    # 常量颜色补边时 RGBA 内容保留原有 alpha，新增补边区域 alpha 为 1
    col_rgba, _, col_nat_rgba, _ = resize_image_for_gemini(FIXED_512, "pad", pad_color="0.2, 0.4, 0.6", image=rgba)
    expected_fill = torch.tensor([0.2, 0.4, 0.6, 1.0], dtype=torch.float32)
    torch.testing.assert_close(col_rgba[:, :1, :, :], expected_fill.view(1, 1, 1, 4).expand(1, 1, 512, 4))
    torch.testing.assert_close(col_rgba[:, 510:, :, :], expected_fill.view(1, 1, 1, 4).expand(1, 2, 512, 4))
    torch.testing.assert_close(col_rgba[:, 1:251, :, 3], torch.full((1, 250, 512), 0.25), atol=1e-6, rtol=0)
    torch.testing.assert_close(col_rgba[:, 251:510, :, 3], torch.full((1, 259, 512), 0.75), atol=1e-6, rtol=0)
    assert col_nat_rgba[0, 0, 256, 3].item() == pytest.approx(1.0, abs=1e-6)
    assert col_nat_rgba[0, 128, 256, 3].item() == pytest.approx(0.25, abs=1e-6)
    assert col_nat_rgba[0, 384, 256, 3].item() == pytest.approx(0.75, abs=1e-6)


def test_changing_pad_color_leaves_masks_identical():
    rgba = torch.rand((2, 24, 36, 4), dtype=torch.float32)
    rgba[:, :, :, 3] = 0.2
    mask = torch.linspace(0.0, 1.0, 2 * 24 * 36, dtype=torch.float32).view(2, 24, 36)

    _, base_mask, _, base_nat_mask = resize_image_for_gemini(
        FIXED_512, "pad", pad_color="1.0", image=rgba, mask=mask
    )
    for color in ("0", "255,0,128", "#0f0", "cornflowerblue", "edge", "average", "extend", "mirror", "transparent", ""):
        _, msk, _, nat_msk = resize_image_for_gemini(
            FIXED_512, "pad", pad_color=color, image=rgba, mask=mask
        )
        assert torch.equal(msk, base_mask)
        assert torch.equal(nat_msk, base_nat_mask)

        # 仅图像（不传 mask）时，更换任何颜色或透明模式也不会改变主掩码或源尺度掩码
        _, img_only_msk, _, img_only_nat_msk = resize_image_for_gemini(
            FIXED_512, "pad", pad_color=color, image=rgba
        )
        _, default_img_only_msk, _, default_img_only_nat_msk = resize_image_for_gemini(
            FIXED_512, "pad", pad_color="1.0", image=rgba
        )
        assert torch.equal(img_only_msk, default_img_only_msk)
        assert torch.equal(img_only_nat_msk, default_img_only_nat_msk)


@pytest.mark.parametrize("pad_color", ["1.0", "0.2,0.5,0.8", "edge", "average", "extend", "mirror", "transparent"])
def test_high_contrast_bicubic_overshoot_is_clamped_in_main_and_native(pad_color):
    """回归：高对比度阶跃边界在双三次插值会产生约 -0.19/+1.21 过冲；主输出、均值计算及源尺度二次插值都须位于 [0,1]。"""
    sharp = torch.zeros((1, 48, 64, 3), dtype=torch.float32)
    sharp[:, :, 32:, :] = 1.0
    sharp[:, :16, :, :] = 1.0
    sharp[:, 32:, :32, :] = 1.0

    # 先验证该输入在未 clamp 的双三次插值下确实会越界，保证测试有效捕捉问题
    raw_bicubic = F.interpolate(sharp.permute(0, 3, 1, 2), size=(384, 512), mode="bicubic", align_corners=False)
    assert float(raw_bicubic.min()) < -0.05
    assert float(raw_bicubic.max()) > 1.05

    out_img, out_msk, nat_img, nat_msk = resize_image_for_gemini(
        FIXED_512, "pad", pad_color=pad_color, image=sharp
    )
    for tensor in (out_img, out_msk, nat_img, nat_msk):
        assert float(tensor.min()) >= 0.0
        assert float(tensor.max()) <= 1.0

    # edge 与 average 使用 clamp 后的内容区计算均值（非未 clamp 过冲值）
    clamped_content = torch.clamp(raw_bicubic.permute(0, 2, 3, 1), 0.0, 1.0)
    if pad_color == "average":
        expected_avg = clamped_content.mean(dim=(1, 2)).view(1, 1, 1, 3)
        torch.testing.assert_close(out_img[:, :64, :, :], expected_avg.expand(1, 64, 512, 3), atol=1e-6, rtol=0)
    elif pad_color == "edge":
        expected_top = clamped_content[:, 0, :, :].mean(dim=1).view(1, 1, 1, 3)
        expected_bot = clamped_content[:, -1, :, :].mean(dim=1).view(1, 1, 1, 3)
        torch.testing.assert_close(out_img[:, :64, :, :], expected_top.expand(1, 64, 512, 3), atol=1e-6, rtol=0)
        torch.testing.assert_close(out_img[:, 448:, :, :], expected_bot.expand(1, 64, 512, 3), atol=1e-6, rtol=0)


@pytest.mark.parametrize(
    ("src_w", "src_h", "dst_w", "dst_h", "fit", "expected_native"),
    [
        # 四个规定验收样例
        (640, 480, 512, 512, "crop", (480, 480)),
        (640, 480, 512, 512, "pad", (640, 640)),
        (640, 480, 512, 512, "stretch", (554, 554)),
        (1920, 1080, 1376, 768, "crop", (1935, 1080)),  # 实际比 43:24，略大于源宽 1920
        # 竖图与对称样例
        (480, 640, 512, 512, "crop", (480, 480)),
        (480, 640, 512, 512, "pad", (640, 640)),
        (480, 640, 512, 512, "stretch", (554, 554)),
        (1080, 1920, 768, 1376, "crop", (1080, 1935)),
        # 极端比例与最小边/倍数下限 k>=1
        (1, 1, 1456, 176, "crop", (91, 11)),
        (10000, 10, 1456, 176, "crop", (91, 11)),
        (10000, 10, 1456, 176, "pad", (10010, 1210)),
        (10, 10000, 176, 1456, "pad", (1210, 10010)),
        (1000, 1, 512, 512, "crop", (1, 1)),
        (1000, 1, 512, 512, "pad", (1000, 1000)),
        (1000, 1, 512, 512, "stretch", (32, 32)),
        # 非整数源比例与源尺度略大于原图
        (777, 513, 1200, 896, "crop", (675, 504)),
        (1000, 1000, 1376, 768, "pad", (1806, 1008)),
        # 源图比例与目标实际比例完全相等：整数运算不得因浮点误差多取或少取 1
        (600, 448, 600, 448, "pad", (600, 448)),
        (632, 424, 632, 424, "pad", (632, 424)),
        (2352, 1008, 784, 336, "crop", (2352, 1008)),
        # 512 档非 16 对齐的校准尺寸
        (1200, 900, 600, 448, "crop", (1200, 896)),
        (1200, 900, 448, 600, "pad", (1176, 1575)),
        (900, 600, 632, 424, "stretch", (869, 583)),
        (600, 900, 424, 632, "crop", (583, 869)),
    ],
)
def test_compute_native_size_gr06(src_w, src_h, dst_w, dst_h, fit, expected_native):
    assert compute_native_size(src_w, src_h, dst_w, dst_h, fit) == expected_native


@pytest.mark.parametrize("bad_fit", ["fill", "", None])
def test_compute_native_size_validation(bad_fit):
    with pytest.raises(ValueError):
        compute_native_size(640, 480, 512, 512, bad_fit)
    with pytest.raises(ValueError):
        compute_native_size(0, 480, 512, 512, "crop")
    with pytest.raises(ValueError):
        compute_native_size(640, 480, 512, -1, "crop")


def test_native_composition_comes_from_finished_main_output():
    """验证源尺度从最终主输出再次缩放，而非独立对原图重新执行裁剪或补边。"""
    # 1. 高频 1px 黑白棋盘格（1200x1000 -> 512x512 crop -> native 1000x1000）：
    #    主图先降采样到 512x512 会平滑高频纹理，再放大回 1000x1000 与直接裁剪原图完全不同。
    y_idx = torch.arange(1200).view(1, 1200, 1, 1)
    x_idx = torch.arange(1000).view(1, 1, 1000, 1)
    checker = ((y_idx + x_idx) % 2).to(torch.float32)
    src_img = checker.expand(1, 1200, 1000, 3).clone()
    src_msk = ((y_idx.squeeze(-1) * 2 + x_idx.squeeze(-1)) % 3).to(torch.float32) / 2.0

    # 非居中不对称标记以确认取景位置一同保持
    src_img[:, 120:180, 50:110, :] = torch.tensor([0.9, 0.1, 0.2])
    src_msk[:, 120:180, 50:110] = 0.75

    out_img, out_msk, nat_img, nat_msk = resize_image_for_gemini(FIXED_512, "crop", image=src_img, mask=src_msk)
    assert out_img.shape == (1, 512, 512, 3)
    assert nat_img.shape == (1, 1000, 1000, 3)
    assert nat_msk.shape == (1, 1000, 1000)

    torch.testing.assert_close(nat_img, _ref_bicubic(out_img, 1000, 1000), atol=1e-6, rtol=0)
    assert torch.equal(nat_msk, _ref_nearest(out_msk, 1000, 1000))
    # 明确区分“从主输出再缩放”与“直接对原图中心裁切”
    direct_crop_img = src_img[:, 100:1100, :, :]
    assert float((nat_img - direct_crop_img).abs().max()) > 0.2

    # 2. 非对称 pad + transparent RGBA：源尺度同时继承非居中构图、透明度与透明黑补边
    rgba = torch.zeros((1, 120, 240, 4), dtype=torch.float32)
    rgba[..., :3] = 0.2
    rgba[..., 3] = 0.5
    rgba[:, 10:40, 20:80, :3] = torch.tensor([0.9, 0.3, 0.1])
    rgba[:, 10:40, 20:80, 3] = 0.9
    pad_msk = torch.full((1, 120, 240), 0.25, dtype=torch.float32)
    pad_msk[:, 10:40, 20:80] = 0.85

    p_img, p_msk, p_nat_img, p_nat_msk = resize_image_for_gemini(
        FIXED_512, "pad", pad_color="transparent", image=rgba, mask=pad_msk
    )
    assert p_img.shape == (1, 512, 512, 4)
    assert p_nat_img.shape == (1, 240, 240, 4)
    assert p_nat_msk.shape == (1, 240, 240)
    torch.testing.assert_close(p_nat_img, _ref_bicubic(p_img, 240, 240), atol=1e-6, rtol=0)
    assert torch.equal(p_nat_msk, _ref_nearest(p_msk, 240, 240))
    # 上下补边带在源尺度仍保持透明黑与掩码 0
    assert torch.equal(p_nat_img[:, :50, :, :], torch.zeros((1, 50, 240, 4), dtype=torch.float32))
    assert torch.equal(p_nat_msk[:, :60, :], torch.zeros((1, 60, 240), dtype=torch.float32))
    # 非居中高 alpha 标记位于上方内容左半区
    assert p_nat_img[0, 85, 50, 0] > 0.8 and p_nat_img[0, 85, 50, 3] > 0.85
    assert p_nat_msk[0, 85, 50].item() == pytest.approx(0.85)


def test_input_tensors_are_never_mutated_in_place():
    image = torch.linspace(0.0, 1.0, 2 * 32 * 48 * 3, dtype=torch.float32).view(2, 32, 48, 3)
    mask = torch.linspace(0.0, 1.0, 2 * 32 * 48, dtype=torch.float32).view(2, 32, 48)
    orig_image = image.clone()
    orig_mask = mask.clone()

    for fit, pad_color in (
        ("crop", "1.0"),
        ("pad", "1.0"),
        ("pad", "edge"),
        ("pad", "average"),
        ("pad", "extend"),
        ("pad", "mirror"),
        ("pad", "transparent"),
        ("stretch", "1.0"),
    ):
        resize_image_for_gemini(FIXED_512, fit, pad_color=pad_color, image=image, mask=mask)
        assert torch.equal(image, orig_image)
        assert torch.equal(mask, orig_mask)
