"""NB-03 BuildPSDLayers 行为基线：字面几何、命名、分组、掩码对应与来源/布局分支。"""

import pytest
import torch
from mediatoolkit.core.psd_layers import LAYER_BATCHES_KEY
from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
from mediatoolkit.nodes.psd.psd_image_sequence import ConnectPSDImages


def _image(height, width, value):
    return torch.full((1, height, width, 3), float(value), dtype=torch.float32)


def _summary(layers):
    return [
        (
            layer["name"],
            layer["x"],
            layer["y"],
            layer["width"],
            layer["height"],
            layer.get("batch_index"),
            layer.get("layer_order"),
        )
        for layer in layers
    ]


def test_positive_and_negative_spacing_geometry():
    a = _image(4, 3, 0.2)
    b = _image(2, 5, 0.8)
    positive = BuildPSDLayers.execute(
        [a, b], "所有单元合成", 100, "正常", "向下", 2, "#FF0000", False
    ).result[0]
    assert _summary(positive) == [
        ("图层1", 0, 0, 3, 4, 0, 0),
        ("Spacing 1", 0, 4, 5, 2, None, None),
        ("图层1", 0, 6, 5, 2, 1, 0),
    ]
    spacer = positive[1]
    assert spacer["opacity"] == 255 and spacer["blend_mode"] == "normal" and spacer["mask"] is None
    assert torch.all(spacer["image"][..., 0] == 1.0)
    assert torch.all(spacer["image"][..., 1] == 0.0)
    assert "batch_index" not in spacer and "layer_order" not in spacer

    negative = BuildPSDLayers.execute(
        [a, b], "所有单元合成", 100, "正常", "向下", -1, "#FF0000", False
    ).result[0]
    assert _summary(negative) == [
        ("图层1", 0, 0, 3, 4, 0, 0),
        ("图层1", 0, 3, 5, 2, 1, 0),
    ]


def test_named_sequence_and_plain_list_keep_distinct_scaling():
    a = _image(4, 3, 0.2)
    b = _image(2, 5, 0.8)
    plain = BuildPSDLayers.execute(
        [a, b], "所有单元合成", 100, "正常", "向下", 0, "#FF0000", True
    ).result[0]
    assert _summary(plain) == [
        ("图层1", 0, 0, 3, 4, 0, 0),
        ("图层1", 0, 4, 5, 2, 1, 0),
    ]

    _, chain = ConnectPSDImages.execute([a], ["甲"], None).result
    sequence, _ = ConnectPSDImages.execute([b], ["乙"], [chain]).result
    assert sequence.names == ["甲", "乙"]
    named = BuildPSDLayers.execute(
        sequence, "所有单元合成", 100, "正常", "向下", 0, "#FF0000", True
    ).result[0]
    assert _summary(named) == [
        ("甲", 0, 0, 3, 4, None, 0),
        ("乙", 0, 4, 3, 1, None, 1),
    ]


def test_grouping_and_mask_correspondence():
    image = torch.zeros((2, 4, 3, 3), dtype=torch.float32)
    image[1] = 1.0
    mask = torch.zeros((2, 4, 3), dtype=torch.float32)
    mask[0] = 0.25
    mask[1] = 0.75

    all_layers = BuildPSDLayers.execute(
        image, "所有单元合成", 100, "正常", "向下", 0, "#FF0000", False, mask
    ).result[0]
    assert _summary(all_layers) == [
        ("图层1", 0, 0, 3, 4, 0, 0),
        ("图层1", 0, 4, 3, 4, 1, 0),
    ]
    assert all(layer["opacity"] == 255 for layer in all_layers)
    assert torch.equal(all_layers[0]["image"], torch.zeros(4, 3, 3))
    assert torch.equal(all_layers[1]["image"], torch.ones(4, 3, 3))
    assert torch.equal(all_layers[0]["mask"], torch.full((4, 3), 0.25))
    assert torch.equal(all_layers[1]["mask"], torch.full((4, 3), 0.75))

    expanded = BuildPSDLayers.execute(
        image, "批次展开为图层", 100, "正常", "向下", 0, "#FF0000", False, mask
    ).result[0]
    assert _summary(expanded) == [
        ("图层1 1", 0, 0, 3, 4, None, 0),
        ("图层1 2", 0, 4, 3, 4, None, 1),
    ]
    assert torch.equal(expanded[0]["mask"], torch.full((4, 3), 0.25))
    assert torch.equal(expanded[1]["mask"], torch.full((4, 3), 0.75))

    each = BuildPSDLayers.execute(
        image, "单个单元合成", 100, "正常", "向下", 0, "#FF0000", False, mask
    ).result[0]
    assert isinstance(each, dict) and LAYER_BATCHES_KEY in each
    batches = each[LAYER_BATCHES_KEY]
    assert [len(batch) for batch in batches] == [1, 1]
    for batch, expected_mask, expected_image in (
        (batches[0][0], 0.25, 0.0),
        (batches[1][0], 0.75, 1.0),
    ):
        assert batch["name"] == "图层1" and batch["opacity"] == 255
        assert "batch_index" not in batch and "layer_order" not in batch
        assert torch.equal(batch["mask"], torch.full((4, 3), expected_mask))
        assert torch.equal(batch["image"], torch.full((4, 3, 3), expected_image))


@pytest.mark.parametrize(
    "layout, expected",
    [
        (
            "向右",
            [
                ("图层1", 0, 0, 3, 4, 0, 0),
                ("Spacing 1", 3, 0, 2, 4, None, None),
                ("图层1", 5, 0, 5, 2, 1, 0),
            ],
        ),
        (
            "向左",
            [
                ("图层1", 0, 0, 3, 4, 0, 0),
                ("Spacing 1", -2, 0, 2, 4, None, None),
                ("图层1", -7, 0, 5, 2, 1, 0),
            ],
        ),
        (
            "向下",
            [
                ("图层1", 0, 0, 3, 4, 0, 0),
                ("Spacing 1", 0, 4, 5, 2, None, None),
                ("图层1", 0, 6, 5, 2, 1, 0),
            ],
        ),
        (
            "向上",
            [
                ("图层1", 0, 0, 3, 4, 0, 0),
                ("Spacing 1", 0, -2, 5, 2, None, None),
                ("图层1", 0, -4, 5, 2, 1, 0),
            ],
        ),
        (
            "叠加",
            [
                ("图层1", 0, 0, 3, 4, 0, 0),
                ("图层1", 0, 0, 5, 2, 1, 0),
            ],
        ),
    ],
)
def test_layout_geometry(layout, expected):
    a = _image(4, 3, 0.2)
    b = _image(2, 5, 0.8)
    layers = BuildPSDLayers.execute(
        [a, b], "所有单元合成", 100, "正常", layout, 2, "#FF0000", False
    ).result[0]
    assert _summary(layers) == expected


def test_spacer_names_skip_numbering_and_layer_order_swap_baseline():
    image = _image(4, 3, 0.2)
    layers = BuildPSDLayers.execute(
        [image, image, image], "所有单元合成", 100, "正常", "向下", 4, "#FF0000", False
    ).result[0]
    assert [layer["name"] for layer in layers] == ["图层1", "Spacing 1", "图层1", "Spacing 3", "图层1"]
    assert [layer["y"] for layer in layers] == [0, 4, 8, 12, 16]

    # 多来源多批次：batch_index=s_idx, layer_order=b；不插入间隔层
    a = torch.zeros((2, 4, 3, 3))
    a[1] = 1.0
    b = torch.zeros((2, 2, 5, 3))
    multi = BuildPSDLayers.execute(
        [a, b], "所有单元合成", 100, "正常", "向下", 0, "#FF0000", False
    ).result[0]
    assert _summary(multi) == [
        ("图层1", 0, 0, 3, 4, 0, 0),
        ("图层1", 0, 4, 3, 4, 0, 1),
        ("图层2", 0, 0, 5, 2, 1, 0),
        ("图层2", 0, 2, 5, 2, 1, 1),
    ]
    assert all(not layer["name"].startswith("Spacing") for layer in multi)


def test_multisource_layout_uses_spacing_without_spacer_layers():
    a = torch.zeros((2, 4, 3, 3))
    b = torch.zeros((2, 2, 5, 3))
    layers = BuildPSDLayers.execute(
        [a, b], "所有单元合成", 100, "正常", "向下", 2, "#FF0000", False
    ).result[0]
    assert _summary(layers) == [
        ("图层1", 0, 0, 3, 4, 0, 0),
        ("图层1", 0, 6, 3, 4, 0, 1),
        ("图层2", 0, 0, 5, 2, 1, 0),
        ("图层2", 0, 4, 5, 2, 1, 1),
    ]


def test_mask_shortage_falls_back_to_first_mask():
    image = torch.zeros((2, 4, 3, 3))
    image[1] = 1.0
    mask = torch.full((1, 4, 3), 0.25)
    layers = BuildPSDLayers.execute(
        image, "所有单元合成", 100, "正常", "向下", 0, "#FF0000", False, mask
    ).result[0]
    assert [float(layer["mask"].mean()) for layer in layers] == [0.25, 0.25]


def test_opacity_percent_truncates_to_byte():
    layer = BuildPSDLayers.execute(
        [_image(4, 3, 0.2)], "所有单元合成", 50, "正常", "向下", 0, "#FFFFFF", True
    ).result[0][0]
    assert layer["opacity"] == 127


def test_undeclared_mode_alias_is_rejected():
    with pytest.raises(ValueError, match="每批合成方式"):
        BuildPSDLayers.execute(
            [_image(4, 3, 0.2)], "所有单元合成PSD", 100, "正常", "向下", 0, "#FFFFFF", True
        )


def test_build_does_not_query_host_output_directory(monkeypatch):
    import folder_paths

    def boom(*args, **kwargs):
        raise AssertionError("构建图层不应访问宿主输出目录")

    monkeypatch.setattr(folder_paths, "get_output_directory", boom)
    monkeypatch.setattr(folder_paths, "get_save_image_path", boom)
    layers = BuildPSDLayers.execute(
        [_image(4, 3, 0.2), _image(2, 5, 0.8)], "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True
    ).result[0]
    assert len(layers) == 2


def _gradient_pair():
    first_single = torch.arange(12, dtype=torch.float32).reshape(4, 3) / 11.0
    second_single = torch.arange(10, dtype=torch.float32).reshape(2, 5) / 9.0
    first_image = first_single.unsqueeze(0).unsqueeze(-1).expand(1, 4, 3, 3).contiguous()
    second_image = second_single.unsqueeze(0).unsqueeze(-1).expand(1, 2, 5, 3).contiguous()
    masks = [(1.0 - first_single).unsqueeze(0), (1.0 - second_single).unsqueeze(0)]
    return first_image, second_image, masks


def _named_sequence(first_image, second_image):
    _, chain = ConnectPSDImages.execute([first_image], ["甲"], None).result
    sequence, _ = ConnectPSDImages.execute([second_image], ["乙"], [chain]).result
    return sequence


def test_named_sequence_down_resize_image_and_mask_numeric_baseline():
    first_image, second_image, masks = _gradient_pair()
    layers = BuildPSDLayers.execute(
        _named_sequence(first_image, second_image), "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True, masks
    ).result[0]
    assert _summary(layers) == [("甲", 0, 0, 3, 4, None, 0), ("乙", 0, 4, 3, 1, None, 1)]
    assert torch.equal(layers[0]["image"], first_image[0])
    assert torch.equal(layers[0]["mask"], masks[0][0])

    expected_image = torch.tensor([17 / 54, 27 / 54, 37 / 54], dtype=torch.float32)
    expected_mask = torch.tensor([37 / 54, 27 / 54, 17 / 54], dtype=torch.float32)
    resized_image, resized_mask = layers[1]["image"], layers[1]["mask"]
    assert resized_image.shape == (1, 3, 3) and resized_mask.shape == (1, 3)
    assert resized_image.dtype == torch.float32 and resized_image.device.type == "cpu"
    assert resized_mask.dtype == torch.float32 and resized_mask.device.type == "cpu"
    for channel in range(3):
        assert torch.allclose(resized_image[0, :, channel], expected_image, rtol=0, atol=1e-6)
    assert torch.allclose(resized_mask[0], expected_mask, rtol=0, atol=1e-6)
    # 图像与掩码空间对应：反向渐变掩码在缩放后仍为 1 - 图像单通道
    assert torch.allclose(resized_mask[0], 1.0 - resized_image[0, :, 0], rtol=0, atol=1e-6)


def test_named_sequence_overlap_resize_image_and_mask_numeric_baseline():
    first_image, second_image, masks = _gradient_pair()
    layers = BuildPSDLayers.execute(
        _named_sequence(first_image, second_image), "所有单元合成", 100, "正常", "叠加", 0, "#FFFFFF", True, masks
    ).result[0]
    assert _summary(layers) == [("甲", 0, 0, 3, 4, None, 0), ("乙", 0, 0, 3, 4, None, 1)]
    expected = torch.tensor(
        [4 / 108, 24 / 108, 44 / 108, 19 / 108, 39 / 108, 59 / 108, 49 / 108, 69 / 108, 89 / 108, 64 / 108, 84 / 108, 104 / 108],
        dtype=torch.float32,
    ).reshape(4, 3)
    resized_image, resized_mask = layers[1]["image"], layers[1]["mask"]
    assert resized_image.shape == (4, 3, 3) and resized_mask.shape == (4, 3)
    assert resized_image.dtype == torch.float32 and resized_image.device.type == "cpu"
    assert resized_mask.dtype == torch.float32 and resized_mask.device.type == "cpu"
    for channel in range(3):
        assert torch.allclose(resized_image[..., channel], expected, rtol=0, atol=1e-6)
    assert torch.allclose(resized_mask, 1.0 - expected, rtol=0, atol=1e-6)


def test_plain_list_batch_expand_scales_but_all_mode_does_not():
    first_image, second_image, masks = _gradient_pair()
    expanded = BuildPSDLayers.execute(
        [first_image, second_image], "批次展开为图层", 100, "正常", "向下", 0, "#FFFFFF", True, masks
    ).result[0]
    assert _summary(expanded) == [("图层1 1", 0, 0, 3, 4, None, 0), ("图层1 2", 0, 4, 3, 1, None, 1)]
    assert torch.allclose(
        expanded[1]["image"][0, :, 0],
        torch.tensor([17 / 54, 27 / 54, 37 / 54], dtype=torch.float32),
        rtol=0,
        atol=1e-6,
    )
    assert torch.allclose(
        expanded[1]["mask"][0],
        torch.tensor([37 / 54, 27 / 54, 17 / 54], dtype=torch.float32),
        rtol=0,
        atol=1e-6,
    )

    flat = BuildPSDLayers.execute(
        [first_image, second_image], "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True, masks
    ).result[0]
    assert _summary(flat) == [("图层1", 0, 0, 3, 4, 0, 0), ("图层1", 0, 4, 5, 2, 1, 0)]
    assert torch.equal(flat[1]["image"], second_image[0])
    assert torch.equal(flat[1]["mask"], masks[1][0])


def test_named_sequence_each_mode_keeps_original_size():
    first_image, second_image, _ = _gradient_pair()
    sentinel = BuildPSDLayers.execute(
        _named_sequence(first_image, second_image), "单个单元合成", 100, "正常", "向下", 0, "#FFFFFF", True
    ).result[0]
    batches = sentinel[LAYER_BATCHES_KEY]
    assert len(batches) == 1 and len(batches[0]) == 2
    assert _summary(batches[0]) == [("甲", 0, 0, 3, 4, None, None), ("乙", 0, 0, 5, 2, None, None)]
    assert torch.equal(batches[0][0]["image"], first_image[0])
    assert torch.equal(batches[0][1]["image"], second_image[0])


def test_multi_source_batch_expand_inserts_spacers():
    first = torch.zeros((2, 4, 3, 3))
    second = torch.zeros((2, 2, 5, 3))
    layers = BuildPSDLayers.execute(
        [first, second], "批次展开为图层", 100, "正常", "向下", 2, "#FF0000", False
    ).result[0]
    assert _summary(layers) == [
        ("图层1 1", 0, 0, 3, 4, None, 0),
        ("Spacing 1", 0, 4, 3, 2, None, None),
        ("图层1 2", 0, 6, 3, 4, None, 1),
        ("Spacing 3", 0, 10, 5, 2, None, None),
        ("图层1 3", 0, 12, 5, 2, None, 2),
        ("Spacing 5", 0, 14, 5, 2, None, None),
        ("图层1 4", 0, 16, 5, 2, None, 3),
    ]


def test_core_build_layers_matches_node_output():
    from mediatoolkit.core import psd_build

    first_image, second_image, masks = _gradient_pair()
    sequence = _named_sequence(first_image, second_image)
    node_layers = BuildPSDLayers.execute(
        sequence, "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True, masks
    ).result[0]
    core_layers = psd_build.build_layers(
        sequence,
        list(sequence.names),
        masks,
        mode=psd_build.MODE_ALL,
        opacity=100,
        blend_mode="正常",
        layout_mode="向下",
        spacing=0,
        spacing_color="#FFFFFF",
        match_previous_size=True,
    )
    assert len(core_layers) == len(node_layers) == 2
    expected_summary = [("甲", 0, 0, 3, 4, None, 0), ("乙", 0, 4, 3, 1, None, 1)]
    assert _summary(node_layers) == expected_summary
    assert _summary(core_layers) == expected_summary
    assert torch.equal(core_layers[0]["image"], first_image[0])
    assert torch.equal(core_layers[0]["mask"], masks[0][0])
    expected_image = torch.tensor([17 / 54, 27 / 54, 37 / 54], dtype=torch.float32)
    expected_mask = torch.tensor([37 / 54, 27 / 54, 17 / 54], dtype=torch.float32)
    for channel in range(3):
        assert torch.allclose(core_layers[1]["image"][0, :, channel], expected_image, rtol=0, atol=1e-6)
    assert torch.allclose(core_layers[1]["mask"][0], expected_mask, rtol=0, atol=1e-6)
    for node_layer, core_layer in zip(node_layers, core_layers):
        assert set(core_layer) == set(node_layer)
        for key in ("name", "opacity", "blend_mode", "x", "y", "width", "height", "batch_index", "layer_order"):
            if key in node_layer:
                assert core_layer[key] == node_layer[key]
        assert torch.equal(core_layer["image"], node_layer["image"])
        assert torch.equal(core_layer["mask"], node_layer["mask"])
        assert isinstance(core_layer["__haigc_layer_uid"], str) and core_layer["__haigc_layer_uid"]
    uids = [layer["__haigc_layer_uid"] for layer in core_layers + node_layers]
    assert len(set(uids)) == len(uids)
