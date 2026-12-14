import types
from unittest.mock import patch

import cv2
import numpy as np
import pytest
import torch
from mediatoolkit.core.compositing import load_logo_rgba
from mediatoolkit.nodes.image.alpha_blend import BlendImageWithAlpha
from mediatoolkit.nodes.image.edge_sharpen import SharpenImageEdges
from mediatoolkit.nodes.image.focus_stack import StackImageFocus
from mediatoolkit.nodes.image.image_stack import StackImagesVertically
from mediatoolkit.nodes.image.logo_overlay import OverlayLogoFromFile
from mediatoolkit.nodes.image.masked_blend import BlendImagesWithMask
from mediatoolkit.nodes.image.smart_crop import CropImageByMaskCentroid
from mediatoolkit.nodes.mask.draw_bboxes_mask import DrawBBoxesAndMask
from mediatoolkit.nodes.mask.mask_comparison import CompareMaskSimilarity
from mediatoolkit.nodes.mask.mask_expand import ExpandMaskDirections


@pytest.mark.parametrize(
    "direction, extent, expected_y, expected_x",
    [
        ("left", 3, [7], [4, 5, 6, 7]),
        ("right", 3, [7], [7, 8, 9, 10]),
        ("top", 2, [5, 6, 7], [7]),
        ("bottom", 2, [7, 8, 9], [7]),
    ],
)
def test_directional_expansion_uses_correct_direction_and_exact_distance(direction, extent, expected_y, expected_x):  # mask_direction_distance
    mask = torch.zeros((2, 15, 15), dtype=torch.float64)
    mask[:, 7, 7] = 1
    arguments = {"left": 0, "right": 0, "top": 0, "bottom": 0}
    arguments[direction] = extent
    actual = ExpandMaskDirections.execute(mask, **arguments)[0]
    expected = torch.zeros_like(mask)
    for y in expected_y:
        for x in expected_x:
            expected[:, y, x] = 1
    torch.testing.assert_close(actual, expected, rtol=0, atol=0)
    assert actual.dtype == mask.dtype and actual.device == mask.device
    assert mask.sum() == 2


def test_combined_expansion_is_rectangular_and_clips_at_boundaries():
    mask = torch.zeros((1, 5, 7))
    mask[0, 2, 3] = 0.5
    actual = ExpandMaskDirections.execute(mask, 200, 1, 1, 200)[0]
    expected = torch.zeros_like(mask)
    expected[:, 1:, :5] = 0.5
    torch.testing.assert_close(actual, expected, rtol=0, atol=0)


def test_zero_expansion_preserves_all_batches_and_values():
    mask = torch.arange(30, dtype=torch.float64).reshape(2, 3, 5) / 30
    actual = ExpandMaskDirections.execute(mask, 0, 0, 0, 0)[0]
    assert actual is not mask
    torch.testing.assert_close(actual, mask, rtol=0, atol=0)


@pytest.mark.parametrize("height,width", [(1, 1), (1, 3), (3, 5)])
def test_tiny_crop_has_nonempty_output(height, width):
    image = torch.ones((2, height, width, 3), dtype=torch.float64)
    mask = torch.ones((2, height, width), dtype=torch.float64)
    out_image, out_mask = CropImageByMaskCentroid.execute(image, mask, "1:1", 1, 1, 0.05).result
    assert min(out_image.shape[1:3]) >= 1
    assert out_image.shape[0] == 2 and out_mask.shape[0] == 2
    assert out_image.dtype == image.dtype and out_mask.dtype == mask.dtype


def test_crop_rejects_mismatched_mask_size_or_batch():
    """B4 回归（2026-12-11）：MASK 与 IMAGE 尺寸/批量不一致须 ValueError，不静默错位裁剪。"""
    from pytest import raises

    image = torch.ones((1, 64, 64, 3))
    # 尺寸不一致（旧实现: 质心坐标系混用，裁剪框落错位置且无告警）
    with raises(ValueError, match="尺寸不一致"):
        CropImageByMaskCentroid.execute(image, torch.ones((1, 16, 16)), "1:1", 1, 1, 0.5)
    # 批量不一致（旧实现: 输出 image 与 mask 批量数不同，静默通过）
    with raises(ValueError, match="尺寸不一致"):
        CropImageByMaskCentroid.execute(torch.ones((2, 64, 64, 3)), torch.ones((1, 64, 64)), "1:1", 1, 1, 0.5)


def test_tiny_masked_blend_resize_is_one_pixel():  # tiny_blend_resize
    result = BlendImagesWithMask.execute(
        torch.zeros((1, 8, 8, 3)), torch.ones((1, 2, 2, 3)), torch.ones((1, 8, 8)), 0.01
    )[0]
    assert result[0, 0, 0].tolist() == [1.0, 1.0, 1.0]
    assert float(result.sum()) == 3.0


def test_tiny_stack_resize_preserves_one_pixel_height():  # retained_image_stack_range
    output, count = StackImagesVertically.execute(
        2, "min", image_1=torch.zeros((1, 1, 100, 3)), image_2=torch.ones((1, 1, 1, 3))
    ).result
    assert output.shape == (1, 2, 1, 3) and count == 2


@pytest.mark.parametrize("method", ["sobel", "laplacian"])
def test_uniform_images_have_finite_zero_edges(method):  # _sobel_edge, _laplacian_edge
    image = torch.full((1, 8, 8, 3), 0.5)
    with np.errstate(all="raise"):
        output = SharpenImageEdges.execute(image, method=method)[0]
    torch.testing.assert_close(output, torch.full_like(output, 127 / 255), rtol=0, atol=0)
    assert torch.isfinite(output).all()


def test_filtered_feature_points_need_four_points_before_homography():  # insufficient_homography
    keypoints = [cv2.KeyPoint(float(i % 5), float(i // 5), 1) for i in range(10)]
    detector = types.SimpleNamespace(detectAndCompute=lambda *args: (keypoints, np.ones((10, 32), dtype=np.uint8)))
    matcher = types.SimpleNamespace(match=lambda *args: [cv2.DMatch(i, i, float(i)) for i in range(10)])
    a = np.zeros((8, 8, 3), dtype=np.uint8)
    b = np.ones_like(a)
    with (
        patch("cv2.ORB_create", return_value=detector),
        patch("cv2.BFMatcher", return_value=matcher),
        patch("cv2.findHomography") as homography,
    ):
        actual = StackImageFocus._align_feature(a, b)
    assert actual is b
    homography.assert_not_called()


def test_alpha_interpolation_remains_bounded_without_color_fringe():  # alpha_interpolation_range
    logo = torch.ones((1, 2, 2, 4))
    logo[0, :, :, 3] = torch.tensor([[0.0, 1.0], [0.0, 1.0]])
    composed, preview = BlendImageWithAlpha.execute(torch.zeros((1, 8, 8, 3)), logo).result
    for output in (composed, preview):
        assert torch.isfinite(output).all()
        assert float(output.min()) >= 0 and float(output.max()) <= 1
    visible = preview[..., 3] > 0.01
    torch.testing.assert_close(
        preview[..., :3][visible], torch.ones_like(preview[..., :3][visible]), rtol=0, atol=1e-06
    )


@pytest.mark.parametrize("opacity", [0.0, 0.5, 1.0])
def test_alpha_numeric_rule_and_mask_overrides_rgba(opacity):
    background = torch.full((1, 2, 2, 3), 0.2)
    logo = torch.ones((1, 2, 2, 4))
    logo[..., 3] = 0
    composed, preview = BlendImageWithAlpha.execute(background, logo, torch.full((1, 2, 2), opacity)).result
    torch.testing.assert_close(composed, torch.full_like(composed, 0.2 * (1 - opacity) + opacity), rtol=0, atol=1e-07)
    torch.testing.assert_close(preview[..., 3], torch.full_like(preview[..., 3], opacity), rtol=0, atol=0)


def test_alpha_degenerate_canvas_and_logo_dimensions_have_one_pixel():
    result, preview = BlendImageWithAlpha.execute(
        torch.ones((1, 1, 100, 3)), torch.ones((1, 100, 1, 4)), target_size=1
    ).result
    assert result.shape == (1, 1, 1, 3)
    assert preview.shape == (1, 1, 1, 4)


@pytest.mark.parametrize("dtype, maximum", [(np.uint8, 255), (np.uint16, 65535)])
@pytest.mark.parametrize("channels", [1, 3, 4])
def test_logo_all_channels_normalize_actual_bit_depth(tmp_path, dtype, maximum, channels):  # logo_16bit_range
    shape = (2, 2) if channels == 1 else (2, 2, channels)
    value = maximum // 2
    raw = np.full(shape, value, dtype=dtype)
    path = tmp_path / "logo.png"
    assert cv2.imwrite(str(path), raw)
    actual = load_logo_rgba(path)
    np.testing.assert_allclose(actual[..., :3], value / maximum, rtol=0, atol=1e-07)
    np.testing.assert_allclose(actual[..., 3], value / maximum if channels == 4 else 1.0, rtol=0, atol=1e-07)


def test_logo_la_mode_tiff_alpha_survives(tmp_path):
    # 缺陷回归：OpenCV 把 LA TIFF 解码为二维丢弃 alpha，Logo 曾被补成完全不透明。
    import io as _io

    from PIL import Image

    la = Image.fromarray(np.array([[[100, 128]]], dtype=np.uint8).reshape(1, 1, 2), mode="LA")
    path = tmp_path / "logo_la.tiff"
    buffer = _io.BytesIO()
    la.save(buffer, format="TIFF")
    path.write_bytes(buffer.getvalue())
    rgba = load_logo_rgba(path)
    np.testing.assert_allclose(rgba[..., 0], 100 / 255.0, rtol=0, atol=1e-6)
    np.testing.assert_allclose(rgba[..., 3], 128 / 255.0, rtol=0, atol=1e-6)


def test_draw_bboxes_canvas_clamps_negative_extent():
    # 缺陷回归：负坐标框曾使画布尺寸为负，torch.zeros 直接崩溃。
    status = DrawBBoxesAndMask.execute({"x": -10, "y": 0, "width": 5, "height": 5}).result
    assert status[0].shape[1:3] == (5, 1)
    zero = DrawBBoxesAndMask.execute({"x": 0, "y": 0, "width": 0, "height": 0}).result
    assert zero[0].shape[1:3] == (1, 1)


def test_smart_crop_empty_mask_falls_back_to_image_center():
    """审计 C1（F7）：空掩码质心回退分支零覆盖——掩码无前景时回退图像中心。"""
    image = torch.arange(8 * 8 * 3, dtype=torch.float64).reshape(1, 8, 8, 3) / 192
    empty = torch.zeros((1, 8, 8))
    out_image, out_mask = CropImageByMaskCentroid.execute(image, empty, "1:1", 1, 1, 0.5).result
    # 中心回退与 ratio 1:1 + scale 0.5 → 4×4 裁剪框（8*0.5）。
    assert out_image.shape[1:3] == (4, 4)
    assert out_mask.shape[1:3] == (4, 4)
    assert float(out_mask.max()) == 0.0  # 空掩码裁剪区域仍为空


def test_logo_fingerprint_changes_when_file_content_changes(tmp_path, monkeypatch):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_input_directory", lambda: str(tmp_path))
    path = tmp_path / "logo.png"
    path.write_bytes(b"first version")
    first = OverlayLogoFromFile.fingerprint_inputs("logo.png")
    path.write_bytes(b"second version")
    second = OverlayLogoFromFile.fingerprint_inputs("logo.png")
    assert first != second


def test_logo_rejects_path_outside_input(tmp_path, monkeypatch):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_input_directory", lambda: str(tmp_path))
    with pytest.raises(ValueError):
        OverlayLogoFromFile.execute(torch.ones((1, 2, 2, 3)), "../logo.png")
    with pytest.raises(ValueError, match="input"):
        OverlayLogoFromFile._logo_path("../logo.png")


@pytest.mark.parametrize("threshold,expected", [(0, False), (100, False)])
def test_similarity_threshold_equality_does_not_trigger(threshold, expected):
    status, score = CompareMaskSimilarity.execute(torch.zeros((1, 8, 8)), torch.zeros((1, 8, 8)), threshold).result
    assert status is expected and score == 100.0


def test_identical_small_masks_score_full_instead_of_eighty():    # 缺陷回归：前景面积 <10 的轮廓被 contourArea>10 过滤清空后 contour_score
    # 曾置 0，完全相同的小掩码只得 80 分并在高阈值下误报"相似度不足"。
    mask = torch.zeros((1, 8, 8))
    mask[0, 2:5, 2:5] = 1.0
    status, score = CompareMaskSimilarity.execute(mask, mask, 90.0).result
    assert status is False and score == 100.0


def test_different_small_masks_stay_distinguishable():
    small = torch.zeros((1, 8, 8))
    small[0, 2:5, 2:5] = 1.0
    shifted = torch.zeros((1, 8, 8))
    shifted[0, 5:8, 5:8] = 1.0
    status, score = CompareMaskSimilarity.execute(small, shifted, 95.0).result
    assert score < 95.0 and status is True


@pytest.mark.parametrize(
    "node,kwargs,expected_message",
    [
        (BlendImageWithAlpha, {"target_size": -1}, "超出允许范围"),
        (BlendImageWithAlpha, {"position": "elsewhere"}, "合成位置必须从已声明选项中选择"),
        (BlendImageWithAlpha, {"scale_mode": "stretch"}, "缩放模式必须从已声明选项中选择"),
        (BlendImagesWithMask, {"scale_factor": float("nan")}, "缩放比例必须是有限数值"),
        (SharpenImageEdges, {"method": "unknown"}, "锐化方法必须从已声明选项中选择"),
        (SharpenImageEdges, {"kernel_size": 4}, "kernel_size 必须为奇数"),
        (StackImageFocus, {"kernel_size": 4}, "拉普拉斯 kernel_size 必须为奇数"),
        (StackImageFocus, {"alignment": "unknown"}, "配准方式必须从已声明选项中选择"),
        (ExpandMaskDirections, {"left": -1, "right": 0, "top": 0, "bottom": 0}, "向左扩展超出允许范围"),
        (ExpandMaskDirections, {"left": 1.5, "right": 0, "top": 0, "bottom": 0}, "向左扩展必须是整数"),
        (CompareMaskSimilarity, {"threshold": 101.0}, "阈值超出允许范围"),
        (StackImagesVertically, {"num_slots": 11, "width_mode": "max"}, "读取输入槽数超出允许范围"),
        (StackImagesVertically, {"num_slots": 2, "width_mode": "unknown"}, "宽度对齐方式必须从已声明选项中选择"),
        (CropImageByMaskCentroid, {"aspect_ratio": "custom", "custom_w": 0, "custom_h": 1, "scale": 0.5}, "自定义宽比超出允许范围"),
    ],
)
def test_connected_or_api_parameter_values_are_checked_at_execution(node, kwargs, expected_message):
    """审计 T2 修复：守卫测试须用合法媒体 + 非法参数，match= 锁定被测守卫消息。

    原实现 12/14 例传 media=None，实际由 validate_parameters 的 None 守卫先报错，
    被测参数守卫零覆盖且删除后测试仍通过；现传合法张量直达被测守卫。
    """
    media_pool = {
        "background": torch.ones((1, 8, 8, 3)),
        "logo_image": torch.ones((1, 8, 8, 4)),
        "image": torch.ones((1, 8, 8, 3)),
        "image_a": torch.ones((1, 8, 8, 3)),
        "image_b": torch.ones((1, 8, 8, 3)),
        "mask": torch.ones((1, 8, 8)),
        "mask1": torch.ones((1, 8, 8)),
        "mask2": torch.ones((1, 8, 8)),
    }
    declared = {field.id for field in node.define_schema().inputs}
    media = {key: value for key, value in media_pool.items() if key in declared and key not in kwargs}
    with pytest.raises(ValueError, match=expected_message):
        node.execute(**{**media, **kwargs})
