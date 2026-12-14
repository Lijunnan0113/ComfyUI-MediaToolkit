import importlib.util
import os
from pathlib import Path

import cv2
import folder_paths
import numpy as np
import pytest
import torch
from mediatoolkit.nodes.io.folder_image_loader import LoadImageByFolderIndex
from mediatoolkit.nodes.io.folder_lister import ListSubfolders
from mediatoolkit.nodes.io.load_rgba import LoadRGBAImage
from mediatoolkit.nodes.workflow.bool_gate import ReturnImageWhenEnabled
from mediatoolkit.nodes.workflow.bool_image_switch import SelectImageByBoolean
from mediatoolkit.nodes.workflow.bool_switch import SwitchImageWithState
from mediatoolkit.nodes.workflow.group_switch import SwitchLabeledImage
from mediatoolkit.nodes.workflow.image_detector import SelectImageWithPresence
from mediatoolkit.nodes.workflow.image_or_solid import UseImageOrSolidColor
from mediatoolkit.nodes.workflow.image_switch import SelectPresentImage
from mediatoolkit.nodes.workflow.max_int import MaxIntegers
from mediatoolkit.nodes.workflow.optional_image import MarkOptionalImage
from mediatoolkit.nodes.workflow.optional_mask import MarkOptionalMask
from mediatoolkit.nodes.workflow.priority_selection import SelectImageByPriority
from mediatoolkit.nodes.workflow.text_switch import SelectNonemptyText


@pytest.mark.parametrize(
    "node,kwargs,old_file,old_class,method",
    [
        (MaxIntegers, {"a": 0, "b": 99}, "max_int_node.py", "MaxIntNode", "get_max"),
        (SelectPresentImage, {}, "image_switch_node.py", "ImageSwitchNode", "switch"),
        (SelectImageWithPresence, {}, "image_detector_node.py", "ImageDetectorNode", "detect"),
        (MarkOptionalImage, {}, "optional_image_node.py", "OptionalImageNode", "resolve"),
        (MarkOptionalMask, {}, "optional_mask_node.py", "OptionalMaskNode", "resolve"),
        (SwitchImageWithState, {"enable": False}, "bool_switch_node.py", "BoolSwitchNode", "switch"),
        (
            SwitchLabeledImage,
            {"enable": False, "group_title": "test"},
            "group_switch_node.py",
            "GroupSwitchNode",
            "switch",
        ),
        (SelectImageByBoolean, {"switch": False}, "bool_image_switch_node.py", "BoolImageSwitchNode", "choose"),
        (ReturnImageWhenEnabled, {"enable": False}, "bool_gate_node.py", "BoolGateNode", "gate"),
        (SelectNonemptyText, {"text_b": "B", "text_a": "  "}, "text_switch_node.py", "TextSwitchNode", "choose"),
        (
            UseImageOrSolidColor,
            {"width": 2, "height": 3, "r": 50, "g": 100, "b": 200},
            "image_or_solid_node.py",
            "ImageOrSolidNode",
            "resolve",
        ),
        (SelectImageByPriority, {}, "group_sequencer_node.py", "GroupSequencerNode", "sequence"),
    ],
)
def test_workflow_matches_frozen_behavior(node, kwargs, old_file, old_class, method, capsys):
    source = Path(os.environ.get("MEDIATOOLKIT_LEGACY_SOURCE", str(Path(__file__).resolve().parents[3] / "CHW"))) / old_file
    if not source.is_file():
        pytest.skip("只在保留原目录时进行新旧即时对照")
    spec = importlib.util.spec_from_file_location("old_" + old_class, source)
    legacy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legacy)
    image = torch.linspace(0, 1, 48, dtype=torch.float64).reshape(2, 2, 4, 3)
    values = dict(kwargs)
    if node in (SelectPresentImage, SelectImageWithPresence):
        values.update(image_b=image, image_a=None)
    if node is SelectImageByBoolean:
        values.update(image_a=image, image_b=image.flip(0))
    expected = getattr(getattr(legacy, old_class)(), method)(**values)
    actual = node.execute(**values).result
    assert len(actual) == len(expected)
    for a, b in zip(actual, expected):
        if isinstance(b, torch.Tensor):
            torch.testing.assert_close(a, b, rtol=0, atol=0)
        else:
            assert a == b


def test_transparency_and_batch_are_not_changed():
    image = torch.rand(3, 2, 4, 4, dtype=torch.float64)
    for actual in [
        SelectPresentImage.execute(image, image).result[0],
        MarkOptionalImage.execute(image).result[0],
        ReturnImageWhenEnabled.execute(True, image).result[0],
        UseImageOrSolidColor.execute(1, 1, 0, 0, 0, image).result[0],
    ]:
        assert actual is image
    assert ReturnImageWhenEnabled.execute(False, image).result == (None,)
    assert MarkOptionalImage.execute().result[0].shape == (1, 1, 1, 3)
    assert MarkOptionalMask.execute().result[0].shape == (1, 1, 1)
    selected = SelectImageByPriority.execute(image_1=image, priority_1=2, image_2=image.flip(0), priority_2=2).result
    assert selected[0] is image and selected[1:] == (1, 2)


def test_flow_nodes_normal_paths_without_legacy_source():
    """审计 S1（F10）：8 个流程节点的正常路径自包含断言（不依赖旧 CHW 源码）。

    12 项新旧对照在缺 CHW 时整体跳过；此处锁定每个节点的典型分支输出，
    使公开 checkout 上正常路径至少有一组无条件断言（其余 4 节点已在
    test_transparency_and_batch_are_not_changed 与 test_legacy_workflow_utilities 覆盖）。
    """
    image = torch.arange(2 * 2 * 3, dtype=torch.float64).reshape(2, 2, 3) / 12
    empty = torch.zeros((2, 2, 3))

    # 选择类：非空优先 / 存在检测 / 布尔与状态开关 / 组标识
    assert SelectNonemptyText.execute("B", "").result == ("B",)
    assert SelectNonemptyText.execute("B", "  ").result == ("B",)  # 空白文本视为空
    assert SelectNonemptyText.execute("B", "A").result == ("A",)
    assert MaxIntegers.execute(3, 99).result == (99,)
    assert MaxIntegers.execute(99, 3).result == (99,)
    chosen = SelectImageWithPresence.execute(empty, image).result
    assert chosen[0] is image and chosen[1] is True
    missing = SelectImageWithPresence.execute(empty, None).result
    assert missing[0] is empty and missing[1] is False
    assert SwitchImageWithState.execute(True, image).result[0] is image
    off = SwitchImageWithState.execute(False, image).result
    assert off[1] == "OFF" and off[2] == 0
    on_label = SwitchLabeledImage.execute(True, "组1", image).result
    assert on_label[0] is image and on_label[1] == 1
    off_label = SwitchLabeledImage.execute(False, "组1", image).result
    assert off_label[0].shape == (1, 1, 1, 3) and off_label[1] == 0
    assert SelectImageByBoolean.execute(image, empty, True).result[0] is image
    assert SelectImageByBoolean.execute(image, empty, False).result[0] is empty


def test_folder_sort_decode_and_fingerprints(tmp_path):
    pixels = np.full((2, 3, 3), 120, dtype=np.uint8)
    for name in ("图10.png", "图2.png", "图1.png"):
        (tmp_path / name).write_bytes(cv2.imencode(".png", pixels)[1].tobytes())
    folder = str(tmp_path)
    assert LoadImageByFolderIndex.execute(folder, 1).result[2] == "图2.png"
    before = LoadImageByFolderIndex.fingerprint_inputs(folder, 1)
    (tmp_path / "图2.png").write_bytes(cv2.imencode(".png", pixels + 1)[1].tobytes())
    assert before != LoadImageByFolderIndex.fingerprint_inputs(folder, 1)
    (tmp_path / "bad.png").write_bytes(b"invalid")
    result = LoadImageByFolderIndex.execute(folder, 0).result
    assert result == (None, 4, "bad.png")
    assert LoadImageByFolderIndex.execute("", 0).result == (None, 0, "")
    assert LoadImageByFolderIndex.execute(folder, 9999).result[2] == "图10.png"
    (tmp_path / "A").mkdir()
    (tmp_path / "B").mkdir()
    assert ListSubfolders.execute(folder).result == ("A", "B", "", "")
    before = ListSubfolders.fingerprint_inputs(folder)
    (tmp_path / "C").mkdir()
    assert before != ListSubfolders.fingerprint_inputs(folder)


@pytest.mark.parametrize("depth,channels", [(8, 4), (16, 4), (8, 3), (16, 3), (8, 1), (16, 1)])
def test_e04_rgba_input_range_and_channels(depth, channels):
    dtype = np.uint8 if depth == 8 else np.uint16
    maximum = np.iinfo(dtype).max
    array = np.full((2, 3, channels), maximum, dtype=dtype) if channels > 1 else np.full((2, 3), maximum, dtype=dtype)
    if channels == 4:
        array[:, :, 3] = maximum // 2
    name = f"range_{depth}_{channels}.png"
    path = Path(folder_paths.get_input_directory()) / name
    path.write_bytes(cv2.imencode(".png", array)[1].tobytes())
    image, mask = LoadRGBAImage.execute(name).result
    assert image.dtype == mask.dtype == torch.float32
    assert image.shape[-1] == (3 if channels == 3 else 4)
    assert float(image.min()) >= 0 and float(image.max()) <= 1
    torch.testing.assert_close(image[0, :, :, :3], torch.ones((2, 3, 3)), rtol=0, atol=0)
    expected = maximum // 2 / maximum if channels == 4 else 1
    torch.testing.assert_close(mask, torch.full((1, 2, 3), expected, dtype=torch.float32), rtol=0, atol=1e-7)


def test_e04_old_wrong_range_is_reproduced(tmp_path):
    """审计 T3 修复：E-04 缺陷复现须调用 LoadRGBAImage，不得只做测试内 NumPy 恒等式。

    旧实现把 RGBA 四通道一起除 255 导致 alpha 已预除的图像二次归一化（RGB 被拉暗）；
    本用例构造"RGB=255、alpha=128"的旧错误形态输入，走真实加载节点断言新规则：
    RGB 保持 1.0、alpha=128/255，整体 max 恰为 1。
    """
    rgb = np.array([[[255, 255, 255]]], dtype=np.uint8)
    alpha = np.array([[[128]]], dtype=np.uint8)
    array = np.concatenate([rgb, alpha], axis=-1)
    name = "e04_old_wrong_range.png"
    (Path(folder_paths.get_input_directory()) / name).write_bytes(cv2.imencode(".png", array)[1].tobytes())
    image, mask = LoadRGBAImage.execute(name).result
    # C=4 输入保留 RGBA 输出：RGB=1.0、alpha=0.502；旧缺陷下 RGB 会被二次归一化拉暗。
    torch.testing.assert_close(image[0, 0, 0, :3], torch.ones(3), rtol=0, atol=0)
    torch.testing.assert_close(image[0, 0, 0, 3], torch.tensor(128 / 255), rtol=0, atol=1e-7)
    torch.testing.assert_close(mask[0, 0, 0], torch.tensor(128 / 255), rtol=0, atol=1e-7)
    assert float(image.max()) == 1.0  # 旧缺陷下该值会 < 1（RGB 二次归一化）


def test_input_path_guard_rejects_escape_from_input_directory():
    """审计 C1（F7）：core.files.input_path 的目录穿越守卫零覆盖（对称的 _logo_path 有测试）。

    节点层的同名值先被 COMBO 选项校验拦截（选项来自 input 目录枚举），守卫本身在
    core 层测试：解析后位于 input 目录之外的任何形式（相对穿越/绝对路径）都拒绝。
    """
    from mediatoolkit.core.files import input_path

    with pytest.raises(ValueError, match="input 目录"):
        input_path("../outside.png")
    with pytest.raises(ValueError, match="input 目录"):
        input_path("/etc/hostname")
    assert input_path("in_list.png") == Path(folder_paths.get_annotated_filepath("in_list.png"))


def test_la_mode_tiff_alpha_survives_decode(tmp_path):
    # 缺陷回归：OpenCV 把 LA（灰度+alpha）TIFF 解码为二维并丢弃 alpha；
    # PIL 后备恢复双通道后 alpha 应保留约 0.502，而不是补成不透明。
    from PIL import Image

    la = Image.fromarray(np.array([[[100, 128]]], dtype=np.uint8).reshape(1, 1, 2), mode="LA")
    name = "la_alpha.tiff"
    (Path(folder_paths.get_input_directory()) / name).write_bytes(_la_tiff_bytes(la))
    image, mask = LoadRGBAImage.execute(name).result
    assert image.shape == (1, 1, 1, 4)
    torch.testing.assert_close(image[0, 0, 0, 0], torch.tensor(100 / 255.0), rtol=0, atol=1e-6)
    torch.testing.assert_close(mask[0, 0, 0], torch.tensor(128 / 255.0), rtol=0, atol=1e-6)


def _la_tiff_bytes(la_image):
    import io as _io

    buffer = _io.BytesIO()
    la_image.save(buffer, format="TIFF")
    return buffer.getvalue()


def test_plain_gray_tiff_stays_opaque(tmp_path):
    # 纯灰度（L 模式）TIFF 不受 LA 后备影响：alpha 仍为 1。
    from PIL import Image

    gray = Image.fromarray(np.full((1, 1), 77, dtype=np.uint8), mode="L")
    name = "plain_gray.tiff"
    (Path(folder_paths.get_input_directory()) / name).write_bytes(_la_tiff_bytes(gray))
    image, mask = LoadRGBAImage.execute(name).result
    torch.testing.assert_close(image[0, 0, 0, :3], torch.full((3,), 77 / 255.0), rtol=0, atol=1e-6)
    torch.testing.assert_close(mask, torch.ones((1, 1, 1), dtype=torch.float32), rtol=0, atol=1e-7)


@pytest.mark.parametrize(
    "node,kwargs",
    [
        (MaxIntegers, {"a": True, "b": 1}),
        (MaxIntegers, {"a": -1, "b": 1}),
        (UseImageOrSolidColor, {"width": 0, "height": 1, "r": 0, "g": 0, "b": 0}),
        (SelectImageByBoolean, {"image_a": None, "image_b": None, "switch": "false"}),
        (SelectImageByPriority, {"priority_1": float("nan")}),
    ],
)
def test_api_values_obey_schema(node, kwargs):
    with pytest.raises(ValueError):
        node.execute(**kwargs)
