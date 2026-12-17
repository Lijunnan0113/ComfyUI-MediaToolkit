"""PSD 图层协议与共享 helper 的单元测试（2026-12-13-migrate-haigc-psd）。"""

import pytest
import torch
from mediatoolkit.core.psd_layers import (
    LAYER_BATCHES_KEY,
    extract_units,
    hex_to_rgb,
    make_spacer_layer,
    normalize_layer_copy,
    slice_mask_for_index,
    unwrap_image_dual_mode,
    unwrap_link_input,
)


def _layer(name="图层1", batch_index=None, **overrides):
    base = {
        "__haigc_layer_uid": "u" + name,
        "image": torch.zeros((4, 3, 3)),
        "mask": None,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": 0,
        "y": 0,
        "width": 3,
        "height": 4,
    }
    if batch_index is not None:
        base["batch_index"] = batch_index
    base.update(overrides)
    return base


def test_extract_units_from_sentinel_dict():
    data = {LAYER_BATCHES_KEY: [[_layer("a")], [_layer("b"), _layer("c")]]}
    units = extract_units(data)
    assert len(units) == 2
    assert len(units[0]) == 1 and len(units[1]) == 2


def test_extract_units_from_flat_list_splits_by_batch_index():
    data = [_layer("a", batch_index=1), _layer("b", batch_index=0), _layer("c", batch_index=1)]
    units = extract_units(data)
    assert len(units) == 2
    assert [layer["name"] for layer in units[0]] == ["b"]
    assert [layer["name"] for layer in units[1]] == ["a", "c"]


def test_extract_units_flat_without_batch_index_is_single_unit():
    data = [_layer("a"), _layer("b")]
    units = extract_units(data)
    assert len(units) == 1 and len(units[0]) == 2


def test_extract_units_empty_and_invalid_inputs():
    assert extract_units(None) == []
    assert extract_units([]) == []
    assert extract_units("not-a-list") == []


def test_unwrap_link_input_takes_first_and_empty_returns_none():
    assert unwrap_link_input(["x"]) == "x"
    assert unwrap_link_input(["x", "y"]) == "x"  # 共享 helper 保持取首项；SavePSD 有效载荷由准备层识别
    assert unwrap_link_input([]) is None
    assert unwrap_link_input("raw") == "raw"


def test_unwrap_image_dual_mode_tensor_vs_list():
    batch = torch.zeros((3, 8, 6, 3))
    images, size, is_list = unwrap_image_dual_mode([batch])
    assert size == 3 and not is_list

    items = [torch.zeros((1, 8, 6, 3)), torch.zeros((1, 5, 5, 3))]
    images, size, is_list = unwrap_image_dual_mode(items)
    assert size == 2 and is_list


def test_slice_mask_for_index_broadcast_and_fallback():
    mask = torch.zeros((3, 10, 10))
    assert slice_mask_for_index(mask, 2).shape == (10, 10)
    # 冻结缺陷：批次不足回退第 0 项
    fallback = slice_mask_for_index(mask, 9)
    assert fallback.shape == (10, 10) and torch.equal(fallback, mask[0])
    assert slice_mask_for_index(None, 0) is None


def test_normalize_layer_copy_fills_missing_size():
    layer = _layer()
    layer["image"] = torch.zeros((7, 5, 3))
    del layer["width"], layer["height"]
    normalized = normalize_layer_copy(layer)
    assert normalized["width"] == 5 and normalized["height"] == 7
    assert layer.get("width") is None  # 不修改原 dict


def test_make_spacer_layer_shape_and_keys():
    spacer = make_spacer_layer("Spacing 1", 0, 8, 10, 2, (255, 0, 0))
    assert spacer["image"].shape == (2, 10, 3)
    assert spacer["opacity"] == 255 and spacer["blend_mode"] == "normal"
    assert "batch_index" not in spacer  # 间隔层无 batch_index（冻结协议）


def test_hex_to_rgb_variants():
    assert hex_to_rgb("#FF0000") == (255, 0, 0)
    assert hex_to_rgb("00FF00") == (0, 255, 0)
    assert hex_to_rgb("#FFF") is None
    assert hex_to_rgb("#ZZZZZZ") is None
    assert hex_to_rgb("") is None


def test_psd_layers_custom_type_io_string():
    from mediatoolkit.core.psd_layers import PSD_BG_CONFIG, PSD_IMAGE_STACK, PSD_LAYERS

    for custom, expected in ((PSD_LAYERS, "PSD_LAYERS"), (PSD_BG_CONFIG, "HAIGC_BG_CONFIG"), (PSD_IMAGE_STACK, "HAIGC_IMAGE_STACK")):
        assert custom.Input("x").get_io_type() == expected
        assert custom.Output("x").get_io_type() == expected


@pytest.mark.parametrize("mode,kind", [("所有单元合成", "all"), ("单个单元合成", "each"), ("批次展开为图层", "other")])
def test_build_psd_layers_mode_normalization_contract(mode, kind):
    from mediatoolkit.nodes.psd.build_psd_layers import MODE_ALL_ALIASES, MODE_EACH_ALIASES

    if kind == "all":
        assert mode in MODE_ALL_ALIASES
    elif kind == "each":
        assert mode in MODE_EACH_ALIASES
    else:
        assert mode not in MODE_ALL_ALIASES and mode not in MODE_EACH_ALIASES


def test_build_psd_layers_plain_list_flat_output():
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers

    image = [torch.zeros((1, 4, 3, 3)), torch.zeros((1, 2, 5, 3))]
    output = BuildPSDLayers.execute(image, "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True)
    layers = output.result[0]
    assert len(layers) == 2
    assert all("__haigc_layer_uid" in layer and layer["opacity"] == 255 for layer in layers)


def test_build_psd_layers_each_mode_returns_sentinel():
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers

    image = torch.zeros((2, 4, 3, 3))
    output = BuildPSDLayers.execute(image, "单个单元合成", 100, "正常", "向下", 0, "#FFFFFF", True)
    sentinel = output.result[0]
    assert isinstance(sentinel, dict) and LAYER_BATCHES_KEY in sentinel
    assert len(sentinel[LAYER_BATCHES_KEY]) == 2


def test_build_psd_layers_spacing_inserts_spacers():
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers

    image = [torch.zeros((1, 4, 3, 3)), torch.zeros((1, 4, 3, 3))]
    output = BuildPSDLayers.execute(image, "所有单元合成", 100, "正常", "向下", 10, "#FF0000", True)
    layers = output.result[0]
    names = [layer["name"] for layer in layers]
    assert sum(1 for n in names if n.startswith("Spacing")) == 1
    assert layers[-1]["y"] == 14  # 首层高4 + 间距10


def test_combine_psd_units_freezes_intra_unit_offset_zeroing():
    from mediatoolkit.nodes.psd.combine_psd_units import CombinePSDUnits

    data = [
        _layer("a", batch_index=0, x=5, y=7),
        _layer("b", batch_index=1, x=0, y=0),
    ]
    output = CombinePSDUnits.execute([data], "向下", 0, "#FFFFFF")
    merged = output.result[0]
    # 冻结缺陷：单元内 x/y 归零
    assert merged[0]["x"] == 0 and merged[0]["y"] == 0


def test_iterate_psd_layers_metadata_forms():
    from mediatoolkit.nodes.psd.iterate_psd_layers import IteratePSDLayers

    image = [torch.zeros((1, 10, 10, 3))]
    # 2026-12-16 认可契约：JSON 对象元数据撞 isinstance(parsed, list) 守卫，不裁剪
    object_meta = ['{"width": 3, "height": 4}']
    result = IteratePSDLayers.execute(image, object_meta).result[0]
    assert result[0].shape == (1, 10, 10, 3)
    # 有效 JSON 数组元数据触发裁剪（旧测试只测对象形态，未覆盖此行为）
    array_meta = ['[{"width": 4, "height": 3}]']
    cropped = IteratePSDLayers.execute(image, array_meta).result[0]
    assert cropped[0].shape == (1, 3, 4, 3)
    # 真实 PSD 直连、多图层与缺失/损坏元数据见 test_psd_iterate_layers.py


def test_filter_psd_layers_select_and_empty_result():
    from mediatoolkit.nodes.psd.filter_psd_layers import FilterPSDLayers

    images = [torch.zeros((1, 4, 4, 3)), torch.zeros((1, 8, 8, 3)), torch.zeros((1, 2, 2, 3))]
    output = FilterPSDLayers.execute(images, "1, 3", 0, 0, 0, 0, False)
    filtered = output.result[0]
    assert len(filtered) == 2
    assert filtered[0].shape == (1, 4, 4, 3)

    empty = FilterPSDLayers.execute(images, "2", 100, 100, 0, 0, False)
    assert empty.result[0][0].shape == (1, 1, 1, 3)
    assert empty.result[1] == "[]"


def test_psd_background_outputs_config_dict():
    from mediatoolkit.nodes.psd.psd_background import PSDBackground

    output = PSDBackground.execute("#FFFFFF", 100, True, "背景适应图层(居中)", None)
    config = output.result[0]
    assert config == {"image": None, "color": "#FFFFFF", "opacity": 100, "locked": True, "adapt_mode": "背景适应图层(居中)"}


def test_connect_psd_images_chain_accumulates():
    from mediatoolkit.nodes.psd.psd_image_sequence import ConnectPSDImages as Node
    from mediatoolkit.nodes.psd.psd_image_sequence import ImageBatchList, NamedImageList

    first = Node.execute([torch.zeros((1, 4, 3, 3))], ["首层"], None)
    sequence, chain = first.result
    assert isinstance(sequence, NamedImageList) and sequence.names == ["首层"]
    assert isinstance(chain, ImageBatchList)

    second = Node.execute([torch.zeros((1, 2, 3, 3))], ["次层"], [chain])
    sequence2, _ = second.result
    assert len(sequence2) == 2
    assert sequence2.names == ["首层", "次层"]


def test_prompt_batch_queue_split_filter_and_input_fingerprint():
    from mediatoolkit.nodes.workflow.prompt_batch_queue import PromptBatchQueue

    output = PromptBatchQueue.execute("a\n\nb\nc", "按段落分割", "---", True, True, False, 0, "", "", 0)
    prompts, total, _ = output.result
    # 按段落（双换行）分割：a | b\nc；跳过空白与去空格不影响；两项保留
    assert prompts == ["a", "b\nc"] and total == 2

    fingerprint = PromptBatchQueue.fingerprint_inputs("x", "按行分割", "---", True, True, False, 5, "p", "s", 3)
    # 稳定指纹覆盖全部十个输入：原先忽略的分割/过滤/顺序/种子/前后缀/最少字符数变化均会改变结果
    assert fingerprint == PromptBatchQueue.fingerprint_inputs("x", "按行分割", "---", True, True, False, 5, "p", "s", 3)
    assert fingerprint != PromptBatchQueue.fingerprint_inputs(
        "x", "按分隔符分割", "??", False, False, True, 5, "other", "other", 3
    )


def test_prompt_batch_queue_empty_sentinel():
    from mediatoolkit.nodes.workflow.prompt_batch_queue import PromptBatchQueue

    output = PromptBatchQueue.execute("  \n  ", "按行分割", "---", True, True, False, 0, "", "", 0)
    assert output.result[0] == ["无有效提示词"] and output.result[1] == 0


def test_save_psd_output_path_custom_directory(tmp_path, monkeypatch):
    """非空 output_path：绕过 output 目录，目录自动创建，仅 PSD 落在指定路径，不生成 PNG 预览。"""
    import sys

    sys.path.insert(0, "tests")

    import sdk_harness  # noqa: F401
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
    from mediatoolkit.nodes.psd.save_psd import SavePSD

    target = tmp_path / "自定义目录"
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path / "unused_output"))
    image = [torch.zeros((1, 8, 6, 3))]
    layers = BuildPSDLayers.execute(image, "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    SavePSD.execute("路径测试", None, None, [layers], None, str(target))
    files = sorted(p.name for p in target.iterdir())
    assert any(f.endswith(".psd") for f in files) and not any(f.endswith(".png") for f in files)


def test_save_psd_output_path_batched_custom_directory_no_preview(tmp_path, monkeypatch):
    """多批次 + 自定义路径：每批仅写 PSD，不生成 PNG 预览。"""
    import sys

    sys.path.insert(0, "tests")

    import folder_paths
    import sdk_harness  # noqa: F401
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
    from mediatoolkit.nodes.psd.save_psd import SavePSD

    target = tmp_path / "批次目录"
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path / "unused_output"))
    image = [torch.zeros((2, 4, 4, 3))]
    layers = BuildPSDLayers.execute(image, "单个单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    SavePSD.execute("批次路径", None, None, [layers], None, str(target))
    files = sorted(p.name for p in target.iterdir())
    assert len([f for f in files if f.endswith(".psd")]) == 2 and not any(f.endswith(".png") for f in files)


def test_save_psd_output_path_date_variable(tmp_path, monkeypatch):
    """%date 变量替换后落盘。"""
    import sys

    sys.path.insert(0, "tests")
    import time as _time

    import folder_paths
    import sdk_harness  # noqa: F401
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
    from mediatoolkit.nodes.psd.save_psd import SavePSD

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path / "unused_output"))
    image = [torch.zeros((1, 4, 4, 3))]
    layers = BuildPSDLayers.execute(image, "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    dated_root = tmp_path / "dated"
    SavePSD.execute("日期测试", None, None, [layers], None, str(dated_root / "%date"))
    expected = dated_root / _time.strftime("%Y-%m-%d")
    assert expected.is_dir() and any(expected.iterdir())


def test_save_psd_output_path_empty_keeps_host_output(tmp_path, monkeypatch):
    """留空 output_path：写宿主 output 目录（现状不变）。"""
    import sys

    sys.path.insert(0, "tests")
    import sdk_harness  # noqa: F401
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
    from mediatoolkit.nodes.psd.save_psd import SavePSD

    host_output = tmp_path / "host_output"
    host_output.mkdir()
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host_output))
    monkeypatch.setattr(
        folder_paths,
        "get_save_image_path",
        lambda prefix, output_dir, w=0, h=0: (str(host_output), prefix, 1, "", prefix),
    )
    image = [torch.zeros((1, 4, 4, 3))]
    layers = BuildPSDLayers.execute(image, "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    SavePSD.execute("宿主输出", None, None, [layers], None, "")
    files = sorted(p.name for p in host_output.iterdir())
    assert any(f.endswith(".psd") for f in files) and any(f.endswith(".png") for f in files)


def test_save_psd_output_path_uncreatable_fails(tmp_path, monkeypatch):
    """不可创建路径：中文 ValueError，不静默回退。"""
    import sys

    sys.path.insert(0, "tests")
    import folder_paths
    import pytest
    import sdk_harness  # noqa: F401
    from mediatoolkit.nodes.psd.save_psd import SavePSD

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path / "unused_output"))
    blocker = tmp_path / "blocker_file"
    blocker.write_text("占位文件，同名目录无法创建", encoding="utf-8")
    with pytest.raises(ValueError, match="输出路径无法创建"):
        SavePSD.execute("失败测试", None, None, None, None, str(blocker / "子目录"))


def test_save_psd_accepts_host_list_wrapped_widgets(tmp_path, monkeypatch):
    """缺陷回归（2026-12-14 用户宿主实测）：is_input_list 节点的 widget 以 [值] 包装到达。

    宿主 INPUT_IS_LIST 下 SDK get_input_data 把 widget 值统一包装为 [值]
    （execution.py:194-195），旧实现先 validate_parameters 后解包，STRING 校验
    撞上包装形态，任何前缀填写都误报「文件名前缀必须是文本」。正确规则与
    iterate/filter/sequence 一致：先解包 widget 标量再进入 schema 校验。
    """
    import sys

    sys.path.insert(0, "tests")

    import folder_paths
    import sdk_harness  # noqa: F401
    from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
    from mediatoolkit.nodes.psd.save_psd import SavePSD

    host_output = tmp_path / "host_output"
    host_output.mkdir()
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(host_output))
    monkeypatch.setattr(
        folder_paths,
        "get_save_image_path",
        lambda prefix, output_dir, w=0, h=0: (str(host_output), prefix, 1, "", prefix),
    )
    image_tensor = torch.zeros((1, 4, 4, 3))
    layers = BuildPSDLayers.execute([image_tensor], "所有单元合成", 100, "正常", "向下", 0, "#FFFFFF", True).result[0]
    SavePSD.execute(["宿主形态"], [image_tensor], [None], [layers], [None], [""])
    files = sorted(p.name for p in host_output.iterdir())
    assert any(f.endswith(".psd") for f in files) and any(f.endswith(".png") for f in files)


def test_combine_psd_units_accepts_host_list_wrapped_widgets():
    """同序缺陷第二处：合并PSD单元 widget 校验同样在解包前执行。

    宿主形态下旧实现误报「排版方式必须从已声明选项中选择」。
    """
    from mediatoolkit.nodes.psd.combine_psd_units import CombinePSDUnits

    data = [_layer("a", batch_index=0), _layer("b", batch_index=1)]
    output = CombinePSDUnits.execute([data], ["向下"], [0], ["#FFFFFF"])
    merged = output.result[0]
    assert len(merged) == 2


def test_filter_psd_layers_accepts_host_list_wrapped_widgets():
    """同序缺陷第三处：过滤PSD图层把解包值赋给新变量 selected_indices，
    locals() 里原参数 select_indices 仍是包装 list，宿主形态误报「选择索引必须是文本」。
    """
    from mediatoolkit.nodes.psd.filter_psd_layers import FilterPSDLayers

    images = [torch.zeros((1, 4, 4, 3)), torch.zeros((1, 8, 8, 3)), torch.zeros((1, 2, 2, 3))]
    output = FilterPSDLayers.execute(images, ["1, 3"], [0], [0], [0], [0], [False])
    filtered = output.result[0]
    assert len(filtered) == 2
    assert filtered[0].shape == (1, 4, 4, 3)
