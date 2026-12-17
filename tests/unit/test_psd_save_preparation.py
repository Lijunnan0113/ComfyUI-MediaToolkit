"""SavePSD 保存准备函数的无 I/O 测试（层序、分组、图像/掩码配对与批次媒体切片）。"""

from __future__ import annotations

import pytest
import torch
from mediatoolkit.core import psd_save


def _layer(name, *, batch_index=None, layer_order=None, color=(0.0, 0.0, 0.0)):
    image = torch.zeros((2, 2, 3), dtype=torch.float32)
    for channel, value in enumerate(color):
        image[..., channel] = value
    layer = {
        "__haigc_layer_uid": "uid-" + name,
        "image": image,
        "mask": None,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": 0,
        "y": 0,
        "width": 2,
        "height": 2,
    }
    if batch_index is not None:
        layer["batch_index"] = batch_index
    if layer_order is not None:
        layer["layer_order"] = layer_order
    return layer


def test_prepare_layers_without_io_pairs_reversed_frames_and_flipped_masks(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("保存准备不应写入或构造编码器")

    monkeypatch.setattr(psd_save, "write_psd_file", fail)
    monkeypatch.setattr(psd_save, "build_psd_object", fail)

    red = torch.zeros((1, 2, 3), dtype=torch.float32)
    red[..., 0] = 1.0
    blue = torch.zeros((1, 2, 3), dtype=torch.float32)
    blue[..., 2] = 1.0
    frames = torch.stack([red, blue], dim=0)
    mask = torch.stack(
        [torch.full((1, 2), 0.25, dtype=torch.float32), torch.full((1, 2), 0.75, dtype=torch.float32)],
        dim=0,
    )

    layers = psd_save.prepare_layers(None, frames, mask)

    assert [layer["name"] for layer in layers] == ["图层1", "图层2"]
    assert torch.equal(layers[0]["image"], blue)
    assert torch.equal(layers[1]["image"], red)
    assert torch.equal(layers[0]["mask"], torch.full((1, 2), 0.75, dtype=torch.float32))
    assert torch.equal(layers[1]["mask"], torch.full((1, 2), 0.25, dtype=torch.float32))
    assert all(isinstance(layer["__haigc_layer_uid"], str) and layer["__haigc_layer_uid"] for layer in layers)
    assert layers[0]["__haigc_layer_uid"] != layers[1]["__haigc_layer_uid"]
    assert all("batch_index" not in layer for layer in layers)


def test_prepare_layers_fallback_names_follow_existing_layer_count():
    existing = _layer("existing")
    first = torch.zeros((1, 2, 3), dtype=torch.float32)
    second = torch.zeros((1, 2, 3), dtype=torch.float32)
    layers = psd_save.prepare_layers([existing], torch.stack([first, second], dim=0), None)
    assert [layer["name"] for layer in layers] == ["existing", "图层2", "图层3"]


def test_group_layers_and_sort_keys_before_encoding():
    a = _layer("A", batch_index=0, layer_order=20)
    b = _layer("B", batch_index=0, layer_order=10)
    c = _layer("C", batch_index=1, layer_order=30)
    d = _layer("D", batch_index=1, layer_order=5)
    plain = _layer("X")

    batch_to_layers, unbatched = psd_save.group_layers_by_batch([a, b, c, d, plain])
    assert batch_to_layers == {0: [a, b], 1: [c, d]}
    assert unbatched == [plain]
    assert psd_save.order_batch_layers(batch_to_layers[0]) == [b, a]
    assert psd_save.order_batch_layers(batch_to_layers[1]) == [d, c]

    assert psd_save.layer_sort_key({"layer_order": "12"}) == 12
    assert psd_save.layer_sort_key({"layer_order": 7.0}) == 7
    assert psd_save.layer_sort_key({"layer_order": True}) == 1
    assert psd_save.layer_sort_key({"layer_order": 7.5, "name": "图层9"}) == 9
    assert psd_save.layer_sort_key({"name": "无名"}) == 0


def test_plan_batch_media_handles_tensor_slices_and_source_assignments():
    first = torch.zeros((1, 2, 3), dtype=torch.float32)
    second = torch.ones((1, 2, 3), dtype=torch.float32)
    image = torch.stack([first, second], dim=0)
    mask = torch.full((2, 1, 2), 0.5, dtype=torch.float32)

    planned = psd_save.plan_batch_media(image, mask, 3)
    assert len(planned) == 3
    assert torch.equal(planned[0][0], first.unsqueeze(0))
    assert torch.equal(planned[0][1], mask[0].unsqueeze(0))
    assert torch.equal(planned[2][0], first.unsqueeze(0))
    assert torch.equal(planned[2][1], mask[0].unsqueeze(0))

    image_list = [first, second]
    source_plan = psd_save.plan_batch_media(image_list, None, 2)
    assert len(source_plan) == 2
    assert torch.equal(source_plan[0][0], first)
    assert torch.equal(source_plan[1][0], second)
    assert all(item[1] is None for item in source_plan)
    with pytest.raises(ValueError, match=r"图像端口.*2.*3"):
        psd_save.plan_batch_media(image_list, None, 3)

    single_plan = psd_save.plan_batch_media([first], None, 3)
    assert all(torch.equal(item[0], first) for item in single_plan)
    assert all(item[1] is None for item in single_plan)

    broadcast = psd_save.plan_batch_media(None, torch.full((1, 1, 2), 0.25), 3)
    assert all(item[0] is None for item in broadcast)
    assert all(torch.equal(item[1], torch.full((1, 1, 2), 0.25)) for item in broadcast)
    with pytest.raises(ValueError, match="遮罩端口"):
        psd_save.plan_batch_media(None, torch.zeros((1, 1, 2, 1)), 0)
