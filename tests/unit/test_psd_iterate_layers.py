"""IteratePSDLayers 认可契约与真实 LoadPSD → IteratePSDLayers 链路回归。

2026-12-16 决策：有效 JSON 数组元数据（width/height 小于图像尺寸）触发裁剪；
JSON 对象、损坏 JSON、缺失元数据不裁剪。正常 LoadPSD 直连时元数据尺寸来自
实际输出张量，不触发裁剪。两类结论分开验证。
"""

from __future__ import annotations

import json

import pytest
import torch
from mediatoolkit.nodes.psd.iterate_psd_layers import IteratePSDLayers
from mediatoolkit.nodes.psd.load_psd import LoadPSD
from mediatoolkit.nodes.psd.save_psd import SavePSD


def _layer(name, rgb, height, width, x, y):
    image = torch.zeros(height, width, 3, dtype=torch.float32)
    image[..., 0] = rgb[0]
    image[..., 1] = rgb[1]
    image[..., 2] = rgb[2]
    return {
        "__haigc_layer_uid": "uid-" + name,
        "image": image,
        "mask": None,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }


def _write_psd(directory):
    """用真实 SavePSD 写出两张不同颜色、不同尺寸、非零偏移的图层。"""
    layers = [
        _layer("红层", (1.0, 0.0, 0.0), height=2, width=3, x=1, y=2),
        _layer("绿层", (0.0, 1.0, 0.0), height=4, width=2, x=5, y=3),
    ]
    SavePSD.execute("chain", None, None, [layers], None, str(directory))
    files = sorted(path for path in directory.iterdir() if path.suffix == ".psd")
    assert len(files) == 1
    return files[0]


def _mean_rgb(tensor):
    return [float(tensor[..., channel].mean()) for channel in range(3)]


@pytest.mark.parametrize(
    "mode, expected_shapes, expected_offsets, expected_means",
    [
        (
            "完整原图层",
            [(3, 2), (2, 4)],
            [(0, 0), (4, 1)],
            [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        ),
        (
            "按PSD原位置",
            [(6, 5), (6, 5)],
            [(0, 0), (0, 0)],
            [[6 / 30, 0.0, 0.0], [0.0, 8 / 30, 0.0]],
        ),
    ],
)
def test_direct_loadpsd_iterate_chain_preserves_layers(tmp_path, mode, expected_shapes, expected_offsets, expected_means):
    psd_path = _write_psd(tmp_path)
    composite, layer_images, names, layer_info = LoadPSD.execute(str(psd_path), "", mode, -1).result
    metadata = json.loads(layer_info)
    assert len(layer_images) == 2
    assert [entry["name"].rstrip("\x00") for entry in metadata] == ["红层", "绿层"]
    assert [(entry["width"], entry["height"]) for entry in metadata] == expected_shapes
    assert [(entry["x"], entry["y"]) for entry in metadata] == expected_offsets
    # 直连时元数据尺寸等于实际输出张量尺寸
    assert [(int(tensor.shape[2]), int(tensor.shape[1])) for tensor in layer_images] == expected_shapes
    for tensor, expected in zip(layer_images, expected_means):
        assert _mean_rgb(tensor) == pytest.approx(expected, abs=1e-5)
    if mode == "按PSD原位置":
        # 非零偏移像素位置：红层在 (0..1, 0..2)，绿层在 (1..4, 4..5)
        red, green = layer_images
        assert torch.all(red[0, :2, :3, 0] == 1.0)
        assert float(red[..., 0].mean()) == pytest.approx(6 / 30)
        assert torch.all(green[0, 1:5, 4:6, 1] == 1.0)
        assert float(green[..., 1].mean()) == pytest.approx(8 / 30)
        assert float(red[..., 1].mean()) == 0.0 and float(green[..., 0].mean()) == 0.0

    iterated = IteratePSDLayers.execute(layer_images, layer_info).result[0]
    assert len(iterated) == 2
    assert [tuple(tensor.shape) for tensor in iterated] == [
        (1, tensor.shape[1], tensor.shape[2], 3) for tensor in layer_images
    ]
    assert all(torch.equal(actual, source) for actual, source in zip(iterated, layer_images))
    assert isinstance(composite, torch.Tensor) and composite.shape[0] == 1


def test_smaller_json_array_metadata_crops_multi_layers():
    base = torch.arange(1 * 10 * 10 * 3, dtype=torch.float32).reshape(1, 10, 10, 3) / 300.0
    second = torch.arange(1 * 6 * 8 * 3, dtype=torch.float32).reshape(1, 6, 8, 3) / 150.0
    images = [base, second]
    metadata = [
        {"name": "层0", "width": 4, "height": 3},
        {"name": "层1", "width": 7, "height": 5},
    ]
    result = IteratePSDLayers.execute(images, [json.dumps(metadata)]).result[0]
    assert len(result) == 2
    assert tuple(result[0].shape) == (1, 3, 4, 3)
    assert tuple(result[1].shape) == (1, 5, 7, 3)
    assert torch.equal(result[0], base[:, :3, :4, :])
    assert torch.equal(result[1], second[:, :5, :7, :])


@pytest.mark.parametrize(
    "layer_info",
    [
        json.dumps({"width": 3, "height": 4}),
        [json.dumps({"width": 3, "height": 4})],
        "{not valid json",
        ["{not valid json"],
        None,
        "",
        [None],
        [""],
    ],
)
def test_object_corrupt_and_missing_metadata_do_not_crop(layer_info):
    first = torch.full((1, 10, 10, 3), 0.25)
    second = torch.full((1, 6, 8, 3), 0.75)
    result = IteratePSDLayers.execute([first, second], layer_info).result[0]
    assert len(result) == 2
    assert tuple(result[0].shape) == (1, 10, 10, 3)
    assert tuple(result[1].shape) == (1, 6, 8, 3)
    assert torch.equal(result[0], first) and torch.equal(result[1], second)


def test_direct_chain_no_crop_while_smaller_array_metadata_crops(tmp_path):
    psd_path = _write_psd(tmp_path)
    _, layer_images, _, layer_info = LoadPSD.execute(str(psd_path), "", "完整原图层", -1).result
    metadata = json.loads(layer_info)
    # 正常直连：元数据尺寸来自实际输出张量 → 不裁剪
    direct = IteratePSDLayers.execute(layer_images, layer_info).result[0]
    assert [tuple(tensor.shape) for tensor in direct] == [tuple(tensor.shape) for tensor in layer_images]
    # 人为提供较小尺寸的数组元数据 → 触发裁剪
    smaller = [dict(entry, width=entry["width"] - 1, height=entry["height"] - 1) for entry in metadata]
    cropped = IteratePSDLayers.execute(layer_images, [json.dumps(smaller)]).result[0]
    assert [tuple(tensor.shape) for tensor in cropped] == [
        (1, tensor.shape[1] - 1, tensor.shape[2] - 1, 3) for tensor in layer_images
    ]
    assert torch.equal(cropped[0], layer_images[0][:, :-1, :-1, :])
    assert torch.equal(cropped[1], layer_images[1][:, :-1, :-1, :])
