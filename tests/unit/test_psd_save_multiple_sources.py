"""PSD-D2 多来源保存回归：宿主入口、来源合并、媒体配对、UID 去重与真实回读。"""

from __future__ import annotations

import numpy as np
import pytest
import torch
from mediatoolkit.core import psd_save as save_module
from mediatoolkit.core.psd_layers import LAYER_BATCHES_KEY, unwrap_link_input
from mediatoolkit.nodes.psd.save_psd import SavePSD


def _rgb_batch(rgb, *, height=2, width=2, batch=1):
    image = torch.zeros((batch, height, width, 3), dtype=torch.float32)
    for channel, value in enumerate(rgb):
        image[..., channel] = float(value)
    return image


def _box_layer(
    name,
    rgb,
    uid=None,
    *,
    x=0,
    y=0,
    width=2,
    height=2,
    layer_order=None,
    batch_index=None,
    mask=None,
):
    image = torch.zeros((height, width, 3), dtype=torch.float32)
    for channel, value in enumerate(rgb):
        image[..., channel] = float(value)
    layer = {
        "__haigc_layer_uid": uid or ("uid-" + name),
        "image": image,
        "mask": mask,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }
    if layer_order is not None:
        layer["layer_order"] = layer_order
    if batch_index is not None:
        layer["batch_index"] = batch_index
    return layer


def _layer_fields(layers):
    return [
        {
            key: layer.get(key)
            for key in (
                "__haigc_layer_uid",
                "name",
                "x",
                "y",
                "width",
                "height",
                "layer_order",
                "batch_index",
                "opacity",
                "blend_mode",
            )
        }
        for layer in layers
    ]


def _read_layers(path):
    from psd_tools import PSDImage

    psd = PSDImage.open(str(path))
    layers = []
    for layer in psd:
        rgba = np.asarray(layer.topil().convert("RGBA"))
        layers.append(
            {
                "name": layer.name.rstrip("\x00"),
                "rgba": rgba,
                "pixel": tuple(int(value) for value in rgba[0, 0]),
                "bbox": tuple(layer.bbox),
                "opacity": layer.opacity,
                "blend": layer.blend_mode.name,
            }
        )
    return (psd.width, psd.height), layers


def _signature(path):
    size, layers = _read_layers(path)
    return (
        size,
        [
            (layer["name"], layer["bbox"], layer["opacity"], layer["blend"], layer["rgba"].tobytes())
            for layer in layers
        ],
    )


def _file_names(target):
    return sorted(path.name for path in target.iterdir())


def _local_host_output(monkeypatch, host):
    import folder_paths

    host.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))


# ── 纯准备层：来源合并、媒体配对与批次分配 ─────────────────────────────


def test_merge_broadcasts_common_layers_with_independent_copies_and_offsets():
    logo = _box_layer("Logo", (1, 0, 0), uid="logo", x=5, y=7, layer_order=2)
    watermark = _box_layer("水印", (0, 1, 0), uid="wm", x=1, y=2, batch_index=0)
    product_a = _box_layer("产品A", (0, 0, 1), uid="pa", x=3, y=4, layer_order=5)
    product_b = _box_layer("产品B", (1, 1, 0), uid="pb", x=6, y=7)
    sentinel = {LAYER_BATCHES_KEY: [[product_a], [product_b]]}
    original = [logo, watermark, product_a, product_b]
    snapshot = _layer_fields(original)

    merged = save_module.merge_layer_sources([[logo, watermark], sentinel])

    assert isinstance(merged, dict) and LAYER_BATCHES_KEY in merged
    batches = merged[LAYER_BATCHES_KEY]
    assert [[layer["name"] for layer in batch] for batch in batches] == [
        ["Logo", "水印", "产品A"],
        ["Logo", "水印", "产品B"],
    ]
    assert [(layer["x"], layer["y"]) for layer in batches[0][:2]] == [(4, 5), (0, 0)]
    assert [layer.get("layer_order") for layer in batches[0]] == [2, 0, 10005]
    assert [layer.get("layer_order") for layer in batches[1]] == [2, 0, 10000]
    assert (batches[0][2]["x"], batches[0][2]["y"]) == (3, 4)
    assert (batches[1][2]["x"], batches[1][2]["y"]) == (6, 7)

    assert batches[0][0] is not batches[1][0]
    assert batches[0][1] is not batches[1][1]
    assert batches[0][0] is not logo
    assert batches[0][1] is not watermark
    batches[0][0]["x"] = 99
    batches[0][1]["y"] = 98
    assert (batches[1][0]["x"], batches[1][0]["y"]) == (4, 5)
    assert (batches[1][1]["x"], batches[1][1]["y"]) == (0, 0)
    assert _layer_fields(original) == snapshot


def test_merge_preserves_source_order_when_sentinel_precedes_common_layers():
    logo = _box_layer("Logo", (1, 0, 0), uid="logo", x=5, y=7, layer_order=2)
    watermark = _box_layer("水印", (0, 1, 0), uid="wm", x=1, y=2, batch_index=0)
    product_a = _box_layer("产品A", (0, 0, 1), uid="pa", layer_order=5)
    product_b = _box_layer("产品B", (1, 1, 0), uid="pb")
    sentinel = {LAYER_BATCHES_KEY: [[product_a], [product_b]]}

    merged = save_module.merge_layer_sources([sentinel, [logo, watermark]])
    batches = merged[LAYER_BATCHES_KEY]

    assert [[layer["name"] for layer in batch] for batch in batches] == [
        ["产品A", "Logo", "水印"],
        ["产品B", "Logo", "水印"],
    ]
    assert [layer.get("layer_order") for layer in batches[0]] == [5, 10002, 10000]
    assert [layer.get("layer_order") for layer in batches[1]] == [0, 10002, 10000]
    assert [(layer["x"], layer["y"]) for layer in batches[0][1:]] == [(4, 5), (0, 0)]
    assert (logo["x"], logo["y"]) == (5, 7)


def test_merge_aligns_multiple_sentinels_by_batch_index_and_broadcasts_common_layers():
    common = _box_layer("F", (0, 1, 0), uid="f", x=4, y=6)
    layer_a = _box_layer("a", (1, 0, 0), uid="a", x=1, y=2, layer_order=1)
    layer_b = _box_layer("b", (0, 0, 1), uid="b", x=3, y=4, layer_order=2)
    layer_c = _box_layer("c", (1, 1, 0), uid="c", x=5, y=6, layer_order=3)
    sentinel_a = {LAYER_BATCHES_KEY: [[layer_a], [layer_b]]}
    sentinel_b = {LAYER_BATCHES_KEY: [[layer_c]]}
    snapshot = _layer_fields([common, layer_a, layer_b, layer_c])

    merged = save_module.merge_layer_sources([[common], sentinel_a, sentinel_b])
    batches = merged[LAYER_BATCHES_KEY]

    assert len(batches) == 2
    assert [[layer["name"] for layer in batch] for batch in batches] == [
        ["F", "a", "c"],
        ["F", "b"],
    ]
    assert [layer.get("layer_order") for layer in batches[0]] == [None, 10001, 20003]
    assert [layer.get("layer_order") for layer in batches[1]] == [None, 10002]
    assert [(layer["x"], layer["y"]) for layer in batches[0][1:]] == [(1, 2), (5, 6)]
    assert [(layer["x"], layer["y"]) for layer in batches[1][1:]] == [(3, 4)]
    assert _layer_fields([common, layer_a, layer_b, layer_c]) == snapshot


def test_prepare_layers_image_list_matches_tensor_batch_control():
    red = _rgb_batch((1, 0, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_red = torch.full((1, 2, 2), 0.25, dtype=torch.float32)
    mask_blue = torch.full((1, 2, 2), 0.75, dtype=torch.float32)

    list_layers = save_module.prepare_layers(None, [red, blue], [mask_red, mask_blue])
    batch_layers = save_module.prepare_layers(
        None,
        torch.cat([red, blue], dim=0),
        torch.cat([mask_red, mask_blue], dim=0),
    )

    for layers in (list_layers, batch_layers):
        assert [layer["name"] for layer in layers] == ["图层1", "图层2"]
        assert torch.equal(layers[0]["image"], blue[0])
        assert torch.equal(layers[1]["image"], red[0])
        assert torch.equal(layers[0]["mask"], mask_blue[0])
        assert torch.equal(layers[1]["mask"], mask_red[0])
        assert all((layer["x"], layer["y"], layer["width"], layer["height"]) == (0, 0, 2, 2) for layer in layers)
        assert len({layer["__haigc_layer_uid"] for layer in layers}) == 2

    no_mask = save_module.prepare_layers(None, [red, blue], None)
    assert [layer["name"] for layer in no_mask] == ["图层1", "图层2"]
    assert all(layer["mask"] is None for layer in no_mask)
    assert torch.equal(no_mask[0]["image"], blue[0])
    assert torch.equal(no_mask[1]["image"], red[0])


def test_prepare_layers_expands_heterogeneous_sources_and_preserves_names():
    from mediatoolkit.nodes.psd.psd_image_sequence import NamedImageList

    small = _rgb_batch((1, 0, 0), height=2, width=3)
    large = _rgb_batch((0, 0, 1), height=4, width=5)
    layers = save_module.prepare_layers(None, [small, large], None)
    assert [layer["name"] for layer in layers] == ["图层1", "图层2"]
    assert [torch.equal(layer["image"], source[0]) for layer, source in zip(layers, (large, small))] == [
        True,
        True,
    ]
    assert [(layer["width"], layer["height"]) for layer in layers] == [(5, 4), (3, 2)]

    named = NamedImageList([small, large], names=["甲", "乙"])
    named_layers = save_module.prepare_layers(None, [named], None)
    assert [layer["name"] for layer in named_layers] == ["乙", "甲"]
    assert [(layer["width"], layer["height"]) for layer in named_layers] == [(5, 4), (3, 2)]

    frame_a = _rgb_batch((1, 0, 0))
    frame_b = _rgb_batch((0, 1, 0))
    multi = NamedImageList([torch.cat([frame_a, frame_b], dim=0)], names=["组"])
    multi_layers = save_module.prepare_layers(None, [multi], None)
    assert [layer["name"] for layer in multi_layers] == ["组 2", "组 1"]
    assert torch.equal(multi_layers[0]["image"], frame_b[0])
    assert torch.equal(multi_layers[1]["image"], frame_a[0])

    single = NamedImageList([small], names=["单"])
    single_layers = save_module.prepare_layers(None, [single], None)
    assert [layer["name"] for layer in single_layers] == ["单"]
    assert torch.equal(single_layers[0]["image"], small[0])


def test_prepare_layers_pairs_per_source_masks_and_broadcasts_single_mask():
    red = _rgb_batch((1, 0, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_red = torch.tensor([[[0.0, 0.25], [0.5, 0.75]]], dtype=torch.float32)
    mask_blue = torch.tensor([[[1.0, 0.75], [0.5, 0.25]]], dtype=torch.float32)

    layers = save_module.prepare_layers(None, [red, blue], [mask_red, mask_blue])
    assert [layer["name"] for layer in layers] == ["图层1", "图层2"]
    assert torch.equal(layers[0]["image"], blue[0])
    assert torch.equal(layers[1]["image"], red[0])
    assert torch.equal(layers[0]["mask"], mask_blue[0])
    assert torch.equal(layers[1]["mask"], mask_red[0])

    broadcast = save_module.prepare_layers(None, [red, blue], mask_red)
    assert torch.equal(broadcast[0]["mask"], mask_red[0])
    assert torch.equal(broadcast[1]["mask"], mask_red[0])

    frame_a = _rgb_batch((1, 0, 0))
    frame_b = _rgb_batch((0, 1, 0))
    frame_c = _rgb_batch((0, 0, 1))
    source_frames = torch.cat([frame_a, frame_b], dim=0)
    source_single = frame_c
    source_masks = torch.stack(
        [torch.full((2, 2), 0.25), torch.full((2, 2), 0.75)],
        dim=0,
    )
    single_mask = torch.full((1, 2, 2), 0.5, dtype=torch.float32)
    mixed = save_module.prepare_layers(
        None,
        [source_frames, source_single],
        [source_masks, single_mask],
    )
    assert [layer["name"] for layer in mixed] == ["图层1", "图层2", "图层3"]
    assert torch.equal(mixed[0]["image"], frame_c[0])
    assert torch.equal(mixed[1]["image"], frame_b[0])
    assert torch.equal(mixed[2]["image"], frame_a[0])
    assert torch.equal(mixed[0]["mask"], torch.full((2, 2), 0.5))
    assert torch.equal(mixed[1]["mask"], torch.full((2, 2), 0.75))
    assert torch.equal(mixed[2]["mask"], torch.full((2, 2), 0.25))


def test_prepare_layers_rejects_unpairable_media_with_chinese_port_errors():
    red = _rgb_batch((1, 0, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_a = torch.full((1, 2, 2), 0.25, dtype=torch.float32)
    mask_b = torch.full((1, 2, 2), 0.75, dtype=torch.float32)
    mask_c = torch.full((1, 2, 2), 0.5, dtype=torch.float32)

    with pytest.raises(ValueError, match=r"遮罩端口.*3.*2"):
        save_module.prepare_layers(None, [red, blue], [mask_a, mask_b, mask_c])

    with pytest.raises(ValueError, match="遮罩端口"):
        save_module.prepare_layers(None, torch.cat([red, blue], dim=0), [mask_a, mask_b])

    with pytest.raises(ValueError, match="遮罩端口"):
        save_module.prepare_layers(None, None, [mask_a, mask_b])

    with pytest.raises(ValueError, match=r"图像端口.*2"):
        save_module.prepare_layers(None, [red, "bad"], None)

    with pytest.raises(ValueError, match="图像端口"):
        save_module.prepare_layers(None, [red, torch.zeros((2, 2), dtype=torch.float32)], None)

    with pytest.raises(ValueError, match="遮罩端口"):
        save_module.prepare_layers(
            None,
            [red, blue],
            [mask_a, torch.zeros((1, 1, 2, 2), dtype=torch.float32)],
        )


def test_plan_batch_media_preserves_legacy_slicing_and_new_source_assignment():
    from mediatoolkit.nodes.psd.psd_image_sequence import NamedImageList

    red = _rgb_batch((1, 0, 0))
    green = _rgb_batch((0, 1, 0))
    blue = _rgb_batch((0, 0, 1))
    masks = torch.stack(
        [
            torch.full((2, 2), 0.25),
            torch.full((2, 2), 0.5),
            torch.full((2, 2), 0.75),
        ],
        dim=0,
    )

    legacy_frames = torch.cat([red, green, blue], dim=0)
    planned = save_module.plan_batch_media(legacy_frames, masks, 3)
    assert len(planned) == 3
    assert [torch.equal(item[0], source) for item, source in zip(planned, (red, green, blue))] == [
        True,
        True,
        True,
    ]
    assert [torch.equal(item[1], mask.unsqueeze(0)) for item, mask in zip(planned, masks)] == [
        True,
        True,
        True,
    ]

    fallback = save_module.plan_batch_media(torch.cat([red, green], dim=0), masks[:2], 3)
    assert torch.equal(fallback[2][0], red)
    assert torch.equal(fallback[2][1], masks[0].unsqueeze(0))

    broadcast = save_module.plan_batch_media(red, torch.full((1, 2, 2), 0.25), 2)
    assert all(torch.equal(item[0], red) for item in broadcast)
    expected_mask = torch.full((1, 2, 2), 0.25)
    assert all(torch.equal(item[1], expected_mask) for item in broadcast)

    sequence = NamedImageList([red, green], names=["甲", "乙"])
    named_plan = save_module.plan_batch_media([sequence], None, 3)
    assert isinstance(named_plan[0][0], list) and torch.equal(named_plan[0][0][0], red)
    assert isinstance(named_plan[1][0], list) and torch.equal(named_plan[1][0][0], green)
    assert isinstance(named_plan[2][0], list) and torch.equal(named_plan[2][0][0], red)
    single_named = NamedImageList([red], names=["甲"])
    single_plan = save_module.plan_batch_media([single_named], None, 2)
    assert all(torch.equal(item[0], red) for item in single_plan)

    sources_plan = save_module.plan_batch_media([red, blue], [masks[0], masks[2]], 2)
    assert torch.equal(sources_plan[0][0], red) and torch.equal(sources_plan[1][0], blue)
    assert torch.equal(sources_plan[0][1], masks[0].unsqueeze(0))
    assert torch.equal(sources_plan[1][1], masks[2].unsqueeze(0))

    one_source_plan = save_module.plan_batch_media([[red]], [[masks[0]]], 2)
    assert all(torch.equal(item[0], red) for item in one_source_plan)
    assert all(torch.equal(item[1], masks[0].unsqueeze(0)) for item in one_source_plan)

    with pytest.raises(ValueError, match=r"图像端口.*3.*2"):
        save_module.plan_batch_media([red, green, blue], None, 2)
    with pytest.raises(ValueError, match=r"图像端口.*2.*1"):
        save_module.plan_batch_media([red, green], None, 1)
    with pytest.raises(ValueError, match=r"遮罩端口.*3.*2"):
        save_module.plan_batch_media(red, [masks[0], masks[1], masks[2]], 2)
    with pytest.raises(ValueError, match=r"图像端口.*1.*0"):
        save_module.plan_batch_media([[red]], None, 0)
    with pytest.raises(ValueError, match="遮罩端口"):
        save_module.plan_batch_media(None, [masks[0], masks[1]], 2)


# ── 节点入口与真实文件回读 ────────────────────────────────────────────


def test_save_image_list_matches_tensor_batch_real_files(tmp_path):
    red = _rgb_batch((1, 0, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_red = torch.full((1, 2, 2), 0.25, dtype=torch.float32)
    mask_blue = torch.full((1, 2, 2), 0.75, dtype=torch.float32)
    list_dir = tmp_path / "list_sources"
    batch_dir = tmp_path / "batch_source"

    list_output = SavePSD.execute("list", [red, blue], [mask_red, mask_blue], None, None, str(list_dir))
    batch_output = SavePSD.execute(
        "batch",
        [torch.cat([red, blue], dim=0)],
        [torch.cat([mask_red, mask_blue], dim=0)],
        None,
        None,
        str(batch_dir),
    )

    assert _file_names(list_dir) == ["list_00001_.psd"]
    assert _file_names(batch_dir) == ["batch_00001_.psd"]
    assert [dict(item) for item in list_output.ui.results] == [
        {"filename": "list_00001_.psd", "subfolder": "", "type": "output"}
    ]
    assert [dict(item) for item in batch_output.ui.results] == [
        {"filename": "batch_00001_.psd", "subfolder": "", "type": "output"}
    ]

    size, layers = _read_layers(list_dir / "list_00001_.psd")
    assert size == (2, 2)
    assert [layer["name"] for layer in layers] == ["图层1", "图层2"]
    blue_expected = np.tile(np.array([0, 0, 255, 191], dtype=np.uint8), (2, 2, 1))
    red_expected = np.tile(np.array([255, 0, 0, 63], dtype=np.uint8), (2, 2, 1))
    assert np.array_equal(layers[0]["rgba"], blue_expected)
    assert np.array_equal(layers[1]["rgba"], red_expected)
    assert _signature(list_dir / "list_00001_.psd") == _signature(batch_dir / "batch_00001_.psd")

    assert torch.equal(red, _rgb_batch((1, 0, 0)))
    assert torch.equal(blue, _rgb_batch((0, 0, 1)))


def test_save_image_list_default_directory_preview_matches_tensor_batch(tmp_path, monkeypatch):
    from PIL import Image

    host = tmp_path / "host"
    _local_host_output(monkeypatch, host)
    red = _rgb_batch((1, 0, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_red = torch.full((1, 2, 2), 0.25, dtype=torch.float32)
    mask_blue = torch.full((1, 2, 2), 0.75, dtype=torch.float32)
    red_snapshot = red.clone()
    blue_snapshot = blue.clone()
    mask_red_snapshot = mask_red.clone()
    mask_blue_snapshot = mask_blue.clone()

    list_output = SavePSD.execute(["listprev"], [red, blue], [mask_red, mask_blue], [None], [None], [""])
    batch_output = SavePSD.execute(
        ["batchprev"],
        [torch.cat([red, blue], dim=0)],
        [torch.cat([mask_red, mask_blue], dim=0)],
        [None],
        [None],
        [""],
    )

    assert [dict(item) for item in list_output.ui.results] == [
        {"filename": "listprev_00001_.png", "subfolder": "", "type": "output"},
        {"filename": "listprev_00001_.psd", "subfolder": "", "type": "output"},
    ]
    assert [dict(item) for item in batch_output.ui.results] == [
        {"filename": "batchprev_00001_.png", "subfolder": "", "type": "output"},
        {"filename": "batchprev_00001_.psd", "subfolder": "", "type": "output"},
    ]
    assert _file_names(host) == [
        "batchprev_00001_.png",
        "batchprev_00001_.psd",
        "listprev_00001_.png",
        "listprev_00001_.psd",
    ]
    with Image.open(host / "listprev_00001_.png") as list_preview, Image.open(
        host / "batchprev_00001_.png"
    ) as batch_preview:
        list_pixels = np.asarray(list_preview)
        batch_pixels = np.asarray(batch_preview)
    assert list_pixels.shape == (2, 2, 4)
    assert np.array_equal(list_pixels, batch_pixels)
    assert _signature(host / "listprev_00001_.psd") == _signature(host / "batchprev_00001_.psd")
    assert torch.equal(red, red_snapshot)
    assert torch.equal(blue, blue_snapshot)
    assert torch.equal(mask_red, mask_red_snapshot)
    assert torch.equal(mask_blue, mask_blue_snapshot)


def test_save_common_layers_broadcast_to_every_batch_and_flat_only_single_file(tmp_path):
    logo = _box_layer("Logo", (1, 0, 0), uid="logo")
    watermark = _box_layer("水印", (0, 1, 0), uid="wm")
    product_a = _box_layer("产品A", (0, 0, 1), uid="pa")
    product_b = _box_layer("产品B", (1, 1, 0), uid="pb")
    sentinel = {LAYER_BATCHES_KEY: [[product_a], [product_b]]}
    snapshot = _layer_fields([logo, watermark, product_a, product_b])
    target = tmp_path / "broadcast"

    output = SavePSD.execute(
        ["broadcast"],
        [None],
        [None],
        [[logo, watermark], sentinel],
        [None],
        [str(target)],
    )

    assert _file_names(target) == ["broadcast_1_00001_.psd", "broadcast_2_00001_.psd"]
    assert [dict(item) for item in output.ui.results] == [
        {"filename": "broadcast_1_00001_.psd", "subfolder": "", "type": "output"},
        {"filename": "broadcast_2_00001_.psd", "subfolder": "", "type": "output"},
    ]
    _, first = _read_layers(target / "broadcast_1_00001_.psd")
    _, second = _read_layers(target / "broadcast_2_00001_.psd")
    assert [layer["name"] for layer in first] == ["Logo", "水印", "产品A"]
    assert [layer["name"] for layer in second] == ["Logo", "水印", "产品B"]
    assert [layer["pixel"] for layer in first] == [
        (255, 0, 0, 255),
        (0, 255, 0, 255),
        (0, 0, 255, 255),
    ]
    assert [layer["pixel"] for layer in second] == [
        (255, 0, 0, 255),
        (0, 255, 0, 255),
        (255, 255, 0, 255),
    ]
    assert all(tuple(layer["bbox"]) == (0, 0, 2, 2) for layer in first + second)
    assert _layer_fields([logo, watermark, product_a, product_b]) == snapshot

    flat_target = tmp_path / "flat_only"
    flat_output = SavePSD.execute(
        ["flat"],
        [None],
        [None],
        [[logo, watermark]],
        [None],
        [str(flat_target)],
    )
    assert _file_names(flat_target) == ["flat_00001_.psd"]
    assert [dict(item) for item in flat_output.ui.results] == [
        {"filename": "flat_00001_.psd", "subfolder": "", "type": "output"}
    ]
    _, flat_layers = _read_layers(flat_target / "flat_00001_.psd")
    assert [layer["name"] for layer in flat_layers] == ["Logo", "水印"]


def test_save_mixed_layer_wrappers_and_swapped_source_order(tmp_path):
    builders = [
        ("flat_list", lambda flat, sentinel: [[flat], sentinel], ["F", "red"], ["F", "blue"]),
        ("nested_flat", lambda flat, sentinel: [[[flat], sentinel]], ["F", "red"], ["F", "blue"]),
        ("bare_mix", lambda flat, sentinel: [[flat, sentinel]], ["F", "red"], ["F", "blue"]),
        ("swap_list", lambda flat, sentinel: [sentinel, [flat]], ["red", "F"], ["blue", "F"]),
        ("swap_nested", lambda flat, sentinel: [[sentinel, [flat]]], ["red", "F"], ["blue", "F"]),
        ("swap_bare", lambda flat, sentinel: [[sentinel, flat]], ["red", "F"], ["blue", "F"]),
    ]

    for label, build_layers, expected_first, expected_second in builders:
        flat = _box_layer("F", (0, 1, 0), uid="uid-F", x=4, y=6)
        red = _box_layer("red", (1, 0, 0), uid="uid-red")
        blue = _box_layer("blue", (0, 0, 1), uid="uid-blue")
        sentinel = {LAYER_BATCHES_KEY: [[red], [blue]]}
        flat_snapshot = _layer_fields([flat])
        red_snapshot = _layer_fields([red])
        blue_snapshot = _layer_fields([blue])
        layers_arg = build_layers(flat, sentinel)
        target = tmp_path / label

        output = SavePSD.execute(["wrap"], [None], [None], layers_arg, [None], [str(target)])

        assert _file_names(target) == ["wrap_1_00001_.psd", "wrap_2_00001_.psd"]
        assert [dict(item) for item in output.ui.results] == [
            {"filename": "wrap_1_00001_.psd", "subfolder": "", "type": "output"},
            {"filename": "wrap_2_00001_.psd", "subfolder": "", "type": "output"},
        ]
        _, first = _read_layers(target / "wrap_1_00001_.psd")
        _, second = _read_layers(target / "wrap_2_00001_.psd")
        assert [layer["name"] for layer in first] == expected_first
        assert [layer["name"] for layer in second] == expected_second
        color_by_name = {
            "F": (0, 255, 0, 255),
            "red": (255, 0, 0, 255),
            "blue": (0, 0, 255, 255),
        }
        assert [layer["pixel"] for layer in first] == [color_by_name[name] for name in expected_first]
        assert [layer["pixel"] for layer in second] == [color_by_name[name] for name in expected_second]
        assert all(tuple(layer["bbox"]) == (0, 0, 2, 2) for layer in first + second)
        assert _layer_fields([flat]) == flat_snapshot
        assert _layer_fields([red]) == red_snapshot
        assert _layer_fields([blue]) == blue_snapshot


def test_save_common_layer_uid_dedupe_is_per_file_not_across_files(tmp_path):
    logo = _box_layer("Logo", (1, 0, 0), uid="logo")
    watermark = _box_layer("水印", (0, 1, 0), uid="wm")
    product_a = _box_layer("产品A", (0, 0, 1), uid="pa")
    product_b = _box_layer("产品B", (1, 0, 1), uid="pb")
    duplicate_logo = _box_layer("Logo副本", (1, 1, 0), uid="logo")
    sentinel = {LAYER_BATCHES_KEY: [[product_a, duplicate_logo], [product_b]]}
    target = tmp_path / "uid_dedupe"

    SavePSD.execute(["uid"], [None], [None], [[logo, watermark], sentinel], [None], [str(target)])

    assert _file_names(target) == ["uid_1_00001_.psd", "uid_2_00001_.psd"]
    _, first = _read_layers(target / "uid_1_00001_.psd")
    _, second = _read_layers(target / "uid_2_00001_.psd")
    assert [layer["name"] for layer in first] == ["Logo", "水印", "产品A"]
    assert [layer["name"] for layer in second] == ["Logo", "水印", "产品B"]
    assert [layer["pixel"] for layer in first] == [
        (255, 0, 0, 255),
        (0, 255, 0, 255),
        (0, 0, 255, 255),
    ]
    assert [layer["pixel"] for layer in second] == [
        (255, 0, 0, 255),
        (0, 255, 0, 255),
        (255, 0, 255, 255),
    ]
    assert all(layer["name"] != "Logo副本" for layer in first + second)


def test_save_sentinel_assigns_new_image_and_mask_sources_per_batch_or_broadcast(tmp_path):
    common = _box_layer("公共", (0, 1, 0), uid="common")
    empty_batches = {LAYER_BATCHES_KEY: [[], []]}
    red = _rgb_batch((1, 0, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_red = torch.full((1, 2, 2), 0.25, dtype=torch.float32)
    mask_blue = torch.full((1, 2, 2), 0.75, dtype=torch.float32)

    assign_target = tmp_path / "assign"
    SavePSD.execute(
        ["assign"],
        [red, blue],
        [mask_red, mask_blue],
        [[common], empty_batches],
        [None],
        [str(assign_target)],
    )
    assert _file_names(assign_target) == ["assign_1_00001_.psd", "assign_2_00001_.psd"]
    _, first = _read_layers(assign_target / "assign_1_00001_.psd")
    _, second = _read_layers(assign_target / "assign_2_00001_.psd")
    assert [layer["name"] for layer in first] == ["公共", "图层2"]
    assert [layer["name"] for layer in second] == ["公共", "图层2"]
    assert [layer["pixel"] for layer in first] == [(0, 255, 0, 255), (255, 0, 0, 63)]
    assert [layer["pixel"] for layer in second] == [(0, 255, 0, 255), (0, 0, 255, 191)]

    broadcast_target = tmp_path / "broadcast_single"
    broadcast_sentinel = {LAYER_BATCHES_KEY: [[], []]}
    SavePSD.execute(
        ["bcast"],
        [red],
        [mask_red],
        [[common], broadcast_sentinel],
        [None],
        [str(broadcast_target)],
    )
    assert _file_names(broadcast_target) == ["bcast_1_00001_.psd", "bcast_2_00001_.psd"]
    for name in ("bcast_1_00001_.psd", "bcast_2_00001_.psd"):
        _, layers = _read_layers(broadcast_target / name)
        assert [layer["name"] for layer in layers] == ["公共", "图层2"]
        assert [layer["pixel"] for layer in layers] == [(0, 255, 0, 255), (255, 0, 0, 63)]


def test_save_sentinel_keeps_legacy_tensor_slice_and_short_mask_fallback(tmp_path):
    red = _rgb_batch((1, 0, 0))
    green = _rgb_batch((0, 1, 0))
    blue = _rgb_batch((0, 0, 1))
    frames = torch.cat([red, green, blue], dim=0)
    masks = torch.stack(
        [
            torch.full((2, 2), 0.25),
            torch.full((2, 2), 0.5),
            torch.full((2, 2), 0.75),
        ],
        dim=0,
    )
    sentinel = {LAYER_BATCHES_KEY: [[], [], []]}
    target = tmp_path / "legacy_slice"

    SavePSD.execute(["legacy"], frames, masks, [sentinel], None, str(target))

    assert _file_names(target) == [
        "legacy_1_00001_.psd",
        "legacy_2_00001_.psd",
        "legacy_3_00001_.psd",
    ]
    _, first = _read_layers(target / "legacy_1_00001_.psd")
    _, second = _read_layers(target / "legacy_2_00001_.psd")
    _, third = _read_layers(target / "legacy_3_00001_.psd")
    assert [layer["pixel"] for layer in first] == [(255, 0, 0, 63)]
    assert [layer["pixel"] for layer in second] == [(0, 255, 0, 127)]
    assert [layer["pixel"] for layer in third] == [(0, 0, 255, 191)]

    fallback_target = tmp_path / "legacy_fallback"
    SavePSD.execute(["fallback"], frames, masks[:2], [sentinel], None, str(fallback_target))
    _, fallback_layers = _read_layers(fallback_target / "fallback_3_00001_.psd")
    assert [layer["pixel"] for layer in fallback_layers] == [(0, 0, 255, 63)]


def test_save_multiple_sentinels_with_different_batch_counts_real_files(tmp_path):
    common = _box_layer("F", (0, 1, 0), uid="f", x=4, y=6)
    layer_a = _box_layer("a", (1, 0, 0), uid="a", layer_order=1)
    layer_b = _box_layer("b", (0, 0, 1), uid="b", layer_order=2)
    layer_c = _box_layer("c", (1, 1, 0), uid="c", layer_order=3)
    sentinel_a = {LAYER_BATCHES_KEY: [[layer_a], [layer_b]]}
    sentinel_b = {LAYER_BATCHES_KEY: [[layer_c]]}
    target = tmp_path / "multi"

    output = SavePSD.execute(
        "multi",
        None,
        None,
        [[common], sentinel_a, sentinel_b],
        None,
        str(target),
    )

    assert _file_names(target) == ["multi_1_00001_.psd", "multi_2_00001_.psd"]
    assert [dict(item) for item in output.ui.results] == [
        {"filename": "multi_1_00001_.psd", "subfolder": "", "type": "output"},
        {"filename": "multi_2_00001_.psd", "subfolder": "", "type": "output"},
    ]
    _, first = _read_layers(target / "multi_1_00001_.psd")
    _, second = _read_layers(target / "multi_2_00001_.psd")
    assert [layer["name"] for layer in first] == ["F", "a", "c"]
    assert [layer["name"] for layer in second] == ["F", "b"]
    assert [layer["pixel"] for layer in first] == [
        (0, 255, 0, 255),
        (255, 0, 0, 255),
        (255, 255, 0, 255),
    ]
    assert [layer["pixel"] for layer in second] == [(0, 255, 0, 255), (0, 0, 255, 255)]


def test_save_invalid_media_combinations_fail_before_directory_or_encoding(tmp_path, monkeypatch):
    import folder_paths

    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host))
    calls = []
    monkeypatch.setattr(save_module, "build_nested_image", lambda *args, **kwargs: calls.append("encode"))
    monkeypatch.setattr(save_module, "build_psd_object", lambda *args, **kwargs: calls.append("psd"))
    red = _rgb_batch((1, 0, 0))
    green = _rgb_batch((0, 1, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_a = torch.full((1, 2, 2), 0.25, dtype=torch.float32)
    mask_b = torch.full((1, 2, 2), 0.75, dtype=torch.float32)
    mask_c = torch.full((1, 2, 2), 0.5, dtype=torch.float32)
    sentinel_two = {LAYER_BATCHES_KEY: [[], []]}
    sentinel_one = {LAYER_BATCHES_KEY: [[]]}
    cases = [
        ([red, green, blue], None, [sentinel_two], r"图像端口.*3.*2"),
        ([red], [mask_a, mask_b, mask_c], [sentinel_two], r"遮罩端口.*3.*2"),
        ([red, green], [mask_a, mask_b, mask_c], None, r"遮罩端口.*3.*2"),
        ([red, green], None, [sentinel_one], r"图像端口.*2.*1"),
        (None, [mask_a, mask_b], None, r"遮罩端口.*2"),
        ([red, "bad"], None, None, r"图像端口.*2"),
        ([red, green], [mask_a, torch.zeros((1, 1, 2, 2), dtype=torch.float32)], None, r"遮罩端口"),
    ]

    for index, (image_arg, mask_arg, layers_arg, pattern) in enumerate(cases):
        target = tmp_path / f"invalid_{index}"
        with pytest.raises(ValueError, match=pattern):
            SavePSD.execute("bad", image_arg, mask_arg, layers_arg, None, str(target))
        assert not target.exists()
        assert calls == []
        assert list(host.iterdir()) == []


def test_save_common_layers_multi_batch_failure_keeps_earlier_file(tmp_path, monkeypatch):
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
    common = _box_layer("F", (0, 1, 0), uid="f")
    product_a = _box_layer("产品A", (0, 0, 1), uid="pa")
    product_b = _box_layer("产品B", (1, 1, 0), uid="pb")
    sentinel = {LAYER_BATCHES_KEY: [[product_a], [product_b]]}
    target = tmp_path / "failure"

    with pytest.raises(RuntimeError, match="second batch failed"):
        SavePSD.execute(["fail"], None, None, [[common], sentinel], None, str(target))

    assert _file_names(target) == ["fail_1_00001_.psd", "fail_2_00001_.psd"]
    assert (target / "fail_1_00001_.psd").read_bytes() == b"first"
    assert (target / "fail_2_00001_.psd").read_bytes() == b"second"


def test_save_named_sequences_preserve_names_in_real_files(tmp_path):
    from mediatoolkit.nodes.psd.psd_image_sequence import NamedImageList

    small = _rgb_batch((1, 0, 0), height=2, width=3)
    large = _rgb_batch((0, 0, 1), height=4, width=5)
    named = NamedImageList([small, large], names=["甲", "乙"])
    target = tmp_path / "named"

    output = SavePSD.execute(["named"], [named], [None], [None], [None], [str(target)])
    assert _file_names(target) == ["named_00001_.psd"]
    assert [dict(item) for item in output.ui.results] == [
        {"filename": "named_00001_.psd", "subfolder": "", "type": "output"}
    ]
    size, layers = _read_layers(target / "named_00001_.psd")
    assert size == (5, 4)
    assert [layer["name"] for layer in layers] == ["乙", "甲"]
    assert [layer["pixel"] for layer in layers] == [(0, 0, 255, 255), (255, 0, 0, 255)]
    assert [layer["bbox"] for layer in layers] == [(0, 0, 5, 4), (0, 0, 3, 2)]

    frame_a = _rgb_batch((1, 0, 0))
    frame_b = _rgb_batch((0, 1, 0))
    multi = NamedImageList([torch.cat([frame_a, frame_b], dim=0)], names=["组"])
    multi_target = tmp_path / "multi_named"
    SavePSD.execute(["multi"], [multi], [None], [None], [None], [str(multi_target)])
    _, multi_layers = _read_layers(multi_target / "multi_00001_.psd")
    assert [layer["name"] for layer in multi_layers] == ["组 2", "组 1"]
    assert [layer["pixel"] for layer in multi_layers] == [(0, 255, 0, 255), (255, 0, 0, 255)]

    single = NamedImageList([small], names=["单"])
    single_target = tmp_path / "single_named"
    SavePSD.execute(["single"], [single], [None], [None], [None], [str(single_target)])
    _, single_layers = _read_layers(single_target / "single_00001_.psd")
    assert [layer["name"] for layer in single_layers] == ["单"]
    assert [layer["pixel"] for layer in single_layers] == [(255, 0, 0, 255)]


def test_save_nonuniform_masks_and_heterogeneous_sources_real_files(tmp_path):
    red = _rgb_batch((1, 0, 0))
    blue = _rgb_batch((0, 0, 1))
    mask_red = torch.tensor([[[0.0, 0.25], [0.5, 0.75]]], dtype=torch.float32)
    mask_blue = torch.tensor([[[1.0, 0.75], [0.5, 0.25]]], dtype=torch.float32)
    target = tmp_path / "nonuniform_list"

    SavePSD.execute(["nu"], [red, blue], [mask_red, mask_blue], [None], None, str(target))

    _, layers = _read_layers(target / "nu_00001_.psd")
    assert [layer["name"] for layer in layers] == ["图层1", "图层2"]
    blue_expected = np.zeros((2, 2, 4), dtype=np.uint8)
    blue_expected[..., 2] = 255
    blue_expected[..., 3] = (mask_blue[0].numpy() * 255).clip(0, 255).astype(np.uint8)
    red_expected = np.zeros((2, 2, 4), dtype=np.uint8)
    red_expected[..., 0] = 255
    red_expected[..., 3] = (mask_red[0].numpy() * 255).clip(0, 255).astype(np.uint8)
    assert np.array_equal(layers[0]["rgba"], blue_expected)
    assert np.array_equal(layers[1]["rgba"], red_expected)

    small = _rgb_batch((1, 0, 0), height=2, width=3)
    large = _rgb_batch((0, 0, 1), height=4, width=5)
    hetero_target = tmp_path / "heterogeneous"
    SavePSD.execute(["hetero"], [small, large], None, [None], None, str(hetero_target))
    size, hetero_layers = _read_layers(hetero_target / "hetero_00001_.psd")
    assert size == (5, 4)
    assert [layer["name"] for layer in hetero_layers] == ["图层1", "图层2"]
    assert [layer["bbox"] for layer in hetero_layers] == [(0, 0, 5, 4), (0, 0, 3, 2)]
    assert [layer["pixel"] for layer in hetero_layers] == [(0, 0, 255, 255), (255, 0, 0, 255)]


def test_save_common_layers_background_adaptation_is_isolated_between_batches(tmp_path):
    common = _box_layer("F", (0, 1, 0), uid="f", x=4, y=6)
    product_a = _box_layer("PA", (1, 0, 0), uid="pa", x=0, y=0)
    product_b = _box_layer("PB", (0, 0, 1), uid="pb", x=10, y=10)
    sentinel = {LAYER_BATCHES_KEY: [[product_a], [product_b]]}
    snapshot = _layer_fields([common, product_a, product_b])
    common_image_snapshot = common["image"].clone()
    bg_config = {
        "image": torch.zeros((1, 6, 8, 3), dtype=torch.float32),
        "color": "#000000",
        "opacity": 100,
        "locked": False,
        "adapt_mode": "图层适应背景(居中)",
    }
    target = tmp_path / "common_bg"

    SavePSD.execute(["bg"], [None], [None], [[common], sentinel], [bg_config], [str(target)])

    assert _file_names(target) == ["bg_1_00001_.psd", "bg_2_00001_.psd"]
    first = _read_layers(target / "bg_1_00001_.psd")
    second = _read_layers(target / "bg_2_00001_.psd")
    assert [layer["name"] for layer in first[1]] == ["Background", "F", "PA"]
    assert [layer["name"] for layer in second[1]] == ["Background", "F", "PB"]
    first_f = next(layer for layer in first[1] if layer["name"] == "F")
    second_f = next(layer for layer in second[1] if layer["name"] == "F")
    assert first_f["bbox"] != second_f["bbox"]

    control_a = tmp_path / "control_a"
    control_b = tmp_path / "control_b"
    # 混合来源中的扁平公共层先按自身最小 x/y 平移到 (0, 0)，对照使用同样坐标的独立副本。
    control_common_a = _box_layer("F", (0, 1, 0), uid="f", x=0, y=0)
    control_common_b = _box_layer("F", (0, 1, 0), uid="f", x=0, y=0)
    SavePSD.execute(["ca"], [None], [None], [[control_common_a, product_a]], [bg_config], [str(control_a)])
    SavePSD.execute(["cb"], [None], [None], [[control_common_b, product_b]], [bg_config], [str(control_b)])
    assert _signature(target / "bg_1_00001_.psd") == _signature(control_a / "ca_00001_.psd")
    assert _signature(target / "bg_2_00001_.psd") == _signature(control_b / "cb_00001_.psd")
    assert _layer_fields([common, product_a, product_b]) == snapshot
    assert torch.equal(common["image"], common_image_snapshot)


# ── 共享解包与其他 PSD 节点回归 ──────────────────────────────────────


def test_shared_unwrap_consumers_keep_existing_ports_and_semantics():
    from mediatoolkit.nodes.psd.combine_psd_units import CombinePSDUnits
    from mediatoolkit.nodes.psd.filter_psd_layers import FilterPSDLayers
    from mediatoolkit.nodes.psd.iterate_psd_layers import IteratePSDLayers
    from mediatoolkit.nodes.psd.psd_image_sequence import ConnectPSDImages

    assert unwrap_link_input(["first", "second"]) == "first"

    layer_a = _box_layer("a", (1, 0, 0), uid="a", batch_index=0)
    layer_b = _box_layer("b", (0, 1, 0), uid="b", batch_index=1)
    merged = CombinePSDUnits.execute([layer_a, layer_b], ["向下", "向上"], [0], ["#FFFFFF"]).result[0]
    assert [layer["name"] for layer in merged] == ["a", "b"]
    assert [layer["y"] for layer in merged] == [0, 2]

    images = [torch.zeros((1, 2, 2, 3)), torch.ones((1, 2, 2, 3))]
    filtered = FilterPSDLayers.execute(images, ["1", "2"], [0], [0], [0], [0], [False], ["", ""]).result[0]
    assert len(filtered) == 1
    assert torch.equal(filtered[0], images[0])

    cropped = IteratePSDLayers.execute(
        images,
        ['[{"width": 1, "height": 1}]', "ignored"],
    ).result[0]
    assert cropped[0].shape == (1, 1, 1, 3)
    assert cropped[1].shape == (1, 2, 2, 3)

    sequence, _ = ConnectPSDImages.execute([torch.zeros((1, 2, 2, 3))], ["甲", "乙"], None).result
    assert list(sequence.names) == ["甲"]
    assert len(sequence) == 1


# ── PSD-D2 独立复核：批次切片、写前校验与公共层归属 ────────────────────


@pytest.mark.parametrize("wrap", ["tensor", "list", "named"])
def test_review_single_multiframe_source_slices_and_falls_back_per_file(tmp_path, wrap):
    """单元素宿主包装中的多帧张量保留原切片规则，第三批回退第一帧。"""
    from mediatoolkit.nodes.psd.psd_image_sequence import NamedImageList

    frames = torch.cat([_rgb_batch((1, 0, 0)), _rgb_batch((0, 0, 1))])
    masks = torch.stack([torch.full((2, 2), 0.25), torch.full((2, 2), 0.75)])
    images = {
        "tensor": [frames],
        "list": [[frames]],
        "named": [NamedImageList([frames], names=["组"])],
    }[wrap]
    target = tmp_path / wrap
    output = SavePSD.execute(["slice"], images, [masks], [{LAYER_BATCHES_KEY: [[], [], []]}], None, [str(target)])
    expected = [(255, 0, 0, 63), (0, 0, 255, 191), (255, 0, 0, 63)]
    assert len(output.ui.results) == 3
    for index, pixel in enumerate(expected, 1):
        _, layers = _read_layers(target / f"slice_{index}_00001_.psd")
        assert [row["pixel"] for row in layers] == [pixel]


@pytest.mark.parametrize("case", ["empty-mask", "empty-frame", "wrong-size", "zero-target", "zero-target-reversed"])
def test_review_unassignable_new_sources_fail_before_any_io(tmp_path, monkeypatch, case):
    """可预先判断的来源分配错误不可产生第一批文件或输出目录。"""
    import folder_paths

    target = tmp_path / "out"
    common = _box_layer("公共", (0, 1, 0))
    layers = [[common], {LAYER_BATCHES_KEY: [[], []]}]
    images = [_rgb_batch((1, 0, 0)), _rgb_batch((0, 0, 1))]
    masks = [torch.full((1, 2, 2), 0.25), torch.full((1, 2, 2), 0.75)]
    ports = ("遮罩", "掩码")
    if case == "empty-mask":
        masks[1] = torch.empty((0, 2, 2))
    elif case == "empty-frame":
        images[1] = images[1][:0]
        ports = ("图像",)
    elif case == "wrong-size":
        masks[1] = torch.ones((1, 3, 3))
    else:
        layers[1] = {LAYER_BATCHES_KEY: []}
        if case == "zero-target-reversed":
            layers.reverse()
        images = masks = None
        ports = ("图层",)

    events = []

    def record(obj, name):
        original = getattr(obj, name)

        def observed(*args, **kwargs):
            events.append(name)
            return original(*args, **kwargs)

        monkeypatch.setattr(obj, name, observed)

    record(folder_paths, "get_save_image_path")
    record(save_module, "build_nested_image")
    record(save_module, "write_psd_file")
    error = None
    try:
        SavePSD.execute(["early"], images, masks, layers, None, [str(target)])
    except ValueError as exc:
        error = str(exc)
    assert (events, target.exists()) == ([], False), (events, sorted(target.glob("*")), error)
    assert error and any(port in error for port in ports), error


@pytest.mark.parametrize("sentinel_first", [False, True])
def test_review_uid_winner_follows_source_order_and_resets_for_each_file(tmp_path, sentinel_first):
    logo = _box_layer("Logo", (1, 0, 0), uid="same")
    other = _box_layer("批次Logo", (0, 0, 1), uid="same")
    product_a = _box_layer("A", (1, 1, 0))
    product_b = _box_layer("B", (0, 1, 1))
    sources = [[logo], {LAYER_BATCHES_KEY: [[product_a, other], [product_b]]}]
    if sentinel_first:
        sources.reverse()
    SavePSD.execute(["order"], None, None, sources, None, [str(tmp_path)])
    assert _file_names(tmp_path) == ["order_1_00001_.psd", "order_2_00001_.psd"]
    for index, name in enumerate(("A", "B"), 1):
        _, rows = _read_layers(tmp_path / f"order_{index}_00001_.psd")
        assert len(rows) == 2
        pixels = {row["name"]: row["pixel"] for row in rows}
        assert name in pixels
        if sentinel_first and index == 1:
            assert pixels["批次Logo"] == (0, 0, 255, 255)
        else:
            assert pixels["Logo"] == (255, 0, 0, 255)


# ── PSD-D2 复核修正：生产路径切片、写前边界与非法来源 ────────────────────


def test_plan_batch_media_single_element_multiframe_wrappers_slice_per_batch():
    from mediatoolkit.nodes.psd.psd_image_sequence import NamedImageList

    frames = torch.cat([_rgb_batch((1, 0, 0)), _rgb_batch((0, 0, 1))])
    masks = torch.stack([torch.full((2, 2), 0.25), torch.full((2, 2), 0.75)])
    wrappers = {
        "tensor": [frames],
        "list": [[frames]],
        "named": [NamedImageList([frames], names=["组"])],
    }
    for label, images in wrappers.items():
        planned = save_module.plan_batch_media(images, [masks], 3)
        assert len(planned) == 3, label
        for index, expected in enumerate((0, 1, 0)):
            batch_image, batch_mask = planned[index]
            assert batch_image.shape == (1, 2, 2, 3), (label, index)
            assert torch.equal(batch_image, frames[expected : expected + 1]), (label, index)
            assert batch_mask.shape == (1, 2, 2), (label, index)
            assert torch.equal(batch_mask, masks[expected : expected + 1]), (label, index)


def test_plan_batch_media_validates_all_batches_and_broadcast_shapes():
    red = _rgb_batch((1, 0, 0))
    small = _rgb_batch((1, 0, 0), height=2, width=2)
    large = _rgb_batch((0, 0, 1), height=4, width=4)
    mask_small = torch.full((1, 2, 2), 0.25)
    mask_wrong = torch.full((1, 3, 3), 0.75)

    with pytest.raises(ValueError, match=r"遮罩端口.*第 2 批"):
        save_module.plan_batch_media([small, large], [mask_small, mask_wrong], 2)
    with pytest.raises(ValueError, match=r"遮罩端口.*第 2 批"):
        save_module.plan_batch_media([small, large], [mask_small], 2)
    with pytest.raises(ValueError, match="图像端口"):
        save_module.plan_batch_media([red, torch.empty((0, 2, 2, 3))], None, 2)
    with pytest.raises(ValueError, match="遮罩端口"):
        save_module.plan_batch_media(
            [red, red],
            [torch.zeros((1, 2, 2)), torch.empty((0, 2, 2))],
            2,
        )


def test_prepare_layers_rejects_empty_frames_spatial_mismatch_and_extra_masks():
    red = _rgb_batch((1, 0, 0))
    small = _rgb_batch((1, 0, 0), height=2, width=2)
    large = _rgb_batch((0, 0, 1), height=4, width=4)
    mask_small = torch.full((1, 2, 2), 0.25)
    two_masks = torch.stack([torch.full((2, 2), 0.25), torch.full((2, 2), 0.75)])

    with pytest.raises(ValueError, match="图像端口"):
        save_module.prepare_layers(None, torch.empty((0, 2, 2, 3)), None)
    with pytest.raises(ValueError, match="遮罩端口"):
        save_module.prepare_layers(None, red, torch.empty((0, 2, 2)))
    with pytest.raises(ValueError, match="遮罩端口") as mismatch:
        save_module.prepare_layers(None, [small, large], mask_small)
    assert "4x4" in str(mismatch.value) and "2x2" in str(mismatch.value)
    with pytest.raises(ValueError, match=r"遮罩端口.*2.*1"):
        save_module.prepare_layers(None, red, two_masks)


def test_save_incompatible_broadcast_mask_fails_before_any_io(tmp_path, monkeypatch):
    import folder_paths

    target = tmp_path / "out"
    small = _rgb_batch((1, 0, 0), height=2, width=2)
    large = _rgb_batch((0, 0, 1), height=4, width=4)
    mask_small = torch.full((1, 2, 2), 0.25)
    events = []

    def record(obj, name):
        original = getattr(obj, name)

        def observed(*args, **kwargs):
            events.append(name)
            return original(*args, **kwargs)

        monkeypatch.setattr(obj, name, observed)

    record(folder_paths, "get_save_image_path")
    record(save_module, "build_nested_image")
    record(save_module, "build_psd_object")
    record(save_module, "write_psd_file")
    with pytest.raises(ValueError, match=r"遮罩端口.*第 2 批"):
        SavePSD.execute(
            ["broadcast_bad"],
            [small, large],
            [mask_small],
            [{LAYER_BATCHES_KEY: [[], []]}],
            None,
            [str(target)],
        )
    assert events == [] and not target.exists()


def test_save_single_image_source_with_multiple_masks_boundary(tmp_path):
    red = _rgb_batch((1, 0, 0))
    mask_a = torch.full((1, 2, 2), 0.25)
    mask_b = torch.full((1, 2, 2), 0.75)
    mask_batch = torch.stack([mask_a[0], mask_b[0]])
    sentinel = {LAYER_BATCHES_KEY: [[], []]}
    for label, masks in (("sources", [mask_a, mask_b]), ("tensor", mask_batch)):
        target = tmp_path / label
        SavePSD.execute(["one"], [red], masks, [sentinel], None, [str(target)])
        assert _file_names(target) == ["one_1_00001_.psd", "one_2_00001_.psd"], label
        _, first = _read_layers(target / "one_1_00001_.psd")
        _, second = _read_layers(target / "one_2_00001_.psd")
        assert [layer["pixel"] for layer in first] == [(255, 0, 0, 63)], label
        assert [layer["pixel"] for layer in second] == [(255, 0, 0, 191)], label


def test_save_common_layers_broadcast_with_two_empty_target_batches(tmp_path):
    common = _box_layer("公共", (0, 1, 0))
    target = tmp_path / "two"
    SavePSD.execute(["common"], None, None, [[common], {LAYER_BATCHES_KEY: [[], []]}], None, [str(target)])
    assert _file_names(target) == ["common_1_00001_.psd", "common_2_00001_.psd"]
    for name in ("common_1_00001_.psd", "common_2_00001_.psd"):
        _, layers = _read_layers(target / name)
        assert [layer["name"] for layer in layers] == ["公共"]
        assert [layer["pixel"] for layer in layers] == [(0, 255, 0, 255)]


@pytest.mark.parametrize(
    "case",
    [
        "string",
        "dict",
        "nested-sentinel",
        "nested-flat",
        "flat-illegal",
        "sentinel-illegal",
        "sentinel-nondict",
        "direct-sentinel-illegal",
        "top-string",
        "top-dict",
    ],
)
def test_save_invalid_nested_or_illegal_layer_sources_fail_before_any_io(tmp_path, monkeypatch, case):
    import folder_paths

    target = tmp_path / "out"
    flat = _box_layer("F", (0, 1, 0))
    sentinel = {LAYER_BATCHES_KEY: [[], []]}
    if case == "string":
        layers = [[flat], sentinel, "bad"]
    elif case == "dict":
        layers = [[flat], sentinel, {"name": "bad"}]
    elif case == "nested-sentinel":
        layers = [[flat], sentinel, [sentinel]]
    elif case == "nested-flat":
        layers = [[flat], sentinel, [[flat]]]
    elif case == "flat-illegal":
        layers = [[flat], sentinel, [flat, "bad"]]
    elif case == "sentinel-illegal":
        layers = [[flat], {LAYER_BATCHES_KEY: [[flat], ["bad"]]}]
    elif case == "sentinel-nondict":
        layers = [[flat], {LAYER_BATCHES_KEY: [[flat], [42]]}]
    elif case == "direct-sentinel-illegal":
        layers = [{LAYER_BATCHES_KEY: [[flat], ["bad"]]}]
    elif case == "top-string":
        layers = ["bad"]
    else:
        layers = [{"name": "bad"}]
    events = []

    def record(obj, name):
        original = getattr(obj, name)

        def observed(*args, **kwargs):
            events.append(name)
            return original(*args, **kwargs)

        monkeypatch.setattr(obj, name, observed)

    record(folder_paths, "get_save_image_path")
    record(save_module, "build_nested_image")
    record(save_module, "build_psd_object")
    record(save_module, "write_psd_file")
    error = None
    try:
        SavePSD.execute(["bad"], None, None, layers, None, [str(target)])
    except ValueError as exc:
        error = str(exc)
    assert (events, target.exists()) == ([], False), (events, sorted(target.glob("*")), error)
    assert error and "图层端口" in error, error


# PSD-D2 二次复核。仅在有效载荷确有多个来源时应用来源平移与层序偏移。


@pytest.mark.parametrize("kind", ["flat", "sentinel"])
@pytest.mark.parametrize("extra_wrapper", [False, True], ids=["direct", "wrapped"])
def test_review2_single_layer_source_preserves_order_and_bounds(tmp_path, kind, extra_wrapper):
    """独立原点图像可区分单来源的原始坐标与多来源平移后的坐标。"""
    high = _box_layer("L2", (1, 0, 0), x=4, y=2, batch_index=0)
    low = _box_layer("L1", (0, 0, 1), x=3, y=4, batch_index=0)
    rows = [high, low]
    source = rows if kind == "flat" else {LAYER_BATCHES_KEY: [rows]}
    payload = [[source]] if extra_wrapper else [source]
    snapshot = _layer_fields(rows)
    anchor = _rgb_batch((0, 1, 0))
    result = SavePSD.execute(["single"], [anchor], None, payload, None, [str(tmp_path)])
    expected_file = "single_00001_.psd" if kind == "flat" else "single_1_00001_.psd"
    assert _file_names(tmp_path) == [expected_file]
    assert len(result.ui.results) == 1
    size, layers = _read_layers(tmp_path / expected_file)
    actual = [(row["name"], row["bbox"], row["pixel"]) for row in layers]
    assert (size, actual) == (
        (6, 6),
        [
            ("L2", (4, 2, 6, 4), (255, 0, 0, 255)),
            ("L1", (3, 4, 5, 6), (0, 0, 255, 255)),
            ("图层3", (0, 0, 2, 2), (0, 255, 0, 255)),
        ],
    )
    assert _layer_fields(rows) == snapshot


def test_review2_legacy_plain_sequence_retains_fallback(tmp_path):
    """69a1cd1 的宿主单一普通序列按索引切片，第三批回退第一项。"""
    red, blue = _rgb_batch((1, 0, 0)), _rgb_batch((0, 0, 1))
    masks = torch.stack([torch.full((2, 2), 0.25), torch.full((2, 2), 0.75)])
    sentinel = {LAYER_BATCHES_KEY: [[], [], []]}
    result = SavePSD.execute(["seq"], [[red, blue]], [masks], [sentinel], None, [str(tmp_path)])
    assert len(result.ui.results) == 3
    for index, expected in enumerate([(255, 0, 0, 63), (0, 0, 255, 191), (255, 0, 0, 63)], 1):
        _, rows = _read_layers(tmp_path / f"seq_{index}_00001_.psd")
        assert [row["pixel"] for row in rows] == [expected]


def test_review2_distinct_host_sources_still_require_matching_batch_count(tmp_path):
    red, blue = _rgb_batch((1, 0, 0)), _rgb_batch((0, 0, 1))
    sentinel = {LAYER_BATCHES_KEY: [[], [], []]}
    target = tmp_path / "new"
    with pytest.raises(ValueError, match=r"图像端口.*2.*3"):
        SavePSD.execute(["multi"], [red, blue], None, [sentinel], None, [str(target)])
    assert not target.exists()


@pytest.mark.parametrize("where", ["flat", "common", "second-batch"])
def test_review2_layer_with_non_tensor_image_never_disappears(tmp_path, monkeypatch, where):
    """无效 image 键值在去重前报错，即使同一文件另有正常图层。"""
    import folder_paths

    good = _box_layer("公共", (0, 1, 0))
    first = _box_layer("第一批", (1, 0, 0))
    invalid = _box_layer("无效", (0, 0, 1))
    invalid["image"] = "bad" if where == "second-batch" else None
    sources = {
        "flat": [[good, invalid]],
        "common": [[invalid], {LAYER_BATCHES_KEY: [[good], [first]]}],
        "second-batch": [[good], {LAYER_BATCHES_KEY: [[first], [invalid]]}],
    }[where]
    target = tmp_path / where
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(target))
    events = []

    def watch(owner, name):
        original = getattr(owner, name)

        def record(*args, **kwargs):
            events.append(name)
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, record)

    watch(folder_paths, "get_save_image_path")
    for name in ("build_nested_image", "build_psd_object", "write_psd_file", "render_preview", "save_preview_png"):
        watch(save_module, name)
    output_path = "" if where == "second-batch" else str(target)
    error = None
    try:
        SavePSD.execute(["invalid"], None, None, sources, None, [output_path])
    except ValueError as exc:
        error = str(exc)
    assert not events and not target.exists(), (events, list(target.glob("*")), error)
    assert error and "图层端口" in error and "第" in error, error


@pytest.mark.parametrize("where", ["direct-sentinel", "multi-sentinel"])
def test_review2_non_tensor_image_rejected_in_sentinel_paths(tmp_path, monkeypatch, where):
    import folder_paths

    good = _box_layer("正常", (0, 1, 0))
    invalid = _box_layer("无效", (0, 0, 1))
    invalid["image"] = None
    if where == "direct-sentinel":
        sources = [{LAYER_BATCHES_KEY: [[good, invalid]]}]
    else:
        sources = [
            [good],
            {LAYER_BATCHES_KEY: [[good]]},
            {LAYER_BATCHES_KEY: [[good], [invalid]]},
        ]
    target = tmp_path / where
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(target))
    events = []

    def watch(owner, name):
        original = getattr(owner, name)

        def record(*args, **kwargs):
            events.append(name)
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, record)

    watch(folder_paths, "get_save_image_path")
    for name in ("build_nested_image", "build_psd_object", "write_psd_file", "render_preview", "save_preview_png"):
        watch(save_module, name)
    error = None
    try:
        SavePSD.execute(["invalid"], None, None, sources, None, [""])
    except ValueError as exc:
        error = str(exc)
    assert not events and not target.exists(), (events, list(target.glob("*")), error)
    assert error and "图层端口" in error and "第" in error, error


def test_review2_plain_sequence_fewer_target_batches_fails_before_writing(tmp_path):
    red, blue = _rgb_batch((1, 0, 0)), _rgb_batch((0, 0, 1))
    masks = torch.stack([torch.full((2, 2), 0.25), torch.full((2, 2), 0.75)])
    target = tmp_path / "seq-one"
    with pytest.raises(ValueError, match=r"图像端口.*2.*1"):
        SavePSD.execute(["seq"], [[red, blue]], [masks], [{LAYER_BATCHES_KEY: [[]]}], None, [str(target)])
    assert not target.exists()
