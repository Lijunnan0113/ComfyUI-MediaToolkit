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
