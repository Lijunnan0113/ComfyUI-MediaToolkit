import contextlib
import io as text_io
import os
import types
from pathlib import Path

import cv2
import numpy as np
import pytest
import torch
from mediatoolkit.nodes.image.alpha_blend import BlendImageWithAlpha
from mediatoolkit.nodes.image.detail_fusion import FuseImageDetails
from mediatoolkit.nodes.image.edge_sharpen import SharpenImageEdges
from mediatoolkit.nodes.image.feature_alignment import AlignImagesByFeatures
from mediatoolkit.nodes.image.focus_stack import StackImageFocus
from mediatoolkit.nodes.image.image_max_dimension import GetImageMaxDimension
from mediatoolkit.nodes.image.image_stack import StackImagesVertically
from mediatoolkit.nodes.image.logo_overlay import OverlayLogoFromFile
from mediatoolkit.nodes.image.masked_blend import BlendImagesWithMask
from mediatoolkit.nodes.image.smart_crop import CropImageByMaskCentroid
from mediatoolkit.nodes.mask.draw_bboxes_mask import DrawBBoxesAndMask
from mediatoolkit.nodes.mask.mask_comparison import CompareMaskSimilarity
from mediatoolkit.nodes.mask.mask_contour import DrawMaskContour
from mediatoolkit.nodes.mask.mask_edge_sharpen import SharpenMaskEdges
from mediatoolkit.nodes.mask.mask_from_bbox import CreateMaskFromBBoxes

SOURCE = Path(os.environ.get("MEDIATOOLKIT_LEGACY_SOURCE", str(Path(__file__).resolve().parents[3] / "CHW")))
NUMERICAL_TOLERANCE = 0.0


def legacy(module_name, class_name):
    path = SOURCE / (module_name + ".py")
    if not path.is_file():
        pytest.skip("旧源码基线目录缺失；请设置 MEDIATOOLKIT_LEGACY_SOURCE。")
    module = types.ModuleType("legacy_" + module_name)
    module.__file__ = str(path)
    exec(compile(path.read_text(encoding="utf-8-sig"), str(path), "exec"), module.__dict__)
    return getattr(module, class_name)()


def image(height=32, width=32, batch=2):
    rng = np.random.default_rng(20261009)
    return torch.from_numpy(rng.random((batch, height, width, 3)).astype(np.float32))


def masks(height=32, width=32, batch=2):
    result = torch.zeros((batch, height, width))
    result[0, height // 4 : height * 3 // 4, width // 4 : width * 3 // 4] = 1
    if batch > 1:
        result[1] = 1
    return result


def assert_regression(new, old, arguments):
    cv2.setRNGSeed(20261009)
    with contextlib.redirect_stdout(text_io.StringIO()):
        expected = getattr(old, old.FUNCTION)(**arguments)
    cv2.setRNGSeed(20261009)
    actual = new.execute(**arguments).result
    assert len(actual) == len(expected)
    for value, reference in zip(actual, expected):
        if isinstance(reference, torch.Tensor):
            assert value.shape == reference.shape
            assert value.dtype == reference.dtype
            assert value.device == reference.device
            torch.testing.assert_close(value, reference, atol=NUMERICAL_TOLERANCE, rtol=0)
        else:
            assert value == reference


@pytest.mark.parametrize("mode", ["auto_white_bg", "full_image", "from_input"])
@pytest.mark.parametrize("strength", [0.0, 0.8, 2.0])
def test_detail_fusion_preserves_all_frequency_layers(mode, strength):
    arguments = {
        "reference": image(24, 28),
        "target": image(),
        "blend_strength": strength,
        "pyramid_levels": 4,
        "mask_source": mode,
        "mask_threshold": 240.0,
        "mask_feather": 2,
        "mask": masks(16, 16),
    }
    assert_regression(FuseImageDetails, legacy("detail_fusion_node", "DetailFusionNode"), arguments)


@pytest.mark.parametrize("reference_value", [0.0, 1.0])
def test_detail_fusion_white_background_fallback_and_empty_mask(reference_value):
    assert_regression(
        FuseImageDetails,
        legacy("detail_fusion_node", "DetailFusionNode"),
        {"reference": torch.full((2, 32, 32, 3), reference_value), "target": image(), "mask_source": "auto_white_bg"},
    )


@pytest.mark.parametrize("alignment", ["none", "ecc", "feature"])
def test_focus_stack_preserves_methods_and_output_order(alignment):
    assert_regression(
        StackImageFocus,
        legacy("focus_stack_node", "FocusStackNode"),
        {"image_a": image(), "image_b": torch.flip(image(40, 40), [2]), "alignment": alignment},
    )


@pytest.mark.parametrize("feature", ["ORB", "SIFT"])
@pytest.mark.parametrize("motion", ["homography", "affine"])
def test_feature_alignment_preserves_feature_and_motion_choices(feature, motion):
    assert_regression(
        AlignImagesByFeatures,
        legacy("ecc_align_node", "ECCAlignNode"),
        {"image_a": image(96, 96), "image_b": image(96, 96), "feature_type": feature, "motion_type": motion},
    )


def test_feature_alignment_failure_preserves_a_size():
    assert_regression(
        AlignImagesByFeatures,
        legacy("ecc_align_node", "ECCAlignNode"),
        {"image_a": torch.ones((2, 24, 28, 3)), "image_b": image()},
    )


@pytest.mark.parametrize("method", ["canny", "sobel", "laplacian", "unsharp_mask"])
@pytest.mark.parametrize("mask", [None, masks(12, 16)])
def test_edge_sharpen_methods_and_mask_resize(method, mask):
    assert_regression(
        SharpenImageEdges,
        legacy("edge_sharpen_node", "EdgeSharpenNode"),
        {"image": image(), "method": method, "strength": 1.1, "mask": mask},
    )


@pytest.mark.parametrize("rotation", [0.0, 33.0, -45.0])
@pytest.mark.parametrize("ratio", ["1:1", "16:9", "custom"])
def test_smart_crop_preserves_whole_batch_and_rotation(rotation, ratio):
    assert_regression(
        CropImageByMaskCentroid,
        legacy("smart_crop_node", "SmartCropNode"),
        {
            "image": image(32, 40),
            "mask": masks(32, 40),
            "aspect_ratio": ratio,
            "custom_w": 3,
            "custom_h": 2,
            "scale": 0.8,
            "rotation": rotation,
            "offset_x": 10,
            "offset_y": -10,
        },
    )


@pytest.mark.parametrize("mode", ["max", "min", "first"])
def test_stack_preserves_slot_order_width_and_first_frames(mode):
    assert_regression(
        StackImagesVertically,
        legacy("image_stack_node", "ImageStackNode"),
        {
            "num_slots": 4,
            "width_mode": mode,
            "image_1": image(12, 20),
            "image_3": image(16, 28),
            "image_4": image(10, 14),
            "image_5": image(),
        },
    )


@pytest.mark.parametrize(
    "arguments", [{"num_slots": 2, "width_mode": "max"}, {"num_slots": 2, "width_mode": "min", "image_2": image()}]
)
def test_stack_empty_and_single_image(arguments):
    assert_regression(StackImagesVertically, legacy("image_stack_node", "ImageStackNode"), arguments)


def test_max_dimension_preserves_first_frame_pixels():
    assert_regression(
        GetImageMaxDimension, legacy("image_max_dimension", "ImageMaxDimension"), {"image": image(20, 30)}
    )


@pytest.mark.parametrize("mode", ["fit", "fill"])
@pytest.mark.parametrize(
    "position", ["top-left", "top-right", "bottom-left", "bottom-right", "center", "top-center", "bottom-center"]
)
def test_alpha_preserves_machine_modes_positions_and_premultiplied_resize(mode, position):
    logo = torch.full((2, 8, 16, 4), 0.5)
    arguments = {
        "background": torch.full((2, 24, 32, 3), 0.2),
        "logo_image": logo,
        "scale_mode": mode,
        "position": position,
        "offset_x": -2,
        "offset_y": 3,
    }
    assert_regression(BlendImageWithAlpha, legacy("alpha_blend_node", "AlphaBlendNode"), arguments)


@pytest.mark.parametrize("opacity", [0.0, 0.5, 1.0])
def test_alpha_preserves_opacity_polarity_and_output_order(opacity):
    assert_regression(
        BlendImageWithAlpha,
        legacy("alpha_blend_node", "AlphaBlendNode"),
        {"background": image(16, 16), "logo_image": image(16, 16), "logo_mask": torch.full((2, 16, 16), opacity)},
    )


@pytest.mark.parametrize("offset", [-15, 0, 10, 100])
@pytest.mark.parametrize("scale", [0.0, 0.5, 1.5])
def test_masked_blend_preserves_offsets_default_scale_and_mask(offset, scale):
    assert_regression(
        BlendImagesWithMask,
        legacy("masked_blend_node", "MaskedBlendNode"),
        {
            "image_a": image(),
            "image_b": image(24, 20),
            "mask": masks(),
            "scale_factor": scale,
            "offset_x": offset,
            "offset_y": offset,
        },
    )


@pytest.mark.parametrize("gray", [False, True])
def test_logo_uint8_file_matches_legacy(tmp_path, monkeypatch, gray):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_input_directory", lambda: str(tmp_path))
    raw = np.full((8, 16), 128, dtype=np.uint8) if gray else np.full((8, 16, 4), 128, dtype=np.uint8)
    cv2.imwrite(str(tmp_path / "logo.png"), raw)
    assert_regression(
        OverlayLogoFromFile,
        legacy("logo_overlay_node", "LogoOverlayNode"),
        {"background": torch.full((2, 24, 32, 3), 0.2), "logo_file": "logo.png"},
    )


@pytest.mark.parametrize("threshold", [0.0, 50.0, 95.0, 100.0])
@pytest.mark.parametrize("shift", [0, 5])
def test_mask_similarity_preserves_low_score_trigger(threshold, shift):
    assert_regression(
        CompareMaskSimilarity,
        legacy("canny_comparison_node", "CannyComparisonNode"),
        {"mask1": masks(), "mask2": torch.roll(masks(24, 28), shift, dims=2), "threshold": threshold},
    )


def test_mask_similarity_both_empty_is_one_hundred():
    assert_regression(
        CompareMaskSimilarity,
        legacy("canny_comparison_node", "CannyComparisonNode"),
        {"mask1": torch.zeros((2, 16, 16)), "mask2": torch.zeros((16, 16)), "threshold": 95.0},
    )


@pytest.mark.parametrize("radius", [0, 2])
@pytest.mark.parametrize("iterations", [1, 3])
def test_mask_edge_sharpen_preserves_first_frame_threshold_and_iterations(radius, iterations):
    assert_regression(
        SharpenMaskEdges,
        legacy("mask_edge_sharpen_node", "MaskEdgeSharpenNode"),
        {"mask": masks(), "smooth_radius": radius, "iterations": iterations},
    )


@pytest.mark.parametrize("smooth", [0.0, 0.5, 2.0])
@pytest.mark.parametrize("empty", [False, True])
def test_contour_preserves_external_contours_and_empty_outputs(smooth, empty):
    assert_regression(
        DrawMaskContour,
        legacy("mask_contour_node", "MaskContourNode"),
        {"mask": masks() if not empty else torch.zeros((2, 16, 16)), "smooth_factor": smooth},
    )


@pytest.mark.parametrize("fill", [False, True])
@pytest.mark.parametrize("class_name", ["", " shoe ", "missing"])
def test_bbox_mask_preserves_batch_broadcast_filter_and_fill(fill, class_name):
    boxes = [
        {"x": -2, "y": 3, "width": 10, "height": 11, "label": "shoe"},
        {"x": 22, "y": 22, "width": 20, "height": 20, "label": "other"},
    ]
    assert_regression(
        CreateMaskFromBBoxes,
        legacy("mask_from_bbox_node", "MaskFromBBoxNode"),
        {"image": image(), "bboxes": boxes, "class_name": class_name, "fill_holes": fill},
    )


@pytest.mark.parametrize(
    "boxes", [[], {"x": 1, "y": 2, "width": 4, "height": 5}, [[{"x": 2, "y": 3, "width": 5, "height": 6}], []]]
)
@pytest.mark.parametrize("has_image", [False, True])
def test_draw_bbox_preserves_canvas_batch_mask_and_order(boxes, has_image):
    assert_regression(
        DrawBBoxesAndMask,
        legacy("draw_bboxes_mask_node", "DrawBBoxesMaskNode"),
        {"bboxes": boxes, "image": image() if has_image else None},
    )


def test_stack_preserves_existing_lanczos_range_overshoot():
    step = torch.zeros((1, 8, 8, 3))
    step[:, :, :, 0] = 0.5
    step[:, :, 4:, 1:] = 1.0
    arguments = {"num_slots": 2, "width_mode": "max", "image_1": step, "image_2": torch.zeros((1, 32, 32, 3))}
    assert_regression(StackImagesVertically, legacy("image_stack_node", "ImageStackNode"), arguments)
    output = StackImagesVertically.execute(**arguments)[0]
    assert float(output.min()) < 0 and float(output.max()) > 1
