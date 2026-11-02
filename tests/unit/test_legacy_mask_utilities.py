import os
import types
from pathlib import Path

import cv2
import numpy as np
import pytest
import torch
from mediatoolkit.nodes.image.create_rgba_from_mask import CreateRGBAFromMask
from mediatoolkit.nodes.mask.detect_white_mask_pixel import DetectWhiteMaskPixel
from mediatoolkit.nodes.workflow.optional_mask import MarkOptionalMask

LEGACY_ROOT = (
    Path(os.environ.get("MEDIATOOLKIT_LEGACY_SOURCE", str(Path(__file__).resolve().parents[3] / "CHW")))
    / "comfyui-chw_nodes"
)


def legacy_node(module_name, class_name):
    source = LEGACY_ROOT / f"{module_name}.py"
    if not source.is_file():
        pytest.skip("旧源码基线目录缺失；请设置 MEDIATOOLKIT_LEGACY_SOURCE。")
    module = types.ModuleType(f"legacy_{module_name}")
    exec(compile(source.read_text(encoding="utf-8-sig"), str(source), "exec"), module.__dict__)
    return getattr(module, class_name)()


@pytest.mark.parametrize("rank", [2, 3])
@pytest.mark.parametrize("maximum, expected", [(0.0, 2), (0.5, 2), (0.999, 2), (1.0, 1)])
def test_white_pixel_detector_preserves_threshold_and_integer_codes(rank, maximum, expected):
    mask = torch.full((2, 3) if rank == 2 else (2, 2, 3), maximum, dtype=torch.float64)
    before = mask.clone()
    actual = DetectWhiteMaskPixel.execute(mask).result
    reference = legacy_node("mask_one_detector", "MaskOneDetector").detect_one(mask)
    assert actual == reference == (expected,)
    assert type(actual[0]) is int
    torch.testing.assert_close(mask, before, rtol=0, atol=0)


def test_white_pixel_detector_checks_later_batches_without_rounding_near_one():
    mask = torch.full((2, 2, 2), 1.0 - 1e-12, dtype=torch.float64)
    assert DetectWhiteMaskPixel.execute(mask)[0] == 2
    mask[1, 1, 1] = 1
    assert DetectWhiteMaskPixel.execute(mask)[0] == 1


def test_white_pixel_detector_is_not_optional_mask_presence_detection():
    black = torch.zeros((1, 2, 2))
    assert DetectWhiteMaskPixel.execute(black).result == (2,)
    assert MarkOptionalMask.execute(black).result[1:] == ("True", 1)


@pytest.mark.parametrize("opacity", [0.0, 0.5, 1.0])
@pytest.mark.parametrize("dtype", [torch.float16, torch.bfloat16, torch.float32, torch.float64])
def test_rgba_preserves_opacity_and_unpremultiplied_rgb(opacity, dtype):
    image = torch.full((1, 2, 3, 3), 0.75, dtype=dtype, requires_grad=True)
    mask = torch.full((1, 2, 3), opacity, dtype=dtype, requires_grad=True)
    actual = CreateRGBAFromMask.execute(image, mask)[0]
    assert actual.shape == (1, 2, 3, 4)
    assert actual.dtype == torch.float32 and actual.device.type == "cpu"
    assert not actual.requires_grad
    torch.testing.assert_close(actual[..., :3], torch.full((1, 2, 3, 3), 0.75), rtol=0, atol=0)
    torch.testing.assert_close(actual[..., 3], torch.full((1, 2, 3), opacity), rtol=0, atol=0)
    assert image[0, 0, 0, 0].item() == 0.75 and mask[0, 0, 0].item() == opacity


def test_rgba_half_opacity_reproduces_and_fixes_legacy_normalization_defect():
    image = torch.full((1, 2, 3, 3), 0.25)
    mask = torch.full((1, 2, 3), 0.5)
    old = legacy_node("mask_image_extractor", "MaskImageExtractor").extract(image, mask)[0]
    actual = CreateRGBAFromMask.execute(image, mask)[0]
    torch.testing.assert_close(actual[..., :3], old[..., :3], rtol=0, atol=0)
    assert torch.all(old[..., 3] == 1)
    assert torch.all(actual[..., 3] == 0.5)


@pytest.mark.parametrize("mask_size", [(3, 4), (5, 6)])
@pytest.mark.parametrize("dtype", [torch.float32, torch.float64])
def test_rgba_valid_legacy_rgb_is_pixel_exact(mask_size, dtype):
    image = torch.linspace(0, 1, 2 * 3 * 4 * 3, dtype=dtype).reshape(2, 3, 4, 3)
    mask = torch.ones((2, *mask_size), dtype=dtype)
    mask[:, 0, 0] = 0
    reference = legacy_node("mask_image_extractor", "MaskImageExtractor").extract(image, mask)[0]
    actual = CreateRGBAFromMask.execute(image, mask)[0]
    torch.testing.assert_close(actual, reference, rtol=0, atol=0)


@pytest.mark.parametrize("dtype", [torch.float32, torch.float64])
def test_rgba_mismatched_mask_size_uses_default_opencv_linear_interpolation(dtype):
    image = torch.full((1, 5, 7, 3), 0.25, dtype=dtype)
    mask = torch.tensor([[[0.0, 0.25], [0.5, 0.75]]], dtype=dtype)
    expected = cv2.resize(mask[0].numpy(), (7, 5))
    actual = CreateRGBAFromMask.execute(image, mask)[0]
    np.testing.assert_array_equal(actual[0, ..., 3].numpy(), expected.astype(np.float32))
    assert float(actual[..., 3].max()) == 0.75


def test_rgba_uses_first_frame_first_mask_and_replaces_source_alpha():
    image = torch.zeros((2, 2, 3, 4), dtype=torch.float64)
    image[0, ..., :3] = 0.75
    image[0, ..., 3] = 0.1
    image[1] = 1
    mask = torch.stack([torch.full((2, 3), 0.5), torch.ones((2, 3))])
    actual = CreateRGBAFromMask.execute(image, mask)[0]
    torch.testing.assert_close(actual[..., :3], torch.full((1, 2, 3, 3), 0.75), rtol=0, atol=0)
    torch.testing.assert_close(actual[..., 3], torch.full((1, 2, 3), 0.5), rtol=0, atol=0)
    assert actual.shape[0] == 1
    assert DetectWhiteMaskPixel.execute(mask)[0] == 1


def test_rgba_does_not_invert_official_load_image_mask_implicitly():
    image = torch.ones((1, 1, 3, 3))
    official_mask = torch.tensor([[[1.0, 0.5, 0.0]]])
    direct = CreateRGBAFromMask.execute(image, official_mask)[0]
    inverted = CreateRGBAFromMask.execute(image, 1 - official_mask)[0]
    torch.testing.assert_close(direct[..., 3], official_mask, rtol=0, atol=0)
    torch.testing.assert_close(inverted[..., 3], 1 - official_mask, rtol=0, atol=0)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf"), -0.001, 1.001])
def test_both_nodes_reject_invalid_values_in_every_mask_batch(value):
    mask = torch.zeros((2, 2, 3), dtype=torch.float64)
    mask[1, 0, 0] = value
    with pytest.raises(ValueError, match="掩码"):
        DetectWhiteMaskPixel.execute(mask)
    with pytest.raises(ValueError, match="掩码"):
        CreateRGBAFromMask.execute(torch.zeros((1, 2, 3, 3)), mask)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf"), -0.001, 1.001])
def test_rgba_rejects_invalid_values_in_every_image_batch_and_alpha(value):
    image = torch.zeros((2, 2, 3, 4), dtype=torch.float64)
    image[1, 0, 0, 3] = value
    with pytest.raises(ValueError, match="图像"):
        CreateRGBAFromMask.execute(image, torch.ones((1, 2, 3)))


@pytest.mark.parametrize(
    "mask",
    [
        None,
        np.zeros((1, 2, 3), dtype=np.float32),
        torch.ones((1, 2, 3), dtype=torch.int64),
        torch.ones((1, 2, 3), dtype=torch.bool),
        torch.ones((1, 2, 3), dtype=torch.complex64),
        torch.ones((1, 2, 3)).to_sparse(),
        torch.empty((0, 2, 3)),
        torch.empty((1, 0, 3)),
        torch.tensor(0.5),
        torch.ones(3),
        torch.ones((1, 2, 3, 1)),
    ],
)
def test_both_nodes_reject_illegal_masks(mask):
    with pytest.raises(ValueError, match="掩码"):
        DetectWhiteMaskPixel.execute(mask)
    with pytest.raises(ValueError, match="掩码"):
        CreateRGBAFromMask.execute(torch.zeros((1, 2, 3, 3)), mask)


def test_rgba_requires_mask_batch_dimension():
    with pytest.raises(ValueError, match="掩码"):
        CreateRGBAFromMask.execute(torch.zeros((1, 2, 3, 3)), torch.ones((2, 3)))


@pytest.mark.parametrize(
    "image",
    [
        None,
        np.zeros((1, 2, 3, 3), dtype=np.float32),
        torch.ones((1, 2, 3, 3), dtype=torch.uint8),
        torch.ones((1, 2, 3, 3), dtype=torch.complex64),
        torch.ones((1, 2, 3, 3)).to_sparse(),
        torch.empty((0, 2, 3, 3)),
        torch.empty((1, 0, 3, 3)),
        torch.ones((2, 3, 3)),
        torch.ones((1, 2, 3, 1)),
        torch.ones((1, 2, 3, 2)),
        torch.ones((1, 2, 3, 5)),
        torch.ones((1, 1, 2, 3, 3)),
    ],
)
def test_rgba_rejects_illegal_image_shapes_and_types(image):
    with pytest.raises(ValueError, match="图像"):
        CreateRGBAFromMask.execute(image, torch.ones((1, 2, 3)))


@pytest.mark.parametrize(
    "node, node_id, input_names, output_name, output_type",
    [
        (DetectWhiteMaskPixel, "MediaToolkit_DetectWhiteMaskPixel", ["mask"], "result", "INT"),
        (CreateRGBAFromMask, "MediaToolkit_CreateRGBAFromMask", ["image", "mask"], "rgba_image", "IMAGE"),
    ],
)
def test_new_nodes_keep_required_inputs_output_order_and_native_sdk_contract(
    node, node_id, input_names, output_name, output_type
):
    schema = node.define_schema()
    assert schema.node_id == node_id
    assert [field.id for field in schema.inputs] == input_names
    assert all(not field.optional and field.tooltip for field in schema.inputs)
    assert len(schema.outputs) == 1
    assert schema.outputs[0].id == output_name and schema.outputs[0].io_type == output_type
    assert schema.outputs[0].tooltip and schema.description
    assert not schema.is_input_list and not schema.is_output_node
