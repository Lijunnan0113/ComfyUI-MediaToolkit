"""NB-04 / NB-05 SavePSD 保存准备与可观察行为基线。"""

from __future__ import annotations

import pytest
import torch
from mediatoolkit.core import psd_save as save_module
from mediatoolkit.core import psd_write as psd_write_module
from mediatoolkit.core.psd_layers import LAYER_BATCHES_KEY
from mediatoolkit.core.psd_save import merge_layer_sources
from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
from mediatoolkit.nodes.psd.save_psd import SavePSD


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
    monkeypatch.setattr(save_module, "inject_raw_effects", lambda *args, **kwargs: None)
    monkeypatch.setattr(save_module, "lock_background_layer", lambda psd, bg: None)
    monkeypatch.setattr(save_module, "render_preview", lambda *a, **k: records["preview"].append("render"))
    monkeypatch.setattr(save_module, "save_preview_png", lambda *a, **k: records["preview"].append("png"))
    monkeypatch.setattr(psd_write_module, "open", fake_open, raising=False)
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


def test_host_list_and_tensor_batch_preserve_all_frames(tmp_path, monkeypatch):
    records = _patch_pipeline(monkeypatch, _records())
    a = torch.full((1, 2, 2, 3), 0.25)
    b = torch.full((1, 2, 2, 3), 0.75)

    SavePSD.execute("p", [a, b], None, None, None, str(tmp_path / "list"))
    assert [(layer["name"], float(layer["image"].mean())) for layer in records["nested"]] == [
        ("图层1", 0.75),
        ("图层2", 0.25),
    ]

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
    merged = merge_layer_sources([item0, item1])
    assert [
        (layer["name"], layer["x"], layer["y"], layer.get("layer_order")) for layer in merged
    ] == [("a", 4, 5, 2), ("a2", 0, 0, 5), ("b", 0, 0, 10007)]

    # 无既有 layer_order 时按 batch_index 存在性补 item_idx * 10000
    c = _layer("c", x=2, y=3, batch_index=0)
    d = _layer("d", x=0, y=0, batch_index=1)
    merged_batch = merge_layer_sources([[c], [d]])
    assert [
        (layer["name"], layer["x"], layer["y"], layer.get("layer_order"), layer.get("batch_index"))
        for layer in merged_batch
    ] == [("c", 0, 0, 0, 0), ("d", 0, 0, 10000, 1)]

    # 单层扁平列表不被再次解包，且不原地改写输入
    solo = [_layer("solo")]
    solo_snapshot = [
        (layer["name"], layer["x"], layer["y"], layer.get("layer_order"), layer["__haigc_layer_uid"])
        for layer in solo
    ]
    assert merge_layer_sources(solo) == solo
    assert [
        (layer["name"], layer["x"], layer["y"], layer.get("layer_order"), layer["__haigc_layer_uid"])
        for layer in solo
    ] == solo_snapshot

    # 有批次哨兵时扁平列表作为公共层广播到每个批次（独立副本）
    flat = [_layer("flat", x=5, y=7)]
    sentinel = {LAYER_BATCHES_KEY: [[_layer("b0")], [_layer("b1")]]}
    mixed = merge_layer_sources([flat, sentinel])
    assert isinstance(mixed, dict) and LAYER_BATCHES_KEY in mixed
    batches = mixed[LAYER_BATCHES_KEY]
    assert [[layer["name"] for layer in batch] for batch in batches] == [
        ["flat", "b0"],
        ["flat", "b1"],
    ]
    assert batches[0][0] is not batches[1][0]
    assert [(layer["x"], layer["y"]) for batch in batches for layer in batch] == [(0, 0)] * 4
    assert [layer.get("layer_order") for layer in batches[0]] == [None, 10000]
    assert [layer.get("layer_order") for layer in batches[1]] == [None, 10000]
    assert (flat[0]["x"], flat[0]["y"]) == (5, 7)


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


# ── Phase 4 基线补强：真实文件回读与高风险行为 ─────────────────────────


def _rgb_layer(
    name,
    rgb,
    *,
    x=0,
    y=0,
    width=2,
    height=2,
    opacity=255,
    blend_mode="normal",
    batch_index=None,
    layer_order=None,
    mask=None,
    uid=None,
):
    image = torch.zeros((height, width, 3), dtype=torch.float32)
    for channel, value in enumerate(rgb):
        image[..., channel] = float(value)
    layer = {
        "__haigc_layer_uid": uid or ("uid-" + name),
        "image": image,
        "mask": mask,
        "name": name,
        "opacity": opacity,
        "blend_mode": blend_mode,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }
    if batch_index is not None:
        layer["batch_index"] = batch_index
    if layer_order is not None:
        layer["layer_order"] = layer_order
    return layer


def _save_host(prefix, *, image=None, mask=None, layers=None, bg_config=None, output_path=""):
    """以宿主 is_input_list 的 list 包装形态调用 SavePSD。"""
    return SavePSD.execute([prefix], [image], [mask], [layers], [bg_config], [output_path])


def _patch_host_output(monkeypatch, host):
    import folder_paths

    host.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))
    monkeypatch.setattr(
        folder_paths,
        "get_save_image_path",
        lambda prefix, output_dir, w=0, h=0: (str(host), prefix, 1, "", prefix),
    )


def _patch_host_output_with_counter(monkeypatch, host):
    """仅替换输出根，保留测试宿主的 get_save_image_path 计数器行为。"""
    import folder_paths

    host.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))


def _name(layer):
    return layer.name.rstrip("\x00")


def _rgba(layer):
    import numpy as np

    return np.asarray(layer.topil().convert("RGBA"))


def _psd_snapshot(path):
    from psd_tools import PSDImage

    psd = PSDImage.open(str(path))
    return (
        (psd.width, psd.height),
        [
            (_name(layer), layer.opacity, layer.blend_mode.name, tuple(layer.bbox), _rgba(layer).tobytes())
            for layer in psd
        ],
    )


def _aliased_layer_views(shared, mask_a, mask_b, *, independent=False):
    images = [shared[0].clone(), shared[1].clone()] if independent else [shared[0], shared[1]]
    masks = [mask_a.clone(), mask_b.clone()] if independent else [mask_a, mask_b]
    layers = []
    for name, x, image, mask in zip(("A", "B"), (0, 2), images, masks):
        layers.append(
            {
                "__haigc_layer_uid": "uid-" + name,
                "image": image,
                "mask": mask,
                "name": name,
                "opacity": 255,
                "blend_mode": "normal",
                "x": x,
                "y": 0,
                "width": 2,
                "height": 2,
            }
        )
    return layers


def test_image_mask_correspondence_host_list_readback(tmp_path):
    import numpy as np
    from psd_tools import PSDImage

    red = torch.zeros((2, 3, 3), dtype=torch.float32)
    red[..., 0] = 1.0
    blue = torch.zeros((2, 3, 3), dtype=torch.float32)
    blue[..., 2] = 1.0
    frames = torch.stack([red, blue], dim=0)
    mask = torch.stack(
        [torch.full((2, 3), 0.25, dtype=torch.float32), torch.full((2, 3), 0.75, dtype=torch.float32)],
        dim=0,
    )
    target = tmp_path / "mask_pair"
    output = _save_host("pair", image=frames, mask=mask, output_path=str(target))

    assert [dict(item) for item in output.ui.results] == [
        {"filename": "pair_00001_.psd", "subfolder": "", "type": "output"}
    ]
    psd = PSDImage.open(str(target / "pair_00001_.psd"))
    assert (psd.width, psd.height) == (3, 2)
    layers = list(psd)
    assert [_name(layer) for layer in layers] == ["图层1", "图层2"]
    assert all(layer.opacity == 255 for layer in layers)
    blue_expected = np.tile(np.array([0, 0, 255, 191], dtype=np.uint8), (2, 3, 1))
    red_expected = np.tile(np.array([255, 0, 0, 63], dtype=np.uint8), (2, 3, 1))
    assert np.array_equal(_rgba(layers[0]), blue_expected)
    assert np.array_equal(_rgba(layers[1]), red_expected)


def test_nonuniform_mask_pairing_from_real_file(tmp_path):
    import numpy as np
    from psd_tools import PSDImage

    red = torch.zeros((2, 2, 3), dtype=torch.float32)
    red[..., 0] = 1.0
    blue = torch.zeros((2, 2, 3), dtype=torch.float32)
    blue[..., 2] = 1.0
    frames = torch.stack([red, blue], dim=0)
    first_mask = torch.tensor([[0.0, 0.25], [0.5, 0.75]], dtype=torch.float32)
    second_mask = torch.tensor([[1.0, 0.75], [0.5, 0.25]], dtype=torch.float32)
    mask = torch.stack([first_mask, second_mask], dim=0)
    target = tmp_path / "nonuniform"
    _save_host("nu", image=frames, mask=mask, output_path=str(target))

    layers = list(PSDImage.open(str(target / "nu_00001_.psd")))
    assert [_name(layer) for layer in layers] == ["图层1", "图层2"]
    blue_expected = np.zeros((2, 2, 4), dtype=np.uint8)
    blue_expected[..., 2] = 255
    blue_expected[..., 3] = np.array([[255, 191], [127, 63]], dtype=np.uint8)
    red_expected = np.zeros((2, 2, 4), dtype=np.uint8)
    red_expected[..., 0] = 255
    red_expected[..., 3] = np.array([[0, 63], [127, 191]], dtype=np.uint8)
    assert np.array_equal(_rgba(layers[0]), blue_expected)
    assert np.array_equal(_rgba(layers[1]), red_expected)


def test_single_mask_broadcast_from_real_file(tmp_path):
    import numpy as np
    from psd_tools import PSDImage

    red = torch.zeros((2, 2, 3), dtype=torch.float32)
    red[..., 0] = 1.0
    blue = torch.zeros((2, 2, 3), dtype=torch.float32)
    blue[..., 2] = 1.0
    frames = torch.stack([red, blue], dim=0)
    mask = torch.full((1, 2, 2), 0.5, dtype=torch.float32)
    target = tmp_path / "broadcast"
    _save_host("bc", image=frames, mask=mask, output_path=str(target))

    layers = list(PSDImage.open(str(target / "bc_00001_.psd")))
    assert [_name(layer) for layer in layers] == ["图层1", "图层2"]
    blue_expected = np.tile(np.array([0, 0, 255, 127], dtype=np.uint8), (2, 2, 1))
    red_expected = np.tile(np.array([255, 0, 0, 127], dtype=np.uint8), (2, 2, 1))
    assert np.array_equal(_rgba(layers[0]), blue_expected)
    assert np.array_equal(_rgba(layers[1]), red_expected)


def test_mask_batch_shortage_falls_back_after_flip_from_real_file(tmp_path):
    import numpy as np
    from psd_tools import PSDImage

    frames = torch.zeros((3, 2, 2, 3), dtype=torch.float32)
    frames[0, ..., 0] = 1.0
    frames[1, ..., 1] = 1.0
    frames[2, ..., 2] = 1.0
    mask = torch.stack(
        [torch.full((2, 2), 0.25, dtype=torch.float32), torch.full((2, 2), 0.75, dtype=torch.float32)],
        dim=0,
    )
    target = tmp_path / "short_mask"
    _save_host("short", image=frames, mask=mask, output_path=str(target))

    layers = list(PSDImage.open(str(target / "short_00001_.psd")))
    assert [_name(layer) for layer in layers] == ["图层1", "图层2", "图层3"]
    expected = [
        np.tile(np.array([0, 0, 255, 191], dtype=np.uint8), (2, 2, 1)),
        np.tile(np.array([0, 255, 0, 63], dtype=np.uint8), (2, 2, 1)),
        np.tile(np.array([255, 0, 0, 191], dtype=np.uint8), (2, 2, 1)),
    ]
    assert all(np.array_equal(_rgba(layer), pixels) for layer, pixels in zip(layers, expected))


def test_batch_group_order_and_style_from_real_file(tmp_path):
    from psd_tools import PSDImage

    layers = [
        _rgb_layer("A", (1, 0, 0), batch_index=0, layer_order=20, opacity=128, blend_mode="正片叠底"),
        _rgb_layer("B", (0, 1, 0), batch_index=0, layer_order=10),
        _rgb_layer("C", (0, 0, 1), batch_index=1, layer_order=30),
        _rgb_layer("D", (1, 1, 0), batch_index=1, layer_order=5),
    ]
    target = tmp_path / "groups"
    _save_host("ABCD", layers=layers, output_path=str(target))

    psd = PSDImage.open(str(target / "ABCD_00001_.psd"))
    top = list(psd)
    assert [_name(layer) for layer in top] == ["批次 1", "批次 2"]
    assert all(layer.is_group() for layer in top)
    assert all(layer.visible and layer.opacity == 255 for layer in top)
    batch1, batch2 = [list(group) for group in top]
    assert [_name(layer) for layer in batch1] == ["B", "A"]
    assert [_name(layer) for layer in batch2] == ["D", "C"]
    assert [layer.topil().getpixel((0, 0)) for layer in batch1] == [
        (0, 255, 0, 255),
        (255, 0, 0, 255),
    ]
    assert [layer.topil().getpixel((0, 0)) for layer in batch2] == [
        (255, 255, 0, 255),
        (0, 0, 255, 255),
    ]
    assert batch1[1].opacity == 128
    assert batch1[1].blend_mode.name == "MULTIPLY"
    assert all(tuple(layer.bbox) == (0, 0, 2, 2) for layer in batch1 + batch2)


def test_single_batch_multiple_layers_order_from_real_file(tmp_path):
    from psd_tools import PSDImage

    layers = [
        _rgb_layer("C", (0, 0, 1), batch_index=0, layer_order=20),
        _rgb_layer("A", (1, 0, 0), batch_index=0, layer_order=30),
        _rgb_layer("B", (0, 1, 0), batch_index=0, layer_order=10),
    ]
    target = tmp_path / "single_batch"
    _save_host("single", layers=layers, output_path=str(target))

    top = list(PSDImage.open(str(target / "single_00001_.psd")))
    assert [_name(layer) for layer in top] == ["A", "C", "B"]
    assert all(not layer.is_group() for layer in top)
    assert [layer.topil().getpixel((0, 0)) for layer in top] == [
        (255, 0, 0, 255),
        (0, 0, 255, 255),
        (0, 255, 0, 255),
    ]


def test_equal_layer_order_stable_order_from_real_file(tmp_path):
    from psd_tools import PSDImage

    layers = [
        _rgb_layer("A", (1, 0, 0), batch_index=0, layer_order=10),
        _rgb_layer("B", (0, 1, 0), batch_index=0, layer_order=10),
        _rgb_layer("C", (0, 0, 1), batch_index=0, layer_order=10),
    ]
    target = tmp_path / "equal_order"
    _save_host("equal", layers=layers, output_path=str(target))

    top = list(PSDImage.open(str(target / "equal_00001_.psd")))
    assert [_name(layer) for layer in top] == ["C", "B", "A"]


def test_missing_layer_order_uses_name_number_fallback_from_real_file(tmp_path):
    from psd_tools import PSDImage

    layers = [
        _rgb_layer("无名", (0, 0, 1), batch_index=0),
        _rgb_layer("图层10", (1, 0, 0), batch_index=0),
        _rgb_layer("图层2", (0, 1, 0), batch_index=0),
    ]
    target = tmp_path / "name_fallback"
    _save_host("namefallback", layers=layers, output_path=str(target))

    top = list(PSDImage.open(str(target / "namefallback_00001_.psd")))
    assert [_name(layer) for layer in top] == ["图层10", "图层2", "无名"]
    assert [layer.topil().getpixel((0, 0)) for layer in top] == [
        (255, 0, 0, 255),
        (0, 255, 0, 255),
        (0, 0, 255, 255),
    ]


def test_mixed_batch_and_plain_layers_order_from_real_file(tmp_path):
    from psd_tools import PSDImage

    x_layer = _rgb_layer("X", (1, 0, 1))
    y_layer = _rgb_layer("Y", (0, 1, 1))
    single_target = tmp_path / "mixed_single"
    _save_host(
        "mixed1",
        layers=[
            x_layer,
            _rgb_layer("A", (1, 0, 0), batch_index=0, layer_order=20),
            y_layer,
            _rgb_layer("B", (0, 1, 0), batch_index=0, layer_order=10),
        ],
        output_path=str(single_target),
    )
    single_top = list(PSDImage.open(str(single_target / "mixed1_00001_.psd")))
    assert [_name(layer) for layer in single_top] == ["A", "B", "X", "Y"]
    assert all(not layer.is_group() for layer in single_top)

    multi_target = tmp_path / "mixed_multi"
    _save_host(
        "mixed2",
        layers=[
            x_layer,
            _rgb_layer("A", (1, 0, 0), batch_index=0, layer_order=20),
            y_layer,
            _rgb_layer("C", (0, 0, 1), batch_index=1, layer_order=30),
            _rgb_layer("B", (0, 1, 0), batch_index=0, layer_order=10),
            _rgb_layer("D", (1, 1, 0), batch_index=1, layer_order=5),
        ],
        output_path=str(multi_target),
    )
    multi_top = list(PSDImage.open(str(multi_target / "mixed2_00001_.psd")))
    assert [_name(layer) for layer in multi_top] == ["批次 1", "批次 2", "X", "Y"]
    assert [_name(layer) for layer in multi_top[0]] == ["B", "A"]
    assert [_name(layer) for layer in multi_top[1]] == ["D", "C"]
    assert [multi_top[2].topil().getpixel((0, 0)), multi_top[3].topil().getpixel((0, 0))] == [
        (255, 0, 255, 255),
        (0, 255, 255, 255),
    ]


def test_background_precedes_groups_and_layers_from_real_file(tmp_path):
    from psd_tools import PSDImage

    layers = [
        _rgb_layer("A", (1, 0, 0), batch_index=0, layer_order=20),
        _rgb_layer("B", (0, 1, 0), batch_index=0, layer_order=10),
        _rgb_layer("C", (0, 0, 1), batch_index=1, layer_order=30),
        _rgb_layer("D", (1, 1, 0), batch_index=1, layer_order=5),
    ]
    bg_config = {
        "color": "#112233",
        "opacity": 100,
        "locked": True,
        "adapt_mode": "背景适应图层(居中)",
    }
    target = tmp_path / "bg_groups"
    _save_host("bgorder", layers=layers, bg_config=bg_config, output_path=str(target))

    top = list(PSDImage.open(str(target / "bgorder_00001_.psd")))
    assert [_name(layer) for layer in top] == ["Background", "批次 1", "批次 2"]
    assert not top[0].is_group() and top[1].is_group() and top[2].is_group()
    assert top[0].topil().getpixel((0, 0)) == (17, 34, 51, 255)
    assert [_name(layer) for layer in top[1]] == ["B", "A"]
    assert [_name(layer) for layer in top[2]] == ["D", "C"]


def test_background_adaptation_coordinate_readback_and_input_isolation(tmp_path):
    from psd_tools import PSDImage

    layer = _rgb_layer("L", (1, 0, 0), x=10, y=0, width=3, height=2)
    original_image = layer["image"].clone()
    bg_config = {
        "image": torch.zeros(1, 6, 8, 3, dtype=torch.float32),
        "color": "#ffffff",
        "opacity": 100,
        "locked": False,
        "adapt_mode": "图层适应背景(居中)",
    }
    target = tmp_path / "adapt"
    _save_host("adapt", layers=[layer], bg_config=bg_config, output_path=str(target))

    psd = PSDImage.open(str(target / "adapt_00001_.psd"))
    assert (psd.width, psd.height) == (6, 8)
    background, foreground = list(psd)
    assert [_name(background), _name(foreground)] == ["Background", "L"]
    assert tuple(background.bbox) == (0, 0, 8, 6)
    assert background.topil().getpixel((0, 0)) == (0, 0, 0, 255)
    assert tuple(foreground.bbox) == (0, 2, 6, 6)
    assert foreground.topil().size == (6, 4)
    assert foreground.topil().getpixel((0, 0)) == (255, 0, 0, 255)
    assert (layer["x"], layer["y"], layer["width"], layer["height"]) == (10, 0, 3, 2)
    assert torch.equal(layer["image"], original_image)


def test_default_preview_pixels_follow_mask_and_background(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image

    host = tmp_path / "host"
    _patch_host_output(monkeypatch, host)
    layer = _rgb_layer("L", (1, 0, 0), width=2, height=2, mask=torch.tensor([[0.0, 0.5], [1.0, 0.0]]))
    bg_config = {
        "color": "#000000",
        "opacity": 100,
        "locked": False,
        "adapt_mode": "背景适应图层(居中)",
    }
    output = _save_host("pixels", layers=[layer], bg_config=bg_config, output_path="")

    assert [dict(item) for item in output.ui.results] == [
        {"filename": "pixels_00001_.png", "subfolder": "", "type": "output"},
        {"filename": "pixels_00001_.psd", "subfolder": "", "type": "output"},
    ]
    preview = np.asarray(Image.open(host / "pixels_00001_.png"))
    expected = np.array(
        [
            [[0, 0, 0, 255], [127, 0, 0, 255]],
            [[255, 0, 0, 255], [0, 0, 0, 255]],
        ],
        dtype=np.uint8,
    )
    assert np.array_equal(preview, expected)


def test_multi_batch_counter_uses_existing_prefix_files(tmp_path):
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "multi_1_00002_.psd").write_bytes(b"old")
    (custom / "multi_2_00001_.png").write_bytes(b"old")
    image = torch.zeros((2, 4, 4, 3), dtype=torch.float32)
    sentinel = BuildPSDLayers.execute(image, "单个单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    output = _save_host("multi", layers=sentinel, output_path=str(custom))

    assert sorted(path.name for path in custom.iterdir()) == [
        "multi_1_00002_.psd",
        "multi_1_00003_.psd",
        "multi_2_00001_.png",
        "multi_2_00002_.psd",
    ]
    assert [dict(item) for item in output.ui.results] == [
        {"filename": "multi_1_00003_.psd", "subfolder": "", "type": "output"},
        {"filename": "multi_2_00002_.psd", "subfolder": "", "type": "output"},
    ]


def test_multi_source_merge_end_to_end_broadcasts_plain_items(tmp_path, monkeypatch):
    records = _patch_pipeline(monkeypatch, _records())
    flat = _layer("flat", 0.25, x=5, y=7)
    batch0 = _layer("b0", 0.25, layer_order=5)
    batch1 = _layer("b1", 0.5)
    sentinel = {LAYER_BATCHES_KEY: [[batch0], [batch1]]}
    target = tmp_path / "merged"
    output = SavePSD.execute(["mix"], [None], [None], [[flat, sentinel]], [None], [str(target)])

    assert [item["name"] for item in records["nested"]] == ["flat", "b0", "flat", "b1"]
    assert [item.get("layer_order") for item in records["nested"]] == [None, 10005, None, 10000]
    assert [dict(item) for item in output.ui.results] == [
        {"filename": "mix_1_00001_.psd", "subfolder": "", "type": "output"},
        {"filename": "mix_2_00001_.psd", "subfolder": "", "type": "output"},
    ]
    assert (flat["x"], flat["y"]) == (5, 7)


def test_write_failure_propagates_and_keeps_partial_psd(tmp_path, monkeypatch):
    class _PartialWriter:
        def write(self, stream):
            stream.write(b"partial")
            raise RuntimeError("disk full")

    monkeypatch.setattr(save_module, "build_psd_object", lambda *args, **kwargs: _PartialWriter())
    target = tmp_path / "partial"
    with pytest.raises(RuntimeError, match="disk full"):
        _save_host("fail", layers=[_layer("L")], output_path=str(target))
    assert [path.name for path in target.iterdir()] == ["fail_00001_.psd"]
    assert (target / "fail_00001_.psd").read_bytes() == b"partial"


def test_preview_failure_after_psd_write_keeps_psd(tmp_path, monkeypatch):
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output(monkeypatch, host)

    def fail_preview(*args, **kwargs):
        raise RuntimeError("preview failed")

    monkeypatch.setattr(save_module, "render_preview", fail_preview)
    with pytest.raises(RuntimeError, match="preview failed"):
        _save_host("prev", layers=[_layer("L")], output_path="")
    assert sorted(path.name for path in host.iterdir()) == ["prev_00001_.psd"]
    psd = PSDImage.open(str(host / "prev_00001_.psd"))
    assert [_name(layer) for layer in psd] == ["L"]


def test_multi_batch_failure_keeps_earlier_batch_files(tmp_path, monkeypatch):
    calls = []

    class _Writer:
        def __init__(self, payload):
            self.payload = payload

        def write(self, stream):
            stream.write(self.payload)
            if self.payload == b"second":
                raise RuntimeError("second batch failed")

    def fake_build(*args, **kwargs):
        payload = b"first" if not calls else b"second"
        calls.append(payload)
        return _Writer(payload)

    monkeypatch.setattr(save_module, "build_psd_object", fake_build)
    sentinel = {LAYER_BATCHES_KEY: [[_layer("b0")], [_layer("b1")]]}
    target = tmp_path / "multi_fail"
    with pytest.raises(RuntimeError, match="second batch failed"):
        _save_host("mf", layers=sentinel, output_path=str(target))
    assert sorted(path.name for path in target.iterdir()) == ["mf_1_00001_.psd", "mf_2_00001_.psd"]
    assert (target / "mf_1_00001_.psd").read_bytes() == b"first"
    assert (target / "mf_2_00001_.psd").read_bytes() == b"second"


def test_preview_keeps_shared_rgba_background_unchanged_across_runs(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    bg_image = torch.zeros((1, 4, 4, 4), dtype=torch.float32)
    bg_image[..., 0] = 1.0
    bg_image[..., 3] = 1.0
    snapshot = bg_image.clone()
    consumer_view = bg_image[..., 3]
    consumer_snapshot = consumer_view.clone()
    bg_config = {
        "image": bg_image,
        "color": "#000000",
        "opacity": 50,
        "locked": False,
        "adapt_mode": "图层适应背景(居中)",
    }
    custom = tmp_path / "custom"

    for expected_name in ("repeat_00001_", "repeat_00002_"):
        output = _save_host("repeat", bg_config=bg_config, output_path="")
        assert torch.equal(bg_image, snapshot)
        assert torch.equal(consumer_view, consumer_snapshot)
        assert [dict(item) for item in output.ui.results] == [
            {"filename": f"{expected_name}.png", "subfolder": "", "type": "output"},
            {"filename": f"{expected_name}.psd", "subfolder": "", "type": "output"},
        ]

    custom_output = _save_host("custom", bg_config=bg_config, output_path=str(custom))
    assert torch.equal(bg_image, snapshot)
    assert torch.equal(consumer_view, consumer_snapshot)
    assert [dict(item) for item in custom_output.ui.results] == [
        {"filename": "custom_00001_.psd", "subfolder": "", "type": "output"}
    ]
    assert sorted(path.name for path in host.iterdir()) == [
        "repeat_00001_.png",
        "repeat_00001_.psd",
        "repeat_00002_.png",
        "repeat_00002_.psd",
    ]
    assert sorted(path.name for path in custom.iterdir()) == ["custom_00001_.psd"]

    expected_png = np.tile(np.array([255, 0, 0, 127], dtype=np.uint8), (4, 4, 1))
    for name in ("repeat_00001_.png", "repeat_00002_.png"):
        assert np.array_equal(np.asarray(Image.open(host / name)), expected_png)
    expected_psd_pixels = np.tile(np.array([255, 0, 0, 255], dtype=np.uint8), (4, 4, 1))
    for path in (host / "repeat_00001_.psd", host / "repeat_00002_.psd", custom / "custom_00001_.psd"):
        psd = PSDImage.open(str(path))
        layers = list(psd)
        assert [_name(layer) for layer in layers] == ["Background"]
        assert layers[0].opacity == 127
        assert tuple(layers[0].bbox) == (0, 0, 4, 4)
        assert np.array_equal(_rgba(layers[0]), expected_psd_pixels)
    assert (
        _psd_snapshot(host / "repeat_00001_.psd")
        == _psd_snapshot(host / "repeat_00002_.psd")
        == _psd_snapshot(custom / "custom_00001_.psd")
    )


def test_preview_keeps_shared_rgba_layer_image_and_mask_unchanged_across_runs(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    image = torch.ones((2, 2, 4), dtype=torch.float32)
    mask = torch.full((2, 2), 0.5, dtype=torch.float32)
    image_snapshot = image.clone()
    mask_snapshot = mask.clone()
    alpha_view = image[..., 3]
    alpha_snapshot = alpha_view.clone()
    layer = {
        "__haigc_layer_uid": "uid-layer",
        "image": image,
        "mask": mask,
        "name": "L",
        "opacity": 255,
        "blend_mode": "normal",
        "x": 0,
        "y": 0,
        "width": 2,
        "height": 2,
    }

    for expected_name in ("layer_00001_", "layer_00002_"):
        output = _save_host("layer", layers=[layer], output_path="")
        assert torch.equal(image, image_snapshot)
        assert torch.equal(mask, mask_snapshot)
        assert torch.equal(alpha_view, alpha_snapshot)
        assert [dict(item) for item in output.ui.results] == [
            {"filename": f"{expected_name}.png", "subfolder": "", "type": "output"},
            {"filename": f"{expected_name}.psd", "subfolder": "", "type": "output"},
        ]

    expected_png = np.tile(np.array([255, 255, 255, 127], dtype=np.uint8), (2, 2, 1))
    for name in ("layer_00001_.png", "layer_00002_.png"):
        assert np.array_equal(np.asarray(Image.open(host / name)), expected_png)
    for path in (host / "layer_00001_.psd", host / "layer_00002_.psd"):
        psd = PSDImage.open(str(path))
        layers = list(psd)
        assert [_name(layer) for layer in layers] == ["L"]
        assert layers[0].opacity == 255
        assert np.array_equal(_rgba(layers[0]), expected_png)
    assert _psd_snapshot(host / "layer_00001_.psd") == _psd_snapshot(host / "layer_00002_.psd")


def test_preview_multiplies_original_alpha_while_psd_replaces_it_with_mask(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    image = torch.ones((2, 2, 4), dtype=torch.float32)
    image[..., 3] = 0.5
    mask = torch.full((2, 2), 0.5, dtype=torch.float32)
    image_snapshot = image.clone()
    mask_snapshot = mask.clone()
    layer = {
        "__haigc_layer_uid": "uid-alpha",
        "image": image,
        "mask": mask,
        "name": "Alpha",
        "opacity": 255,
        "blend_mode": "normal",
        "x": 0,
        "y": 0,
        "width": 2,
        "height": 2,
    }

    for expected_name in ("alpha_00001_", "alpha_00002_"):
        output = _save_host("alpha", layers=[layer], output_path="")
        assert torch.equal(image, image_snapshot)
        assert torch.equal(mask, mask_snapshot)
        assert [dict(item) for item in output.ui.results] == [
            {"filename": f"{expected_name}.png", "subfolder": "", "type": "output"},
            {"filename": f"{expected_name}.psd", "subfolder": "", "type": "output"},
        ]

    expected_png = np.tile(np.array([255, 255, 255, 63], dtype=np.uint8), (2, 2, 1))
    expected_psd = np.tile(np.array([255, 255, 255, 127], dtype=np.uint8), (2, 2, 1))
    for name in ("alpha_00001_.png", "alpha_00002_.png"):
        assert np.array_equal(np.asarray(Image.open(host / name)), expected_png)
    for path in (host / "alpha_00001_.psd", host / "alpha_00002_.psd"):
        psd = PSDImage.open(str(path))
        layers = list(psd)
        assert [_name(layer) for layer in layers] == ["Alpha"]
        assert layers[0].opacity == 255
        assert np.array_equal(_rgba(layers[0]), expected_psd)
    assert _psd_snapshot(host / "alpha_00001_.psd") == _psd_snapshot(host / "alpha_00002_.psd")


def test_preview_nonuniform_mask_leaves_image_mask_and_repeated_pixels_stable(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    image = torch.ones((2, 2, 4), dtype=torch.float32)
    mask = torch.tensor([[0.0, 0.25], [0.5, 1.0]], dtype=torch.float32)
    image_snapshot = image.clone()
    mask_snapshot = mask.clone()
    layer = {
        "__haigc_layer_uid": "uid-nu",
        "image": image,
        "mask": mask,
        "name": "NU",
        "opacity": 255,
        "blend_mode": "normal",
        "x": 0,
        "y": 0,
        "width": 2,
        "height": 2,
    }

    for expected_name in ("nonuniform_00001_", "nonuniform_00002_"):
        output = _save_host("nonuniform", layers=[layer], output_path="")
        assert torch.equal(image, image_snapshot)
        assert torch.equal(mask, mask_snapshot)
        assert [dict(item) for item in output.ui.results] == [
            {"filename": f"{expected_name}.png", "subfolder": "", "type": "output"},
            {"filename": f"{expected_name}.psd", "subfolder": "", "type": "output"},
        ]

    expected_png = np.array(
        [
            [[0, 0, 0, 0], [255, 255, 255, 63]],
            [[255, 255, 255, 127], [255, 255, 255, 255]],
        ],
        dtype=np.uint8,
    )
    expected_psd = np.array(
        [
            [[255, 255, 255, 0], [255, 255, 255, 63]],
            [[255, 255, 255, 127], [255, 255, 255, 255]],
        ],
        dtype=np.uint8,
    )
    for name in ("nonuniform_00001_.png", "nonuniform_00002_.png"):
        assert np.array_equal(np.asarray(Image.open(host / name)), expected_png)
    for path in (host / "nonuniform_00001_.psd", host / "nonuniform_00002_.psd"):
        psd = PSDImage.open(str(path))
        layers = list(psd)
        assert [_name(layer) for layer in layers] == ["NU"]
        assert np.array_equal(_rgba(layers[0]), expected_psd)
    assert _psd_snapshot(host / "nonuniform_00001_.psd") == _psd_snapshot(host / "nonuniform_00002_.psd")


@pytest.fixture(params=["separate", "overlap"])
def shared_rgba_views(request):
    import numpy as np

    shared = torch.ones((2, 2, 2, 4), dtype=torch.float32)
    if request.param == "overlap":
        # 两个独立图层引用同一帧的像素，各自的掩码只应影响自己的预览区域。
        shared = shared[:1].expand_as(shared)
    assert np.shares_memory(shared[0].numpy(), shared[1].numpy()) == (request.param == "overlap")
    return shared


def test_aliased_layer_views_match_independent_control_and_remain_unchanged(tmp_path, monkeypatch, shared_rgba_views):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    shared = shared_rgba_views
    mask_a = torch.tensor([[0.25, 0.5], [0.75, 1.0]], dtype=torch.float32)
    mask_b = torch.tensor([[1.0, 0.5], [0.25, 0.75]], dtype=torch.float32)
    shared_snapshot = shared.clone()
    mask_a_snapshot = mask_a.clone()
    mask_b_snapshot = mask_b.clone()
    consumer_view = shared[1]
    consumer_snapshot = consumer_view.clone()
    layers = _aliased_layer_views(shared, mask_a, mask_b)

    for _ in range(2):
        _save_host("alias", layers=layers, output_path="")
        assert torch.equal(shared, shared_snapshot)
        assert torch.equal(mask_a, mask_a_snapshot)
        assert torch.equal(mask_b, mask_b_snapshot)
        assert torch.equal(consumer_view, consumer_snapshot)

    control_layers = _aliased_layer_views(
        shared_snapshot, mask_a_snapshot, mask_b_snapshot, independent=True
    )
    _save_host("control", layers=control_layers, output_path="")
    assert torch.equal(shared, shared_snapshot)
    assert torch.equal(mask_a, mask_a_snapshot)
    assert torch.equal(mask_b, mask_b_snapshot)
    assert torch.equal(consumer_view, consumer_snapshot)

    expected_png = np.array(
        [
            [[255, 255, 255, 63], [255, 255, 255, 127], [255, 255, 255, 255], [255, 255, 255, 127]],
            [[255, 255, 255, 191], [255, 255, 255, 255], [255, 255, 255, 63], [255, 255, 255, 191]],
        ],
        dtype=np.uint8,
    )
    normal_png = np.asarray(Image.open(host / "alias_00001_.png"))
    control_png = np.asarray(Image.open(host / "control_00001_.png"))
    assert np.array_equal(normal_png, expected_png)
    assert np.array_equal(np.asarray(Image.open(host / "alias_00002_.png")), expected_png)
    assert np.array_equal(control_png, expected_png)
    assert np.array_equal(normal_png, control_png)

    expected_psd = {
        "A": np.array(
            [
                [[255, 255, 255, 63], [255, 255, 255, 127]],
                [[255, 255, 255, 191], [255, 255, 255, 255]],
            ],
            dtype=np.uint8,
        ),
        "B": np.array(
            [
                [[255, 255, 255, 255], [255, 255, 255, 127]],
                [[255, 255, 255, 63], [255, 255, 255, 191]],
            ],
            dtype=np.uint8,
        ),
    }
    psd = PSDImage.open(str(host / "alias_00001_.psd"))
    layers_by_name = {_name(layer): layer for layer in psd}
    assert [_name(layer) for layer in psd] == ["A", "B"]
    assert tuple(layers_by_name["A"].bbox) == (0, 0, 2, 2)
    assert tuple(layers_by_name["B"].bbox) == (2, 0, 4, 2)
    for name in ("A", "B"):
        assert np.array_equal(_rgba(layers_by_name[name]), expected_psd[name])
    assert (
        _psd_snapshot(host / "alias_00001_.psd")
        == _psd_snapshot(host / "alias_00002_.psd")
        == _psd_snapshot(host / "control_00001_.psd")
    )


def test_aliased_layer_preview_failure_propagates_and_preserves_inputs_and_psd(tmp_path, monkeypatch, shared_rgba_views):
    import numpy as np
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    shared = shared_rgba_views
    mask_a = torch.tensor([[0.25, 0.5], [0.75, 1.0]], dtype=torch.float32)
    mask_b = torch.tensor([[1.0, 0.5], [0.25, 0.75]], dtype=torch.float32)
    shared_snapshot = shared.clone()
    mask_a_snapshot = mask_a.clone()
    mask_b_snapshot = mask_b.clone()
    consumer_view = shared[1]
    consumer_snapshot = consumer_view.clone()
    layers = _aliased_layer_views(shared, mask_a, mask_b)

    error = OSError("模拟 PNG 写入失败")
    png_calls = []

    def fail_png(*args, **kwargs):
        png_calls.append(1)
        raise error

    monkeypatch.setattr(save_module, "save_preview_png", fail_png)
    with pytest.raises(OSError) as excinfo:
        _save_host("aliasfail", layers=layers, output_path="")
    assert excinfo.value is error
    assert png_calls == [1]
    assert torch.equal(shared, shared_snapshot)
    assert torch.equal(mask_a, mask_a_snapshot)
    assert torch.equal(mask_b, mask_b_snapshot)
    assert torch.equal(consumer_view, consumer_snapshot)
    assert [path.name for path in host.iterdir()] == ["aliasfail_00001_.psd"]

    expected_psd = {
        "A": np.array(
            [
                [[255, 255, 255, 63], [255, 255, 255, 127]],
                [[255, 255, 255, 191], [255, 255, 255, 255]],
            ],
            dtype=np.uint8,
        ),
        "B": np.array(
            [
                [[255, 255, 255, 255], [255, 255, 255, 127]],
                [[255, 255, 255, 63], [255, 255, 255, 191]],
            ],
            dtype=np.uint8,
        ),
    }
    psd = PSDImage.open(str(host / "aliasfail_00001_.psd"))
    layers_by_name = {_name(layer): layer for layer in psd}
    assert [_name(layer) for layer in psd] == ["A", "B"]
    for name in ("A", "B"):
        assert np.array_equal(_rgba(layers_by_name[name]), expected_psd[name])


def test_preview_through_image_port_keeps_shared_rgba_batch_and_masks_unchanged(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    frames = torch.ones((2, 2, 2, 4), dtype=torch.float32)
    masks = torch.stack(
        [torch.full((2, 2), 0.25, dtype=torch.float32), torch.full((2, 2), 0.75, dtype=torch.float32)],
        dim=0,
    )
    frames_snapshot = frames.clone()
    masks_snapshot = masks.clone()
    frame_view = frames[1]
    frame_view_snapshot = frame_view.clone()

    for expected_name in ("port_00001_", "port_00002_"):
        output = _save_host("port", image=frames, mask=masks, output_path="")
        assert torch.equal(frames, frames_snapshot)
        assert torch.equal(masks, masks_snapshot)
        assert torch.equal(frame_view, frame_view_snapshot)
        assert [dict(item) for item in output.ui.results] == [
            {"filename": f"{expected_name}.png", "subfolder": "", "type": "output"},
            {"filename": f"{expected_name}.psd", "subfolder": "", "type": "output"},
        ]

    expected_png = np.tile(np.array([255, 255, 255, 207], dtype=np.uint8), (2, 2, 1))
    for name in ("port_00001_.png", "port_00002_.png"):
        assert np.array_equal(np.asarray(Image.open(host / name)), expected_png)
    for path in (host / "port_00001_.psd", host / "port_00002_.psd"):
        psd = PSDImage.open(str(path))
        layers = list(psd)
        assert [_name(layer) for layer in layers] == ["图层1", "图层2"]
        for layer, alpha in zip(layers, (191, 63)):
            expected = np.tile(np.array([255, 255, 255, alpha], dtype=np.uint8), (2, 2, 1))
            assert np.array_equal(_rgba(layer), expected)
    assert _psd_snapshot(host / "port_00001_.psd") == _psd_snapshot(host / "port_00002_.psd")


def test_preview_without_mask_or_opacity_scaling_leaves_rgba_input_unchanged(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from psd_tools import PSDImage

    host = tmp_path / "host"
    _patch_host_output_with_counter(monkeypatch, host)
    image = torch.ones((2, 2, 4), dtype=torch.float32)
    image[..., 3] = 0.5
    image_snapshot = image.clone()
    layer = {
        "__haigc_layer_uid": "uid-nomask",
        "image": image,
        "mask": None,
        "name": "NoMask",
        "opacity": 255,
        "blend_mode": "normal",
        "x": 0,
        "y": 0,
        "width": 2,
        "height": 2,
    }

    for expected_name in ("nomask_00001_", "nomask_00002_"):
        output = _save_host("nomask", layers=[layer], output_path="")
        assert torch.equal(image, image_snapshot)
        assert [dict(item) for item in output.ui.results] == [
            {"filename": f"{expected_name}.png", "subfolder": "", "type": "output"},
            {"filename": f"{expected_name}.psd", "subfolder": "", "type": "output"},
        ]

    expected_png = np.tile(np.array([255, 255, 255, 127], dtype=np.uint8), (2, 2, 1))
    for name in ("nomask_00001_.png", "nomask_00002_.png"):
        assert np.array_equal(np.asarray(Image.open(host / name)), expected_png)
    for path in (host / "nomask_00001_.psd", host / "nomask_00002_.psd"):
        psd = PSDImage.open(str(path))
        layers = list(psd)
        assert [_name(layer) for layer in layers] == ["NoMask"]
        assert layers[0].opacity == 255
        assert np.array_equal(_rgba(layers[0]), expected_png)
    assert _psd_snapshot(host / "nomask_00001_.psd") == _psd_snapshot(host / "nomask_00002_.psd")


def test_preview_rgba_views_are_read_only_and_copied_only_when_scaled():
    import numpy as np

    class TrackingArray(np.ndarray):
        copy_calls = 0

        def copy(self, order="C"):
            type(self).copy_calls += 1
            return super().copy(order).view(type(self))

    class ReadOnlyTensor:
        def __init__(self, tensor):
            self.array = tensor.cpu().numpy().view(TrackingArray)
            self.array.flags.writeable = False

        def cpu(self):
            return self

        def numpy(self):
            return self.array

    def render_copies(layers=(), bg_config=None, bg_tensor=None):
        TrackingArray.copy_calls = 0
        preview = psd_write_module.render_preview(
            list(layers), bg_config, bg_tensor, 2, 2, 0, 0
        )
        return preview, TrackingArray.copy_calls

    bg_batch = torch.zeros((1, 2, 2, 4), dtype=torch.float32)
    bg_batch[..., 0] = 1.0
    bg_batch[..., 3] = 1.0
    bg_snapshot = bg_batch.clone()
    preview, copies = render_copies(
        bg_config={"image": bg_batch, "opacity": 100, "adapt_mode": "无"},
        bg_tensor=ReadOnlyTensor(bg_batch[0]),
    )
    assert copies == 0
    assert np.array_equal(preview, np.tile(np.array([255, 0, 0, 255], dtype=np.uint8), (2, 2, 1)))
    assert torch.equal(bg_batch, bg_snapshot)

    preview, copies = render_copies(
        bg_config={"image": bg_batch, "opacity": 50, "adapt_mode": "无"},
        bg_tensor=ReadOnlyTensor(bg_batch[0]),
    )
    assert copies == 1
    assert np.array_equal(preview, np.tile(np.array([255, 0, 0, 127], dtype=np.uint8), (2, 2, 1)))
    assert torch.equal(bg_batch, bg_snapshot)

    image = torch.ones((2, 2, 4), dtype=torch.float32)
    image_snapshot = image.clone()
    mask = torch.full((2, 2), 0.5, dtype=torch.float32)
    mask_snapshot = mask.clone()

    def make_layer(mask_tensor=None):
        return {
            "__haigc_layer_uid": "uid-readonly",
            "image": ReadOnlyTensor(image),
            "mask": None if mask_tensor is None else ReadOnlyTensor(mask_tensor),
            "name": "RO",
            "opacity": 255,
            "blend_mode": "normal",
            "x": 0,
            "y": 0,
            "width": 2,
            "height": 2,
        }

    preview, copies = render_copies(layers=[make_layer()])
    assert copies == 0
    assert np.array_equal(preview, np.tile(np.array([255, 255, 255, 255], dtype=np.uint8), (2, 2, 1)))
    assert torch.equal(image, image_snapshot)

    preview, copies = render_copies(layers=[make_layer(mask)])
    assert copies == 1
    assert np.array_equal(preview, np.tile(np.array([255, 255, 255, 127], dtype=np.uint8), (2, 2, 1)))
    assert torch.equal(image, image_snapshot)
    assert torch.equal(mask, mask_snapshot)


def test_preview_preserves_baseline_error_for_non_float_rgba_background():
    bg_image = torch.ones((1, 2, 2, 4), dtype=torch.uint8)
    bg_snapshot = bg_image.clone()
    bg_config = {"image": bg_image, "color": "#000000", "opacity": 100, "locked": False, "adapt_mode": "无"}
    with pytest.raises(TypeError, match="Cannot cast ufunc"):
        psd_write_module.render_preview([], bg_config, bg_image[0], 2, 2, 0, 0)
    assert torch.equal(bg_image, bg_snapshot)
