"""SavePSD 批次编码执行顺序与首个异常传播回归（Phase 4 独立复核修正）。"""

from __future__ import annotations

import pytest
import torch
from mediatoolkit.core import psd_save as psd_save_module
from mediatoolkit.core import psd_write as psd_write_module
from mediatoolkit.nodes.psd.save_psd import SavePSD


class _FakeStream:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakePSD:
    def __init__(self, records):
        self._records = records

    def write(self, stream):
        self._records["written"].append(stream)


def _layer(name, order, *, opacity=255, mask=None, image=None, batch_index=None):
    image = torch.zeros((2, 2, 3), dtype=torch.float32) if image is None else image
    layer = {
        "__haigc_layer_uid": "uid-" + name,
        "image": image,
        "mask": mask,
        "name": name,
        "opacity": opacity,
        "blend_mode": "normal",
        "x": 0,
        "y": 0,
        "width": 2,
        "height": 2,
        "layer_order": order,
    }
    if batch_index is not None:
        layer["batch_index"] = batch_index
    return layer


def _patch_encoder(monkeypatch, encode):
    records = {"encoded": [], "groups": [], "built": [], "written": []}

    def build_nested_image(layer, min_x, min_y):
        records["encoded"].append(layer["name"])
        return encode(layer, min_x, min_y)

    def build_batch_group(name, child_layers):
        records["groups"].append((name, list(child_layers)))
        return ("group", name, list(child_layers))

    def build_psd_object(output_layers, canvas_width, canvas_height):
        records["built"].append((canvas_width, canvas_height, list(output_layers)))
        return _FakePSD(records)

    monkeypatch.setattr(psd_save_module, "build_nested_image", build_nested_image)
    monkeypatch.setattr(psd_save_module, "build_batch_group", build_batch_group)
    monkeypatch.setattr(psd_save_module, "build_psd_object", build_psd_object)
    monkeypatch.setattr(psd_save_module, "inject_raw_effects", lambda psd, layers: None)
    monkeypatch.setattr(psd_save_module, "lock_background_layer", lambda psd, bg: None)
    monkeypatch.setattr(psd_write_module, "open", lambda *args, **kwargs: _FakeStream(), raising=False)
    return records


def test_encoder_calls_ascending_order_and_reverses_encoded_children(tmp_path, monkeypatch):
    records = _patch_encoder(monkeypatch, lambda layer, min_x, min_y: ("image", layer["name"]))
    single = [_layer("A", 20, batch_index=0), _layer("B", 10, batch_index=0)]
    SavePSD.execute(["p"], [None], [None], [single], [None], [str(tmp_path / "single")])

    assert records["encoded"] == ["B", "A"]
    assert records["groups"] == []

    records["encoded"].clear()
    multi = [
        _layer("A", 20, batch_index=0),
        _layer("B", 10, batch_index=0),
        _layer("C", 30, batch_index=1),
        _layer("D", 5, batch_index=1),
    ]
    SavePSD.execute(["p"], [None], [None], [multi], [None], [str(tmp_path / "multi")])

    assert records["encoded"] == ["B", "A", "D", "C"]
    assert records["groups"] == [
        ("批次 1", [("image", "A"), ("image", "B")]),
        ("批次 2", [("image", "C"), ("image", "D")]),
    ]


def test_encoder_stops_at_first_failure_in_ascending_order(tmp_path, monkeypatch):
    calls = []

    def failing_encode(layer, min_x, min_y):
        calls.append(layer["name"])
        if layer["name"] == "A":
            raise TypeError("first-in-descending-order")
        if layer["name"] == "B":
            raise ValueError("first-in-ascending-order")
        return ("image", layer["name"])

    _patch_encoder(monkeypatch, failing_encode)
    single = [_layer("A", 20, batch_index=0), _layer("B", 10, batch_index=0)]
    with pytest.raises(ValueError, match="first-in-ascending-order"):
        SavePSD.execute(["p"], [None], [None], [single], [None], [str(tmp_path / "single")])
    assert calls == ["B"]

    calls.clear()
    multi = [
        _layer("A", 20, batch_index=0),
        _layer("B", 10, batch_index=0),
        _layer("C", 30, batch_index=1),
    ]
    with pytest.raises(ValueError, match="first-in-ascending-order"):
        SavePSD.execute(["p"], [None], [None], [multi], [None], [str(tmp_path / "multi")])
    assert calls == ["B"]


@pytest.mark.parametrize("multi_batch", [False, True])
def test_real_encoder_first_exception_mask_error(tmp_path, multi_batch):
    layers = [
        _layer("A", 20, opacity=300, batch_index=0 if multi_batch else None),
        _layer("B", 10, mask="bad", batch_index=0 if multi_batch else None),
    ]
    if multi_batch:
        layers.extend([_layer("C", 5, batch_index=1), _layer("D", 6, batch_index=1)])
    with pytest.raises(AttributeError, match="'str' object has no attribute 'cpu'"):
        SavePSD.execute(["p"], [None], [None], [layers], [None], [str(tmp_path / "out")])


@pytest.mark.parametrize("multi_batch", [False, True])
def test_real_encoder_first_exception_tensor_error(tmp_path, multi_batch):
    bfloat16_image = torch.zeros((2, 2, 3), dtype=torch.bfloat16)
    requires_grad_image = torch.zeros((2, 2, 3), dtype=torch.float32)
    requires_grad_image.requires_grad_(True)
    layers = [
        _layer("A", 20, image=bfloat16_image, batch_index=0 if multi_batch else None),
        _layer("B", 10, image=requires_grad_image, batch_index=0 if multi_batch else None),
    ]
    if multi_batch:
        layers.extend([_layer("C", 5, batch_index=1), _layer("D", 6, batch_index=1)])
    with pytest.raises(RuntimeError, match="requires grad"):
        SavePSD.execute(["p"], [None], [None], [layers], [None], [str(tmp_path / "out")])
