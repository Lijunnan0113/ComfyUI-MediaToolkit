"""NB-04 / NB-05 SavePSD 保存准备与可观察行为基线。"""

from __future__ import annotations

import pytest
import torch
from mediatoolkit.core.psd_layers import LAYER_BATCHES_KEY
from mediatoolkit.nodes.psd import save_psd as save_module
from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
from mediatoolkit.nodes.psd.save_psd import SavePSD, _merge_layer_sources


class _FakeStream:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakePSD:
    def __init__(self, record):
        self._record = record

    def write(self, stream):
        self._record["written"].append(stream)


def _records():
    return {"nested": [], "compiled": [], "written": [], "opened": [], "preview": []}


def _patch_pipeline(monkeypatch, records):
    def nested(layer, min_x, min_y):
        records["nested"].append(layer)
        return ("nested", layer["name"])

    def build_psd_object(output_layers, width, height):
        records["compiled"].append((width, height, output_layers))
        return _FakePSD(records)

    def fake_open(*args, **kwargs):
        records["opened"].append(args[0])
        return _FakeStream()

    monkeypatch.setattr(save_module, "build_nested_image", nested)
    monkeypatch.setattr(save_module, "build_psd_object", build_psd_object)
    monkeypatch.setattr(save_module, "inject_raw_effects", lambda psd, layers: None)
    monkeypatch.setattr(save_module, "lock_background_layer", lambda psd, bg: None)
    monkeypatch.setattr(save_module, "render_preview", lambda *a, **k: records["preview"].append("render"))
    monkeypatch.setattr(save_module, "save_preview_png", lambda *a, **k: records["preview"].append("png"))
    monkeypatch.setattr(save_module, "open", fake_open, raising=False)
    return records


def _layer(name="图层1", value=0.25, x=0, y=0, width=2, height=2, uid=None, **extra):
    record = {
        "__haigc_layer_uid": uid or ("uid-" + name),
        "image": torch.full((height, width, 3), float(value)),
        "mask": None,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }
    record.update(extra)
    return record


# ── NB-04 保存准备 ────────────────────────────────────────────────────


def test_host_list_and_tensor_batch_keep_baseline_inputs(tmp_path, monkeypatch):
    records = _patch_pipeline(monkeypatch, _records())
    a = torch.full((1, 2, 2, 3), 0.25)
    b = torch.full((1, 2, 2, 3), 0.75)

    SavePSD.execute("p", [a, b], None, None, None, str(tmp_path / "list"))
    assert [(layer["name"], float(layer["image"].mean())) for layer in records["nested"]] == [("图层1", 0.25)]

    records["nested"].clear()
    SavePSD.execute("p", [torch.cat([a, b], dim=0)], None, None, None, str(tmp_path / "batch"))
    assert [(layer["name"], float(layer["image"].mean())) for layer in records["nested"]] == [
        ("图层1", 0.75),
        ("图层2", 0.25),
    ]


def test_single_layer_flat_list_after_host_wrap_is_preserved(tmp_path, monkeypatch):
    records = _patch_pipeline(monkeypatch, _records())
    layer = _layer("单层", 0.5)
    SavePSD.execute("p", None, None, [[layer]], None, str(tmp_path / "single"))
    assert [item["name"] for item in records["nested"]] == ["单层"]


def test_uid_and_identity_deduplication_rules(tmp_path, monkeypatch):
    records = _patch_pipeline(monkeypatch, _records())
    first = _layer("first", 0.25, uid="same")
    duplicate_uid = _layer("second", 0.5, uid="same")
    other_uid = _layer("third", 0.25, uid="other")
    other_uid["image"] = first["image"]  # 像素相同但不同 UID 仍保留
    SavePSD.execute(
        "p", None, None, [[first, duplicate_uid, other_uid]], None, str(tmp_path / "uid")
    )
    assert [item["name"] for item in records["nested"]] == ["first", "third"]

    # 无 UID：对象身份与字段组合相同即去重；字段不同则保留
    records["nested"].clear()
    shared_image = torch.full((2, 2, 3), 0.5)

    def no_uid(name, x=0):
        item = _layer(name, 0.5, x=x)
        item.pop("__haigc_layer_uid")
        item["image"] = shared_image
        return item

    SavePSD.execute(
        "p", None, None, [[no_uid("a"), no_uid("a"), no_uid("b", x=1)]], None, str(tmp_path / "noid")
    )
    assert [item["name"] for item in records["nested"]] == ["a", "b"]


def test_merge_layer_sources_baseline():
    item0 = [_layer("a", x=5, y=7, layer_order=2), _layer("a2", x=1, y=2, layer_order=5)]
    item1 = [_layer("b", x=3, y=4, layer_order=7)]
    merged = _merge_layer_sources([item0, item1])
    assert [
        (layer["name"], layer["x"], layer["y"], layer.get("layer_order")) for layer in merged
    ] == [("a", 4, 5, 2), ("a2", 0, 0, 5), ("b", 0, 0, 10007)]

    # 无既有 layer_order 时按 batch_index 存在性补 item_idx * 10000
    c = _layer("c", x=2, y=3, batch_index=0)
    d = _layer("d", x=0, y=0, batch_index=1)
    merged_batch = _merge_layer_sources([[c], [d]])
    assert [
        (layer["name"], layer["x"], layer["y"], layer.get("layer_order"), layer.get("batch_index"))
        for layer in merged_batch
    ] == [("c", 0, 0, 0, 0), ("d", 0, 0, 10000, 1)]

    # 单层扁平列表不被再次解包
    solo = [_layer("solo")]
    assert _merge_layer_sources(solo) == solo

    # 有批次哨兵时扁平列表项被丢弃（冻结风险）
    flat = [_layer("flat", x=5, y=7)]
    sentinel = {LAYER_BATCHES_KEY: [[_layer("b0")], [_layer("b1")]]}
    mixed = _merge_layer_sources([flat, sentinel])
    assert isinstance(mixed, dict) and LAYER_BATCHES_KEY in mixed
    batches = mixed[LAYER_BATCHES_KEY]
    assert [[layer["name"] for layer in batch] for batch in batches] == [["b0"], ["b1"]]
    assert all(
        layer["layer_order"] == 10000 and layer["x"] == 0 and layer["y"] == 0
        for batch in batches
        for layer in batch
    )


# ── NB-05 可观察保存效果 ──────────────────────────────────────────────


def test_default_output_files_and_ui_order(tmp_path, monkeypatch):
    import folder_paths

    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))
    monkeypatch.setattr(
        folder_paths, "get_save_image_path", lambda prefix, output_dir, w=0, h=0: (str(host), prefix, 1, "", prefix)
    )
    layer = _layer("L", 0.25, width=2, height=2)
    output = SavePSD.execute("save", None, None, [[layer]], None, "")
    assert [dict(item) for item in output.ui.results] == [
        {"filename": "save_00001_.png", "subfolder": "", "type": "output"},
        {"filename": "save_00001_.psd", "subfolder": "", "type": "output"},
    ]
    assert sorted(path.name for path in host.iterdir()) == ["save_00001_.png", "save_00001_.psd"]
    from PIL import Image

    with Image.open(host / "save_00001_.png") as preview:
        assert preview.size == (2, 2)


def test_readback_grouped_layers_from_real_file(tmp_path, monkeypatch):
    import folder_paths
    from psd_tools import PSDImage

    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))
    monkeypatch.setattr(
        folder_paths, "get_save_image_path", lambda prefix, output_dir, w=0, h=0: (str(host), prefix, 1, "", prefix)
    )
    image = torch.zeros((2, 4, 3, 3), dtype=torch.float32)
    image[1] = 1.0
    layers = BuildPSDLayers.execute(image, "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    SavePSD.execute("grouped", None, None, [layers], None, "")

    psd = PSDImage.open(str(host / "grouped_00001_.psd"))
    assert (psd.width, psd.height) == (3, 8)
    top = list(psd)
    assert [layer.name.rstrip("\x00") for layer in top] == ["批次 1", "批次 2"]
    assert all(layer.is_group() and len(list(layer)) == 1 for layer in top)
    assert [tuple(child.bbox) for layer in top for child in layer] == [(0, 0, 3, 4), (0, 4, 3, 8)]
    pixels = [list(layer)[0].topil().convert("RGB").getpixel((0, 0)) for layer in top]
    assert pixels == [(0, 0, 0), (255, 255, 255)]


def test_two_batches_custom_directory_no_preview_and_ui(tmp_path, monkeypatch):
    import folder_paths

    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))
    preview_calls = []
    monkeypatch.setattr(save_module, "render_preview", lambda *a, **k: preview_calls.append("render"))
    monkeypatch.setattr(save_module, "save_preview_png", lambda *a, **k: preview_calls.append("png"))
    image = torch.zeros((2, 4, 4, 3), dtype=torch.float32)
    sentinel = BuildPSDLayers.execute(image, "单个单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    custom = tmp_path / "custom"
    output = SavePSD.execute("multi", None, None, [sentinel], None, str(custom))

    assert sorted(path.name for path in custom.iterdir()) == ["multi_1_00001_.psd", "multi_2_00001_.psd"]
    assert list(host.iterdir()) == []
    assert preview_calls == []
    assert [item["filename"] for item in output.ui.results] == ["multi_1_00001_.psd", "multi_2_00001_.psd"]
    assert all(item["type"] == "output" for item in output.ui.results)


def test_invalid_target_fails_before_encode_and_write(tmp_path, monkeypatch):
    import folder_paths

    records = _patch_pipeline(monkeypatch, _records())
    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ValueError, match="输出路径无法创建"):
        SavePSD.execute("bad", None, None, [[_layer("L")]], None, str(blocker / "child"))
    assert records["nested"] == []
    assert records["compiled"] == []
    assert records["opened"] == []
    assert records["written"] == []
    assert list(host.iterdir()) == []


def test_background_adapt_preserves_two_bounds_calls(tmp_path, monkeypatch):
    records = _patch_pipeline(monkeypatch, _records())
    monkeypatch.setattr(save_module, "build_background_layer", lambda *a, **k: ("bg-layer", None))
    calls = []
    real_bounds = save_module.compute_canvas_bounds

    def wrapped(layers, bg_config):
        before = [(layer["x"], layer["y"], layer["width"], layer["height"]) for layer in layers]
        result = real_bounds(layers, bg_config)
        after = [(layer["x"], layer["y"], layer["width"], layer["height"]) for layer in layers]
        calls.append((before, after, result))
        return result

    monkeypatch.setattr(save_module, "compute_canvas_bounds", wrapped)
    layer = _layer("L", 0.5, x=10, y=0, width=3, height=2)
    bg_config = {
        "image": torch.zeros(1, 6, 8, 3),
        "color": "#FFFFFF",
        "opacity": 100,
        "locked": False,
        "adapt_mode": "图层适应背景(居中)",
    }
    SavePSD.execute("bg", None, None, [[layer]], bg_config, str(tmp_path / "out"))
    assert calls == [
        ([(10, 0, 3, 2)], [(0, 2, 6, 4)], (0, 0, 6, 8)),
        ([(0, 2, 6, 4)], [(0, 2, 6, 4)], (0, 0, 6, 8)),
    ]
    assert records["compiled"][0][:2] == (6, 8)


def test_default_directory_multi_batches_write_preview_per_batch(tmp_path, monkeypatch):
    import folder_paths

    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))
    image = torch.zeros((2, 4, 4, 3), dtype=torch.float32)
    sentinel = BuildPSDLayers.execute(image, "单个单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    output = SavePSD.execute("multi", None, None, [sentinel], None, "")

    assert sorted(path.name for path in host.iterdir()) == [
        "multi_1_00001_.png",
        "multi_1_00001_.psd",
        "multi_2_00001_.png",
        "multi_2_00001_.psd",
    ]
    assert [dict(item) for item in output.ui.results] == [
        {"filename": "multi_1_00001_.png", "subfolder": "", "type": "output"},
        {"filename": "multi_1_00001_.psd", "subfolder": "", "type": "output"},
        {"filename": "multi_2_00001_.png", "subfolder": "", "type": "output"},
        {"filename": "multi_2_00001_.psd", "subfolder": "", "type": "output"},
    ]
