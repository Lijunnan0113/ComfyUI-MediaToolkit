"""PSD-D3 混合模式按文件内图层名称核对。预期独立于写入器和枚举顺序。"""

import numpy as np
import pytest
import torch
from mediatoolkit.core.psd_layers import make_spacer_layer
from mediatoolkit.nodes.psd.save_psd import SavePSD
from PIL import Image
from psd_tools import PSDImage

MODES = [
    ("normal", "正常", "NORMAL"),
    ("multiply", "正片叠底", "MULTIPLY"),
    ("screen", "滤色", "SCREEN"),
    ("overlay", "叠加", "OVERLAY"),
    ("darken", "变暗", "DARKEN"),
    ("lighten", "变亮", "LIGHTEN"),
    ("color_dodge", "颜色减淡", "COLOR_DODGE"),
    ("color_burn", "颜色加深", "COLOR_BURN"),
    ("hard_light", "强光", "HARD_LIGHT"),
    ("soft_light", "柔光", "SOFT_LIGHT"),
    ("difference", "差值", "DIFFERENCE"),
    ("exclusion", "排除", "EXCLUSION"),
    ("hue", "色相", "HUE"),
    ("saturation", "饱和度", "SATURATION"),
    ("color", "颜色", "COLOR"),
    ("luminosity", "明度", "LUMINOSITY"),
]


@pytest.mark.parametrize("english,chinese,expected", MODES)
@pytest.mark.parametrize("language", ["en", "zh"])
def test_real_layer_mode(tmp_path, english, chinese, expected, language):
    mode = english if language == "en" else chinese
    row = make_spacer_layer("sample", 0, 0, 2, 2, (255, 0, 0))
    row.update(blend_mode=mode, opacity=181, mask=torch.full((2, 2), 0.5))
    SavePSD.execute(["mode"], None, None, [[row]], None, [str(tmp_path)])
    psd = PSDImage.open(tmp_path / "mode_00001_.psd")
    assert [layer.name.rstrip("\x00") for layer in psd] == ["sample"]
    layer = psd[0]
    assert layer.opacity == 181 and row["blend_mode"] == mode
    assert np.all(np.asarray(layer.topil().convert("RGBA")) == [255, 0, 0, 127])
    assert layer.blend_mode.name == expected


def test_mode_fallback_and_whitespace(tmp_path):
    cases = [(None, "NORMAL"), ("", "NORMAL"), ("  ", "NORMAL"), ("unknown", "NORMAL"),
             ("MULTIPLY", "NORMAL"), ("pass_through", "NORMAL"), (" multiply ", "MULTIPLY"), (" 滤色 ", "SCREEN")]
    rows = [make_spacer_layer(f"m{i}", i, 0, 1, 1, (0, 255, 0)) for i in range(len(cases))]
    for row, (mode, _) in zip(rows, cases):
        row["blend_mode"] = mode
    SavePSD.execute(["edge"], None, None, [rows], None, [str(tmp_path)])
    layers = PSDImage.open(tmp_path / "edge_00001_.psd")
    assert [(item.name.rstrip("\x00"), item.blend_mode.name) for item in layers] == [
        (f"m{i}", expected) for i, (_, expected) in enumerate(cases)
    ]


def test_auto_layers_and_batch_groups(tmp_path, monkeypatch):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    rows = [make_spacer_layer(f"item{i}", i, 0, 1, 1, (255, 0, 0)) for i in range(2)]
    for i, row in enumerate(rows):
        row.update(batch_index=i, blend_mode="正常")
    rows.append(make_spacer_layer("space", 2, 0, 1, 1, (0, 255, 0)))
    blue = torch.tensor([[[[0.0, 0.0, 1.0]]]])
    result = SavePSD.execute(["auto"], [blue], None, [rows], None, [""])
    assert [dict(item) for item in result.ui.results] == [
        {"filename": f"auto_00001_.{ext}", "type": "output", "subfolder": ""} for ext in ("png", "psd")
    ]
    psd = PSDImage.open(tmp_path / "auto_00001_.psd")
    assert [item.name.rstrip("\x00") for item in psd] == ["批次 1", "批次 2", "space", "图层4"]
    assert [psd[i][0].name.rstrip("\x00") for i in range(2)] == ["item0", "item1"]
    with Image.open(tmp_path / "auto_00001_.png") as preview:
        assert np.asarray(preview.convert("RGBA")).tolist() == [[[255, 0, 0, 255], [255, 0, 0, 255], [0, 255, 0, 255]]]
    assert [item.blend_mode.name for item in psd] == ["PASS_THROUGH", "PASS_THROUGH", "NORMAL", "NORMAL"]
