"""PS-02～05：crop_box_to_bbox 坐标转换与 select_photoshop_mask 交接、失败清理与中断的回归。"""

import json
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from mediatoolkit.core import photoshop_selection
from mediatoolkit.core.photoshop_selection import crop_box_to_bbox, select_photoshop_mask
from PIL import Image


@pytest.mark.parametrize(
    ("crop_box", "width", "height", "expected"),
    [
        pytest.param(
            [np.int64(1406), np.int64(935), np.int64(5166), np.int64(3351)],
            6570,
            4380,
            (1406, 935, 3760, 2416),
            id="real-np-int64-sample",
        ),
        pytest.param([10, 20, 30, 50], 100, 80, (10, 20, 20, 30), id="python-int-list"),
        pytest.param((10, 20, 30, 50), 100, 80, (10, 20, 20, 30), id="python-int-tuple"),
        pytest.param(
            [np.int8(1), np.int16(2), np.int32(4), np.int64(8)],
            10,
            10,
            (1, 2, 3, 6),
            id="numpy-signed-integers",
        ),
        pytest.param(
            [np.uint8(1), np.uint16(2), np.uint32(4), np.uint64(8)],
            10,
            10,
            (1, 2, 3, 6),
            id="numpy-unsigned-integers",
        ),
        pytest.param(
            [np.int64(10), 20, np.uint32(30), np.int16(50)],
            100,
            80,
            (10, 20, 20, 30),
            id="mixed-integer-types",
        ),
        pytest.param([0, 0, 8, 5], 8, 5, (0, 0, 8, 5), id="full-image"),
        pytest.param([7, 4, 8, 5], 8, 5, (7, 4, 1, 1), id="bottom-right-one-pixel"),
        pytest.param([1, 2, 7, 4], 8, 5, (1, 2, 6, 2), id="non-square-rectangle"),
        pytest.param(
            [np.uint64(0), np.uint64(0), np.uint64(8), np.uint64(5)],
            np.int64(8),
            np.uint16(5),
            (0, 0, 8, 5),
            id="numpy-integer-dimensions",
        ),
    ],
)
def test_crop_box_to_bbox_accepts_integer_coordinates(crop_box, width, height, expected):
    result = crop_box_to_bbox(crop_box, width, height)
    assert result == expected
    assert type(result) is tuple
    assert all(type(value) is int for value in result)


@pytest.mark.parametrize("container", [list, tuple], ids=["list", "tuple"])
def test_crop_box_to_bbox_does_not_modify_input(container):
    crop_box = container([np.int64(1406), np.int64(935), np.int64(5166), np.int64(3351)])
    before_values = list(crop_box)
    before_types = [type(value) for value in crop_box]

    result = crop_box_to_bbox(crop_box, 6570, 4380)

    assert result == (1406, 935, 3760, 2416)
    assert list(crop_box) == before_values
    assert [type(value) for value in crop_box] == before_types


@pytest.mark.parametrize(
    ("crop_box", "width", "height", "message"),
    [
        pytest.param([-1, 0, 8, 5], 8, 5, "横向范围非法", id="negative-x1"),
        pytest.param([0, -1, 8, 5], 8, 5, "纵向范围非法", id="negative-y1"),
        pytest.param([0, 0, -1, 5], 8, 5, "横向范围非法", id="negative-x2"),
        pytest.param([0, 0, 9, 5], 8, 5, "横向范围非法", id="x2-exceeds-width"),
        pytest.param([0, 0, 8, 6], 8, 5, "纵向范围非法", id="y2-exceeds-height"),
        pytest.param([4, 0, 4, 5], 8, 5, "横向范围非法", id="zero-width"),
        pytest.param([0, 2, 8, 2], 8, 5, "纵向范围非法", id="zero-height"),
        pytest.param([5, 0, 3, 4], 8, 5, "横向范围非法", id="horizontal-reversed"),
        pytest.param([0, 4, 8, 2], 8, 5, "纵向范围非法", id="vertical-reversed"),
        pytest.param([np.uint64(5), 0, np.uint64(3), 4], 8, 5, "横向范围非法", id="unsigned-reversed-x"),
        pytest.param([0, np.uint8(4), 8, np.uint8(2)], 8, 5, "纵向范围非法", id="unsigned-reversed-y"),
        pytest.param(
            [np.uint64(0), 0, np.uint64(2**64 - 1), 5],
            8,
            5,
            "横向范围非法",
            id="unsigned-x2-exceeds-width",
        ),
        pytest.param([True, 0, 8, 5], 8, 5, "crop_box[0] 必须是 Python int 或 NumPy 整数", id="python-bool-true"),
        pytest.param([0, False, 8, 5], 8, 5, "crop_box[1] 必须是 Python int 或 NumPy 整数", id="python-bool-false"),
        pytest.param(
            [np.bool_(True), 0, 8, 5],
            8,
            5,
            "crop_box[0] 必须是 Python int 或 NumPy 整数",
            id="numpy-bool",
        ),
        pytest.param(
            [1406.0, 935, 5166, 3351],
            6570,
            4380,
            "crop_box[0] 必须是 Python int 或 NumPy 整数",
            id="float-whole-value",
        ),
        pytest.param(
            [1406.5, 935, 5166, 3351],
            6570,
            4380,
            "crop_box[0] 必须是 Python int 或 NumPy 整数",
            id="float-fraction",
        ),
        pytest.param(
            [np.float64(1406), 935, 5166, 3351],
            6570,
            4380,
            "crop_box[0] 必须是 Python int 或 NumPy 整数",
            id="numpy-float",
        ),
        pytest.param(
            ["1406", 935, 5166, 3351],
            6570,
            4380,
            "crop_box[0] 必须是 Python int 或 NumPy 整数",
            id="numeric-string",
        ),
        pytest.param([0, 0, None, 5], 8, 5, "crop_box[2] 必须是 Python int 或 NumPy 整数", id="none-item"),
        pytest.param(
            [np.timedelta64(1, "ns"), 0, 8, 5],
            8,
            5,
            "crop_box[0] 必须是 Python int 或 NumPy 整数",
            id="numpy-timedelta-ns",
        ),
        pytest.param(
            [np.timedelta64(1, "D"), 0, 8, 5],
            8,
            5,
            "crop_box[0] 必须是 Python int 或 NumPy 整数",
            id="numpy-timedelta-days",
        ),
        pytest.param([0, 0, 8], 8, 5, "实际长度为 3", id="length-three"),
        pytest.param((0, 0, 8, 5, 1), 8, 5, "实际长度为 5", id="length-five"),
        pytest.param([], 8, 5, "实际长度为 0", id="empty-list"),
        pytest.param((), 8, 5, "实际长度为 0", id="empty-tuple"),
        pytest.param([[0, 0, 8, 5]], 8, 5, "实际长度为 1", id="single-nested-box"),
        pytest.param([[0, 0, 8, 5], [1, 1, 2, 2]], 8, 5, "实际长度为 2", id="multiple-boxes"),
        pytest.param([0, 0, [8], 5], 8, 5, "crop_box[2] 必须是 Python int 或 NumPy 整数", id="nested-coordinate"),
        pytest.param(None, 8, 5, "必须是包含四个坐标", id="none-box"),
        pytest.param("0,0,8,5", 8, 5, "必须是包含四个坐标", id="string-box"),
        pytest.param(np.array([0, 0, 8, 5]), 8, 5, "必须是包含四个坐标", id="numpy-array-box"),
        pytest.param({"x1": 0, "y1": 0, "x2": 8, "y2": 5}, 8, 5, "必须是包含四个坐标", id="dict-box"),
        pytest.param(1234, 8, 5, "必须是包含四个坐标", id="int-box"),
    ],
)
def test_crop_box_to_bbox_rejects_invalid_coordinates(crop_box, width, height, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        crop_box_to_bbox(crop_box, width, height)


@pytest.mark.parametrize(
    ("width", "height", "message"),
    [
        pytest.param(8.0, 5, "width 必须是 Python int 或 NumPy 整数", id="float-width"),
        pytest.param(8, 5.0, "height 必须是 Python int 或 NumPy 整数", id="float-height"),
        pytest.param(np.float32(8), 5, "width 必须是 Python int 或 NumPy 整数", id="numpy-float-width"),
        pytest.param(8, np.float64(5), "height 必须是 Python int 或 NumPy 整数", id="numpy-float-height"),
        pytest.param(True, 5, "width 必须是 Python int 或 NumPy 整数", id="bool-width"),
        pytest.param(8, False, "height 必须是 Python int 或 NumPy 整数", id="bool-height"),
        pytest.param(np.bool_(True), 5, "width 必须是 Python int 或 NumPy 整数", id="numpy-bool-width"),
        pytest.param("8", 5, "width 必须是 Python int 或 NumPy 整数", id="string-width"),
        pytest.param(None, 5, "width 必须是 Python int 或 NumPy 整数", id="none-width"),
        pytest.param(
            np.timedelta64(8, "ns"),
            5,
            "width 必须是 Python int 或 NumPy 整数",
            id="numpy-timedelta-width-ns",
        ),
        pytest.param(
            np.timedelta64(8, "D"),
            5,
            "width 必须是 Python int 或 NumPy 整数",
            id="numpy-timedelta-width-days",
        ),
        pytest.param(
            8,
            np.timedelta64(5, "ns"),
            "height 必须是 Python int 或 NumPy 整数",
            id="numpy-timedelta-height-ns",
        ),
        pytest.param(
            8,
            np.timedelta64(5, "D"),
            "height 必须是 Python int 或 NumPy 整数",
            id="numpy-timedelta-height-days",
        ),
        pytest.param(0, 5, "横向范围非法", id="zero-width-image"),
        pytest.param(-8, 5, "横向范围非法", id="negative-width-image"),
        pytest.param(8, 0, "纵向范围非法", id="zero-height-image"),
    ],
)
def test_crop_box_to_bbox_rejects_invalid_dimensions(width, height, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        crop_box_to_bbox([0, 0, 8, 5], width, height)


# ---------------------------------------------------------------------------
# select_photoshop_mask：真实 PNG 读写 + ps_select 替身（02 阶段）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _StubBBox:
    left: int
    top: int
    width: int
    height: int


class _SelectSpy:
    """原库 select_by_bbox 替身：打开真实 input.png 核对，写出真实原尺寸 RGB Mask PNG。"""

    def __init__(self, cases):
        self.cases = cases
        self.calls = []

    def select_by_bbox(self, **kwargs):
        self.calls.append(kwargs)
        case = self.cases[len(self.calls) - 1]
        assert set(kwargs) == {"image_path", "bbox", "output_dir", "export_mask", "close_document"}
        assert kwargs["export_mask"] is True
        assert kwargs["close_document"] is True
        # 替身在本次目录内真实打开输入 PNG，核对尺寸、方向、RGB 通道与量化。
        image_path = Path(kwargs["image_path"])
        assert image_path == Path(kwargs["output_dir"]) / "input.png"
        assert image_path.is_file()
        with Image.open(image_path) as opened:
            assert opened.format == "PNG"
            assert opened.mode == "RGB"
            assert opened.size == case["size"]
            pixels = np.asarray(opened)
        case["seen_pixels"] = pixels
        case["work_dir"] = Path(kwargs["output_dir"])
        for field in ("left", "top", "width", "height"):
            assert type(getattr(kwargs["bbox"], field)) is int
        assert kwargs["bbox"] == _StubBBox(*case["bbox"])
        # 替身真实写出与 SelectionResult 相符的原尺寸黑白灰 RGB PNG（含框外非零像素）。
        mask = np.zeros((case["size"][1], case["size"][0], 3), dtype=np.uint8)
        mask[case["mask_white"]] = 255
        mask[case["mask_gray"]] = 128
        mask[case["mask_outside"]] = 200
        with Image.fromarray(mask, mode="RGB") as mask_image:
            mask_path = case["work_dir"] / "selection-mask.png"
            mask_image.save(mask_path, format="PNG")
        return SimpleNamespace(
            ok=True,
            stage="completed",
            error_code=None,
            error=None,
            mask_path=str(mask_path),
            pending_cleanup=False,
            cleanup_errors=[],
        )


def _make_image(width, height):
    """构造像素方向可验证的小图：四角各一色，(width//2, 0) 为 0.5 灰。"""
    image = torch.zeros(1, height, width, 3, dtype=torch.float32)
    image[0, 0, 0] = torch.tensor([1.0, 0.0, 0.0])
    image[0, 0, width - 1] = torch.tensor([0.0, 1.0, 0.0])
    image[0, height - 1, 0] = torch.tensor([0.0, 0.0, 1.0])
    image[0, height - 1, width - 1] = torch.tensor([1.0, 1.0, 1.0])
    image[0, 0, width // 2] = torch.full((3,), 0.5)
    return image


def _stub_module(spy):
    return SimpleNamespace(BBox=_StubBBox, select_by_bbox=spy.select_by_bbox)


def test_select_photoshop_mask_roundtrip_two_images(tmp_path, monkeypatch):
    cases = [
        {
            "size": (8, 5),
            "bbox": (1, 1, 6, 3),
            "mask_white": (2, 3),
            "mask_gray": (3, 5),
            "mask_black": (4, 1),
            "mask_outside": (0, 0),
            "work_dir": None,
            "seen_pixels": None,
        },
        {
            "size": (7, 4),
            "bbox": (2, 1, 4, 3),
            "mask_white": (1, 4),
            "mask_gray": (2, 2),
            "mask_black": (1, 1),
            "mask_outside": (3, 0),
            "work_dir": None,
            "seen_pixels": None,
        },
    ]
    images = [_make_image(width, height) for width, height in (case["size"] for case in cases)]
    image_clones = [image.clone() for image in images]
    spy = _SelectSpy(cases)
    interrupts = []

    def check_interrupt():
        interrupts.append(len(spy.calls))

    monkeypatch.setattr(photoshop_selection, "_load_ps_select", lambda: _stub_module(spy))

    # 第一次调用 → 立即保存快照 → 第二次调用 → 比较第一次结果与快照，
    # 保证能捕获第二次执行意外修改第一次输出张量的错误。
    results = [select_photoshop_mask(images[0], [1, 1, 7, 4], temp_root=tmp_path, check_interrupt=check_interrupt)]
    first_snapshot = results[0].clone()
    results.append(select_photoshop_mask(images[1], [2, 1, 6, 4], temp_root=tmp_path, check_interrupt=check_interrupt))
    assert torch.equal(results[0], first_snapshot)

    # 每次执行一次原库调用，两次工作目录不同，中断检查发生在调用前后。
    assert len(spy.calls) == 2
    assert interrupts == [0, 0, 1, 1, 1, 2]
    assert cases[0]["work_dir"] != cases[1]["work_dir"]
    for case in cases:
        assert case["work_dir"].is_relative_to(tmp_path)
        assert not case["work_dir"].exists()
    for case, result, image, clone in zip(cases, results, images, image_clones):
        # 替身回读的真实输入 PNG：四角像素方向正确、通道无交换、0.5 量化为 127、未裁切。
        pixels = case["seen_pixels"]
        width, height = case["size"]
        assert list(pixels[0, 0]) == [255, 0, 0]
        assert list(pixels[0, width - 1]) == [0, 255, 0]
        assert list(pixels[height - 1, 0]) == [0, 0, 255]
        assert list(pixels[height - 1, width - 1]) == [255, 255, 255]
        assert list(pixels[0, width // 2]) == [127, 127, 127]
        assert torch.equal(image, clone)
        # 真实回读的 Mask：形状、设备、dtype、极性与框外保留；目录清理后张量仍可读。
        assert list(result.shape) == [1, height, width]
        assert result.device.type == "cpu" and result.dtype == torch.float32
        assert abs(result[0, case["mask_white"][0], case["mask_white"][1]].item() - 1.0) <= 1e-7
        assert abs(result[0, case["mask_gray"][0], case["mask_gray"][1]].item() - 128 / 255) <= 1e-7
        assert result[0, case["mask_black"][0], case["mask_black"][1]].item() == 0.0
        assert abs(result[0, case["mask_outside"][0], case["mask_outside"][1]].item() - 200 / 255) <= 1e-7


def test_select_photoshop_mask_quantization_uses_truncation(tmp_path, monkeypatch):
    """0.5 量化为 127 而非 128；1.0 与 0.0 边界精确；整图未裁切。"""
    image = torch.zeros(1, 3, 4, 3, dtype=torch.float32)
    image[0, 0, 1] = 0.5
    image[0, 1, 2] = 1.0
    seen = {}
    mask = np.full((3, 4, 3), 255, dtype=np.uint8)

    def select_by_bbox(**kwargs):
        seen["output_dir"] = Path(kwargs["output_dir"])
        seen["bbox"] = kwargs["bbox"]
        with Image.open(Path(kwargs["image_path"])) as opened:
            assert opened.format == "PNG" and opened.mode == "RGB" and opened.size == (4, 3)
            seen["pixels"] = np.asarray(opened)
        with Image.fromarray(mask, mode="RGB") as mask_image:
            mask_path = seen["output_dir"] / "selection-mask.png"
            mask_image.save(mask_path, format="PNG")
        return SimpleNamespace(
            ok=True, stage="completed", error_code=None, error=None,
            mask_path=str(mask_path), pending_cleanup=False, cleanup_errors=[],
        )

    monkeypatch.setattr(
        photoshop_selection, "_load_ps_select", lambda: SimpleNamespace(BBox=_StubBBox, select_by_bbox=select_by_bbox)
    )
    result = select_photoshop_mask(image, [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)

    assert list(seen["pixels"][0, 1]) == [127, 127, 127]
    assert list(seen["pixels"][1, 2]) == [255, 255, 255]
    assert list(seen["pixels"][0, 0]) == [0, 0, 0]
    assert seen["bbox"] == _StubBBox(0, 0, 4, 3)
    assert list(result.shape) == [1, 3, 4]
    assert abs(result[0, 1, 2].item() - 1.0) <= 1e-7


@pytest.fixture
def count_image_saves(monkeypatch):
    """保留真实写盘行为的写入计数 spy：统计 Image.Image.save 调用次数。"""
    writes = {"count": 0}
    original_save = Image.Image.save

    def counting_save(self, fp, *args, **kwargs):
        writes["count"] += 1
        return original_save(self, fp, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", counting_save)
    return writes


def _refuse_load():
    raise AssertionError("非法输入不得加载 ps_select")


@pytest.mark.parametrize(
    ("image", "crop_box", "message"),
    [
        pytest.param(torch.zeros(2, 5, 8, 3), [0, 0, 8, 5], "单帧", id="batch-two"),
        pytest.param(torch.zeros(0, 5, 8, 3), [0, 0, 8, 5], "非空", id="empty-tensor"),
        pytest.param(torch.zeros(5, 8, 3), [0, 0, 8, 5], "4 维", id="three-dimensions"),
        pytest.param(torch.zeros(1, 5, 8, 4), [0, 0, 8, 5], "RGB 三通道", id="rgba"),
        pytest.param(torch.zeros(1, 5, 8, 1), [0, 0, 8, 5], "RGB 三通道", id="grayscale"),
        pytest.param(torch.zeros(1, 5, 8, 3, dtype=torch.int64), [0, 0, 8, 5], "稠密浮点张量", id="integer-dtype"),
    ],
)
def test_select_photoshop_mask_shape_rejections(tmp_path, monkeypatch, count_image_saves, image, crop_box, message):
    monkeypatch.setattr(photoshop_selection, "_load_ps_select", _refuse_load)
    with pytest.raises(ValueError, match=re.escape(message)):
        select_photoshop_mask(image, crop_box, temp_root=tmp_path, check_interrupt=lambda: None)
    assert count_image_saves["count"] == 0
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("make_image", "crop_box", "message"),
    [
        pytest.param(lambda: torch.zeros(1, 5, 8, 3) + float("nan"), [0, 0, 8, 5], "有限数值", id="nan"),
        pytest.param(lambda: torch.zeros(1, 5, 8, 3) + float("inf"), [0, 0, 8, 5], "有限数值", id="inf"),
        pytest.param(lambda: torch.ones(1, 5, 8, 3) * 1.5, [0, 0, 8, 5], "[0,1]", id="above-range"),
        pytest.param(lambda: torch.ones(1, 5, 8, 3) * -0.5, [0, 0, 8, 5], "[0,1]", id="below-range"),
        pytest.param(lambda: torch.zeros(1, 5, 8, 3), [9, 0, 11, 5], "横向范围非法", id="box-out-of-width"),
        pytest.param(lambda: torch.zeros(1, 5, 8, 3), [0, 0, 8, 6], "纵向范围非法", id="box-out-of-height"),
        pytest.param(lambda: torch.zeros(1, 5, 8, 3), "0,0,8,5", "必须是包含四个坐标", id="string-box"),
        pytest.param(lambda: torch.zeros(1, 5, 8, 3), [0, 0, 8], "实际长度为 3", id="short-box"),
    ],
)
def test_select_photoshop_mask_rejects_invalid_input_before_side_effects(
    tmp_path, monkeypatch, count_image_saves, make_image, crop_box, message
):
    """非法输入在写 PNG 与调用原库前失败：写计数为零、目录为空、原库未加载。"""
    monkeypatch.setattr(photoshop_selection, "_load_ps_select", _refuse_load)
    with pytest.raises(ValueError, match=re.escape(message)):
        select_photoshop_mask(make_image(), crop_box, temp_root=tmp_path, check_interrupt=lambda: None)
    assert count_image_saves["count"] == 0
    assert not any(tmp_path.iterdir())


# ---------------------------------------------------------------------------
# 03 阶段：失败路径、清理边界、宿主中断（PS-03～05）
# ---------------------------------------------------------------------------


class HostInterrupt(BaseException):
    """宿主中断替身：继承 BaseException，验证中断不被吞掉、不被包装为普通异常。"""


class _ScriptedPsSelect:
    """可编程原库替身：按脚本逐次响应 select_by_bbox；脚本为异常实例或返回值。"""

    def __init__(self, scripts):
        self.scripts = list(scripts)
        self.calls = []

    def select_by_bbox(self, **kwargs):
        self.calls.append(kwargs)
        script = self.scripts.pop(0)
        if isinstance(script, BaseException):
            raise script
        if callable(script):
            return script(kwargs)
        return script


def _write_ok_mask(work_dir):
    """在本次工作目录写出真实原尺寸灰阶 RGB Mask PNG（含框外非零像素）。"""
    mask = np.zeros((3, 4, 3), dtype=np.uint8)
    mask[1, 2] = 255
    mask[2, 3] = 128
    mask[0, 0] = 200
    mask_path = work_dir / "selection-mask.png"
    with Image.fromarray(mask, mode="RGB") as mask_image:
        mask_image.save(mask_path, format="PNG")
    return mask_path


def _scripted_success(kwargs):
    """替身脚本：真实写出 Mask PNG 并返回成功结果替身。"""
    work_dir = Path(kwargs["output_dir"])
    mask_path = _write_ok_mask(work_dir)
    return SimpleNamespace(
        ok=True, stage="completed", error_code=None, error=None,
        mask_path=str(mask_path), pending_cleanup=False, cleanup_errors=[],
    )


def _fail_result(**fields):
    """按原库 SelectionResult 字段构造业务失败结果替身；fields 覆盖默认值。"""
    defaults = {
        "ok": False,
        "stage": "closing-document",
        "error_code": "DOCUMENT_HAS_UNSAVED_CHANGES",
        "error": "文档存在未保存的修改，关闭失败",
        "mask_path": None,
        "pending_cleanup": False,
        "cleanup_errors": [],
        "run_directory": None,
    }
    return SimpleNamespace(**{**defaults, **fields})


def _stub_ps_select(monkeypatch, scripts):
    spy = _ScriptedPsSelect(scripts)
    module = SimpleNamespace(BBox=_StubBBox, select_by_bbox=spy.select_by_bbox)
    monkeypatch.setattr(photoshop_selection, "_load_ps_select", lambda: module)
    return spy


def test_tool_mode_profile_on_manual_requeue(tmp_path, monkeypatch):
    profile = tmp_path / "tool-mode.json"
    failure = _fail_result(
        stage="selecting-object-tool", error_code="TOOL_MODE_UNCONFIRMED", error="Missing or invalid tool mode profile"
    )
    spy = _stub_ps_select(monkeypatch, [failure, _scripted_success, _scripted_success])

    def run():
        return select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)

    with pytest.raises(ValueError, match="TOOL_MODE_UNCONFIRMED") as error:
        run()
    assert len(spy.calls) == 1 and "tool_mode_profile" not in spy.calls[0]
    calibration = json.dumps(
        {
            "schemaVersion": 1,
            "photoshopVersion": "26.5.0",
            "photoshopBuild": "26.5 (20250318.r.16 0a154be)",
            "applicationDirectory": r"C:\Test\Photoshop",
            "rectangleValue": 0,
            "lassoValue": 1,
        }
    )
    profile.write_text(calibration, encoding="utf-8")
    assert run().shape == (1, 3, 4)
    assert spy.calls[1]["tool_mode_profile"] == profile
    assert profile.read_text(encoding="utf-8") == calibration
    assert str(profile) in str(error.value) and "校准" in str(error.value)
    profile.unlink()
    run()
    assert len(spy.calls) == 3 and "tool_mode_profile" not in spy.calls[2]
    assert _find_work_dir(tmp_path) == spy.calls[0]["output_dir"]


@pytest.mark.parametrize("code", ["INVALID_MODE_PROFILE", "TOOL_MODE_UNCONFIRMED", "OPERATION_FAILED"])
def test_invalid_tool_mode_profile_never_retries(tmp_path, monkeypatch, code):
    profile = tmp_path / "tool-mode.json"
    profile.write_text("{}", encoding="utf-8")
    failure = _fail_result(stage="preparing-desktop", error_code=code, error="profile error")
    spy = _stub_ps_select(monkeypatch, [failure])
    with pytest.raises(ValueError) as error:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert len(spy.calls) == 1 and spy.calls[0]["tool_mode_profile"] == profile
    assert all(part in str(error.value) for part in (code, "profile error", str(profile), "校准"))
    assert profile.read_text(encoding="utf-8") == "{}"
    assert (_find_work_dir(tmp_path) / "input.png").is_file()


@pytest.mark.parametrize("blocked", [False, True], ids=["directory", "permission-denied"])
def test_tool_mode_profile_path_error_before_png(tmp_path, monkeypatch, count_image_saves, blocked):
    spy = _stub_ps_select(monkeypatch, [])
    profile = tmp_path / "tool-mode.json"
    if blocked:
        original_stat = Path.stat

        def restricted_stat(path, **kwargs):
            if path == profile:
                raise PermissionError("denied")
            return original_stat(path, **kwargs)

        monkeypatch.setattr(Path, "stat", restricted_stat)
    else:
        profile.mkdir()
    with pytest.raises(ValueError, match="校准.*tool-mode.json"):
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert not spy.calls and count_image_saves["count"] == 0
    assert not list(tmp_path.glob("mediatoolkit-ps-*"))


def _forbid_rmtree(monkeypatch):
    """断言保护：失败保留现场期间绝不允许触发目录清理。"""

    def forbidden(*args, **kwargs):
        raise AssertionError("保留现场路径不得调用 shutil.rmtree")

    monkeypatch.setattr(photoshop_selection.shutil, "rmtree", forbidden)


def _prepare_neighbor(tmp_path):
    """在 temp_root 放置邻居文件与相邻任务目录，验证清理不误删。"""
    (tmp_path / "neighbor.txt").write_text("keep", encoding="utf-8")
    neighbor_dir = tmp_path / "other-task"
    neighbor_dir.mkdir()
    (neighbor_dir / "run.json").write_text("{}", encoding="utf-8")
    return neighbor_dir


def _assert_neighbors_intact(tmp_path, neighbor_dir):
    assert (tmp_path / "neighbor.txt").read_text(encoding="utf-8") == "keep"
    assert (neighbor_dir / "run.json").is_file()


def _find_work_dir(tmp_path):
    """取本次新建的 mediatoolkit-ps- 工作目录。"""
    dirs = sorted(tmp_path.glob("mediatoolkit-ps-*"))
    assert len(dirs) == 1
    return dirs[0]


def _write_mask_png(path, width, height):
    mask = np.zeros((height, width, 3), dtype=np.uint8)
    with Image.fromarray(mask, mode="RGB") as mask_image:
        mask_image.save(path, format="PNG")


def _write_jpeg_as_png(path):
    with Image.new("RGB", (4, 3), color=128) as image:
        image.save(path, format="JPEG")


# A 组：调用前失败 —— 原库 0 次，不遗留本次目录，原始异常保留


@pytest.mark.parametrize(
    ("fake_platform", "fake_maxsize", "message"),
    [
        pytest.param("linux", 2**63 - 1, "64 位 Windows", id="non-windows"),
        pytest.param("darwin", 2**63 - 1, "64 位 Windows", id="macos"),
        pytest.param("win32", 2**31 - 1, "64 位 Windows", id="windows-32bit"),
    ],
)
def test_load_ps_select_rejects_unsupported_platform(monkeypatch, fake_platform, fake_maxsize, message):
    """平台检查走真实 _load_ps_select：仅替换其依赖的 sys 对象，模拟 platform/maxsize。"""
    fake_sys = SimpleNamespace(platform=fake_platform, maxsize=fake_maxsize)
    monkeypatch.setattr(photoshop_selection, "sys", fake_sys)
    with pytest.raises(ValueError, match=message):
        photoshop_selection._load_ps_select()


def test_load_ps_select_missing_dependency_on_windows_64bit(monkeypatch):
    """64 位 Windows 且 ps_select 导入被阻断：真实 _load_ps_select 转换为中文 ValueError。"""
    monkeypatch.setattr(photoshop_selection, "sys", SimpleNamespace(platform="win32", maxsize=2**63 - 1))
    # sys.modules 中置 None 使 import ps_select 抛 ImportError；monkeypatch 自动恢复，离线可重复。
    monkeypatch.setitem(sys.modules, "ps_select", None)
    with pytest.raises(ValueError, match="未安装 ps-select"):
        photoshop_selection._load_ps_select()


def test_load_ps_select_returns_available_module_on_windows_64bit(monkeypatch):
    """64 位 Windows 且原库模块替身可导入：真实 _load_ps_select 原样返回该模块。"""
    monkeypatch.setattr(photoshop_selection, "sys", SimpleNamespace(platform="win32", maxsize=2**63 - 1))
    module_stub = SimpleNamespace(BBox=_StubBBox, select_by_bbox=lambda **kwargs: None)
    monkeypatch.setitem(sys.modules, "ps_select", module_stub)
    assert photoshop_selection._load_ps_select() is module_stub


@pytest.mark.parametrize(
    ("fake_platform", "fake_maxsize"),
    [pytest.param("linux", 2**63 - 1, id="non-windows"), pytest.param("win32", 2**31 - 1, id="windows-32bit")],
)
def test_select_photoshop_mask_platform_rejection_no_side_effects(
    tmp_path, monkeypatch, count_image_saves, fake_platform, fake_maxsize
):
    """服务层平台拒绝：真实 _load_ps_select 执行，无工作区、无 PNG 写入、无原库调用。"""
    monkeypatch.setattr(photoshop_selection, "sys", SimpleNamespace(platform=fake_platform, maxsize=fake_maxsize))
    with pytest.raises(ValueError, match="64 位 Windows"):
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert count_image_saves["count"] == 0
    assert not any(tmp_path.iterdir())


def test_select_photoshop_mask_missing_dependency_no_side_effects(tmp_path, monkeypatch, count_image_saves):
    """服务层依赖缺失（64 位 Windows）：真实 _load_ps_select 执行，无任何副作用。"""
    monkeypatch.setattr(photoshop_selection, "sys", SimpleNamespace(platform="win32", maxsize=2**63 - 1))
    monkeypatch.setitem(sys.modules, "ps_select", None)
    with pytest.raises(ValueError, match="未安装 ps-select"):
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert count_image_saves["count"] == 0
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("save_mode", ["immediate", "partial"], ids=["save-fails", "partial-write-fails"])
def test_select_photoshop_mask_png_write_failure(tmp_path, monkeypatch, save_mode):
    """PNG 写入失败（立即或部分写入后）：原库 0 次，本次目录被清理，原始异常保留。"""
    spy = _stub_ps_select(monkeypatch, [])
    original_save = Image.Image.save

    def failing_save(image_self, fp, *args, **kwargs):
        if save_mode == "partial":
            original_save(image_self, fp, *args, **kwargs)
        raise OSError("模拟 PNG 写入失败")

    monkeypatch.setattr(Image.Image, "save", failing_save)
    with pytest.raises(OSError, match="模拟 PNG 写入失败"):
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert len(spy.calls) == 0
    assert not any(tmp_path.iterdir())


def test_select_photoshop_mask_interrupt_before_dir_creation(tmp_path, monkeypatch):
    """创建工作目录之前取消：原库 0 次，无新临时目录，原中断对象直接传播。"""
    interrupt = HostInterrupt("取消于目录创建前")

    def check_interrupt():
        raise interrupt

    monkeypatch.setattr(photoshop_selection, "_load_ps_select", _refuse_load)
    with pytest.raises(HostInterrupt) as excinfo:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=check_interrupt)
    assert excinfo.value is interrupt
    assert type(excinfo.value) is HostInterrupt
    assert not any(tmp_path.iterdir())


def test_select_photoshop_mask_interrupt_after_png_before_call(tmp_path, monkeypatch, count_image_saves):
    """写图完成后、原库调用前取消：原库 0 次，清理本次工作区，原中断对象直接传播。"""
    interrupt = HostInterrupt("取消于调用前")
    spy = _stub_ps_select(monkeypatch, [])
    interrupt_points = iter([None, interrupt, None])

    def check_interrupt():
        point = next(interrupt_points)
        if point is not None:
            raise point

    with pytest.raises(HostInterrupt) as excinfo:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=check_interrupt)
    assert excinfo.value is interrupt
    assert count_image_saves["count"] == 1
    assert len(spy.calls) == 0
    assert not any(tmp_path.iterdir())


def test_select_photoshop_mask_prep_failure_and_cleanup_failure(tmp_path, monkeypatch, caplog):
    """调用准备失败且清理也失败：告警含目录，目录保留，清理异常不覆盖原始业务异常。"""
    spy = _stub_ps_select(monkeypatch, [])

    def failing_save(image_self, fp, *args, **kwargs):
        raise OSError("模拟 PNG 写入失败")

    monkeypatch.setattr(Image.Image, "save", failing_save)

    def failing_rmtree(*args, **kwargs):
        raise PermissionError("模拟清理失败")

    monkeypatch.setattr(photoshop_selection.shutil, "rmtree", failing_rmtree)
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.photoshop_selection"):
        with pytest.raises(OSError, match="模拟 PNG 写入失败"):
            select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert len(spy.calls) == 0
    assert any("mediatoolkit-ps-" in message for message in caplog.messages)
    assert any(tmp_path.glob("mediatoolkit-ps-*"))  # 清理失败 → 目录保留


# B 组：原库调用失败 —— 原库 1 次，保留现场与诊断，不误删邻居


@pytest.mark.parametrize(
    ("result_kwargs", "fragments"),
    [
        pytest.param(
            {
                "stage": "closing-document",
                "error_code": "DOCUMENT_HAS_UNSAVED_CHANGES",
                "error": "文档存在未保存的修改，关闭失败",
                "run_directory": "/probe/.ps-bbox-runs/run-1",
            },
            ["阶段：closing-document", "错误码：DOCUMENT_HAS_UNSAVED_CHANGES", "原因：文档存在未保存的修改", "诊断目录", "/probe/.ps-bbox-runs/run-1"],
            id="document-has-unsaved-changes",
        ),
        pytest.param(
            {"error_code": "DOCUMENT_CLOSE_FAILED", "error": "关闭文档失败", "run_directory": "/probe/.ps-bbox-runs/run-2"},
            ["错误码：DOCUMENT_CLOSE_FAILED", "原因：关闭文档失败", "诊断目录"],
            id="document-close-failed",
        ),
        pytest.param(
            {"stage": "selecting", "error_code": "BBOX_TOO_SMALL_ON_SCREEN", "error": "选区映射后的屏幕框过小", "run_directory": "/probe/.ps-bbox-runs/run-3"},
            ["错误码：BBOX_TOO_SMALL_ON_SCREEN"],
            id="bbox-too-small",
        ),
        pytest.param(
            {"stage": "validation", "error_code": "INPUT_MISSING", "error": "输入图像不存在", "run_directory": None},
            ["错误码：INPUT_MISSING", "本次工作目录"],
            id="no-run-directory",
        ),
    ],
)
def test_select_photoshop_mask_result_failure(tmp_path, monkeypatch, count_image_saves, result_kwargs, fragments):
    """result.ok=False：原库 1 次、不读 Mask、保留工作目录、诊断字段完整、不误删邻居。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)
    result = _fail_result(**result_kwargs)
    spy = _stub_ps_select(monkeypatch, [result])
    with pytest.raises(ValueError) as excinfo:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    message = str(excinfo.value)
    for fragment in fragments:
        assert fragment in message
    if result.run_directory:
        assert "诊断目录" in message
    else:
        assert "诊断目录" not in message
    work_dir = _find_work_dir(tmp_path)
    assert str(work_dir) in message  # 本次工作目录可追溯
    assert len(spy.calls) == 1
    assert count_image_saves["count"] == 1
    assert (work_dir / "input.png").is_file()
    _assert_neighbors_intact(tmp_path, neighbor_dir)


def test_select_photoshop_mask_result_failure_keeps_stale_mask(tmp_path, monkeypatch):
    """result.ok=False 且原库显式携带有效 mask_path：ok 优先于文件有效性，禁止读取交付。"""
    mask_reads = {"count": 0}

    def forbidden_read(mask_path, *args, **kwargs):
        mask_reads["count"] += 1
        raise AssertionError("result.ok=False 时不得读取任何 Mask")

    monkeypatch.setattr(photoshop_selection, "_read_mask_tensor", forbidden_read)

    def fail_with_valid_mask_path(kwargs):
        work_dir = Path(kwargs["output_dir"])
        mask_path = _write_ok_mask(work_dir)  # 原库失败但路径指向真实有效旧 Mask
        return _fail_result(mask_path=str(mask_path))  # 显式携带，验证 result.ok 优先

    _forbid_rmtree(monkeypatch)
    spy = _stub_ps_select(monkeypatch, [fail_with_valid_mask_path])
    with pytest.raises(ValueError, match="DOCUMENT_HAS_UNSAVED_CHANGES"):
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert len(spy.calls) == 1
    assert mask_reads["count"] == 0  # 未尝试读取有效旧 Mask
    work_dir = _find_work_dir(tmp_path)
    assert (work_dir / "selection-mask.png").is_file()  # 旧文件保留，未当结果交付


def test_select_photoshop_mask_library_raises(tmp_path, monkeypatch):
    """原库直接抛出异常：原始异常对象保留，附注本次工作目录，现场保留，不误删邻居。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)
    boom = RuntimeError("原库 Worker 提前退出")
    _stub_ps_select(monkeypatch, [boom])
    with pytest.raises(RuntimeError) as excinfo:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert excinfo.value is boom
    assert any("mediatoolkit-ps-" in note for note in getattr(excinfo.value, "__notes__", []))
    work_dir = _find_work_dir(tmp_path)
    assert (work_dir / "input.png").is_file()
    _assert_neighbors_intact(tmp_path, neighbor_dir)


def test_select_photoshop_mask_timeout_pending_cleanup(tmp_path, monkeypatch, count_image_saves):
    """TIMEOUT 且 pending_cleanup=True：保留目录与诊断，提示后台 Worker 可能仍在运行。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)
    result = _fail_result(
        stage="waiting-for-photoshop",
        error_code="TIMEOUT",
        error="TIMEOUT: cancellation requested; worker may still be in COM",
        pending_cleanup=True,
        run_directory="/probe/.ps-bbox-runs/run-timeout",
    )
    spy = _stub_ps_select(monkeypatch, [result])
    with pytest.raises(ValueError) as excinfo:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    message = str(excinfo.value)
    assert "TIMEOUT" in message
    assert "后台 Worker 可能仍在运行" in message
    assert "/probe/.ps-bbox-runs/run-timeout" in message
    work_dir = _find_work_dir(tmp_path)
    assert str(work_dir) in message
    assert len(spy.calls) == 1
    assert count_image_saves["count"] == 1
    assert (work_dir / "input.png").is_file()
    _assert_neighbors_intact(tmp_path, neighbor_dir)


def test_select_photoshop_mask_interrupt_during_call(tmp_path, monkeypatch, count_image_saves):
    """同步原库调用期间请求取消：调用 1 次，返回后检测中断，原中断对象传出，不交付结果。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)
    interrupt = HostInterrupt("取消于同步调用期间")
    spy = _stub_ps_select(
        monkeypatch, [_fail_result(error_code="INTERRUPTED", error="Caller interrupted the operation")]
    )
    interrupt_points = iter([None, None, interrupt])

    def check_interrupt():
        point = next(interrupt_points)
        if point is not None:
            raise point

    with pytest.raises(HostInterrupt) as excinfo:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=check_interrupt)
    assert excinfo.value is interrupt
    assert len(spy.calls) == 1
    assert count_image_saves["count"] == 1
    work_dir = _find_work_dir(tmp_path)
    assert (work_dir / "input.png").is_file()
    _assert_neighbors_intact(tmp_path, neighbor_dir)


class _CancelledDuringCall:
    """组合场景共享状态：原库替身执行时置位，check_interrupt 据此抛出同一中断对象。"""

    def __init__(self):
        self.cancelled = False
        self.interrupt = HostInterrupt("宿主在原库同步调用期间请求取消")
        self.mask_reads = {"count": 0}

    def check_interrupt(self):
        if self.cancelled:
            raise self.interrupt

    def install(self, monkeypatch):
        """阻断 _read_mask_tensor：统计读取尝试并禁止继续解码（禁止交付验证）。"""

        def forbidden(mask_path, *args, **kwargs):
            self.mask_reads["count"] += 1
            raise AssertionError("宿主中断后不得继续读取 Mask")

        monkeypatch.setattr(photoshop_selection, "_read_mask_tensor", forbidden)


@pytest.mark.parametrize(
    ("script", "expect_worker_hint", "expect_run_dir"),
    [
        pytest.param("success", False, False, id="success-then-cancel"),
        pytest.param(
            "timeout", True, True, id="timeout-pending-cleanup-then-cancel"
        ),
    ],
)
def test_select_photoshop_mask_cancel_during_call_combinations(
    tmp_path, monkeypatch, caplog, script, expect_worker_hint, expect_run_dir
):
    """组合场景：原库替身真实写出有效 Mask 或返回 TIMEOUT，执行期间置位取消。

    中断必须优先传播且为同一原始对象；不得读取/交付 Mask；目录保留；
    工作目录与（TIMEOUT 时）Worker 提示、诊断目录进 warning 日志。
    """
    neighbour_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)
    state = _CancelledDuringCall()
    state.install(monkeypatch)

    def fake_select_by_bbox(kwargs):
        work_dir = Path(kwargs["output_dir"])
        state.cancelled = True  # 原库同步执行期间宿主请求取消
        result = _fail_result(
            stage="waiting-for-photoshop",
            error_code="TIMEOUT",
            error="TIMEOUT: cancellation requested; worker may still be in COM",
            pending_cleanup=True,
            run_directory="/probe/.ps-bbox-runs/run-cancel-timeout",
        )
        if script == "success":
            mask_path = _write_ok_mask(work_dir)
            result = SimpleNamespace(
                ok=True, stage="completed", error_code=None, error=None,
                mask_path=str(mask_path), pending_cleanup=False, cleanup_errors=[],
            )
        return result

    spy = _stub_ps_select(monkeypatch, [fake_select_by_bbox])
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.photoshop_selection"):
        with pytest.raises(HostInterrupt) as excinfo:
            select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=state.check_interrupt)
    assert excinfo.value is state.interrupt
    assert type(excinfo.value) is HostInterrupt
    assert len(spy.calls) == 1
    assert state.mask_reads["count"] == 0  # 未读取 Mask，未交付
    assert excinfo.value is state.interrupt
    assert type(excinfo.value) is HostInterrupt
    assert len(spy.calls) == 1
    assert state.mask_reads["count"] == 0  # 未读取 Mask，未交付
    work_dir = _find_work_dir(tmp_path)
    assert work_dir.exists()
    assert (work_dir / "input.png").is_file()
    messages = caplog.messages
    assert any(str(work_dir) in message for message in messages)  # 工作目录可追溯日志
    if expect_worker_hint:
        assert any("后台 Worker 可能仍在运行" in message for message in messages)
        assert any("/probe/.ps-bbox-runs/run-cancel-timeout" in message for message in messages)
    _assert_neighbors_intact(tmp_path, neighbour_dir)


# C 组：结果文件异常 —— 原库 1 次，无输出，不重采样，现场保留


@pytest.mark.parametrize("mask_path", [None, ""], ids=["none", "empty"])
def test_select_photoshop_mask_success_but_no_mask_path(tmp_path, monkeypatch, mask_path):
    """result.ok=True 但 mask_path 为空：无输出，保留工作目录。"""
    _forbid_rmtree(monkeypatch)
    spy = _stub_ps_select(
        monkeypatch,
        [
            SimpleNamespace(
                ok=True, stage="completed", error_code=None, error=None,
                mask_path=mask_path, pending_cleanup=False, cleanup_errors=[],
            )
        ],
    )
    with pytest.raises(ValueError, match="未返回掩码路径"):
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert len(spy.calls) == 1
    assert _find_work_dir(tmp_path).exists()


@pytest.mark.parametrize(
    "mask_writer",
    [pytest.param(lambda path: None, id="missing-file"), pytest.param(lambda path: path.write_bytes(b"not-a-png"), id="corrupt-bytes")],
)
def test_select_photoshop_mask_invalid_mask_oserror(tmp_path, monkeypatch, mask_writer):
    """掩码缺失或损坏：OSError 原样传播并附注工作目录，不清理现场，不误删邻居。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)

    def success_without_valid_mask(kwargs):
        work_dir = Path(kwargs["output_dir"])
        mask_path = work_dir / "selection-mask.png"
        mask_writer(mask_path)
        return SimpleNamespace(
            ok=True, stage="completed", error_code=None, error=None,
            mask_path=str(mask_path), pending_cleanup=False, cleanup_errors=[],
        )

    spy = _stub_ps_select(monkeypatch, [success_without_valid_mask])
    with pytest.raises(OSError) as excinfo:
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert any("mediatoolkit-ps-" in note for note in getattr(excinfo.value, "__notes__", []))
    assert len(spy.calls) == 1
    assert _find_work_dir(tmp_path).exists()
    _assert_neighbors_intact(tmp_path, neighbor_dir)


@pytest.mark.parametrize(
    ("mask_writer", "message"),
    [
        pytest.param(lambda path: _write_jpeg_as_png(path), "PNG 格式", id="jpeg-disguised-as-png"),
        pytest.param(lambda path: _write_mask_png(path, 6, 4), "尺寸", id="wrong-width"),
        pytest.param(lambda path: _write_mask_png(path, 4, 6), "尺寸", id="wrong-height"),
    ],
)
def test_select_photoshop_mask_invalid_mask_valueerror(tmp_path, monkeypatch, mask_writer, message):
    """伪装 PNG 或尺寸错误：中文 ValueError，无输出，不重采样，现场保留。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)

    def success_with_bad_mask(kwargs):
        work_dir = Path(kwargs["output_dir"])
        mask_path = work_dir / "selection-mask.png"
        mask_writer(mask_path)
        return SimpleNamespace(
            ok=True, stage="completed", error_code=None, error=None,
            mask_path=str(mask_path), pending_cleanup=False, cleanup_errors=[],
        )

    spy = _stub_ps_select(monkeypatch, [success_with_bad_mask])
    with pytest.raises(ValueError, match=message):
        select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert len(spy.calls) == 1
    assert _find_work_dir(tmp_path).exists()
    _assert_neighbors_intact(tmp_path, neighbor_dir)


# D 组：成功与清理


def test_select_photoshop_mask_success_cleans_only_own_dir(tmp_path, monkeypatch, count_image_saves):
    """正常成功只删除本次目录，temp_root 中其他文件与相邻任务目录保持不变。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    spy = _stub_ps_select(monkeypatch, [_scripted_success])
    result = select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert list(result.shape) == [1, 3, 4]
    assert abs(result[0, 1, 2].item() - 1.0) <= 1e-7
    assert abs(result[0, 2, 3].item() - 128 / 255) <= 1e-7
    assert abs(result[0, 0, 0].item() - 200 / 255) <= 1e-7
    assert len(spy.calls) == 1
    assert not any(tmp_path.glob("mediatoolkit-ps-*"))
    _assert_neighbors_intact(tmp_path, neighbor_dir)


def test_select_photoshop_mask_success_cleanup_permission_error(tmp_path, monkeypatch, caplog):
    """有效 Mask 已解码后清理 PermissionError：告警含目录，返回有效 Mask，不重复调用。"""
    neighbor_dir = _prepare_neighbor(tmp_path)

    def failing_rmtree(*args, **kwargs):
        raise PermissionError("模拟 Windows 文件占用")

    monkeypatch.setattr(photoshop_selection.shutil, "rmtree", failing_rmtree)
    spy = _stub_ps_select(monkeypatch, [_scripted_success])
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.photoshop_selection"):
        result = select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert list(result.shape) == [1, 3, 4]
    assert abs(result[0, 1, 2].item() - 1.0) <= 1e-7
    assert len(spy.calls) == 1
    work_dir = _find_work_dir(tmp_path)
    assert work_dir.exists()
    assert any(str(work_dir) in message for message in caplog.messages)
    _assert_neighbors_intact(tmp_path, neighbor_dir)


@pytest.mark.parametrize(
    ("result_fields", "warning_fragment"),
    [
        pytest.param({"pending_cleanup": True}, "待清理", id="pending-cleanup"),
        pytest.param({"cleanup_errors": ["原库清理 run 目录失败"]}, "清理", id="cleanup-errors"),
    ],
)
def test_select_photoshop_mask_success_with_cleanup_diagnostics(
    tmp_path, monkeypatch, caplog, result_fields, warning_fragment
):
    """原库报告待清理或 cleanup_errors：保留工作区、告警、返回有效 Mask、不再次调用。"""
    neighbor_dir = _prepare_neighbor(tmp_path)
    _forbid_rmtree(monkeypatch)

    def success_with_diagnostics(kwargs):
        work_dir = Path(kwargs["output_dir"])
        mask_path = _write_ok_mask(work_dir)
        fields = {"pending_cleanup": False, "cleanup_errors": [], **result_fields}
        return SimpleNamespace(
            ok=True, stage="completed", error_code=None, error=None,
            mask_path=str(mask_path), **fields,
        )

    spy = _stub_ps_select(monkeypatch, [success_with_diagnostics])
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.photoshop_selection"):
        result = select_photoshop_mask(_make_image(4, 3), [0, 0, 4, 3], temp_root=tmp_path, check_interrupt=lambda: None)
    assert list(result.shape) == [1, 3, 4]
    assert abs(result[0, 1, 2].item() - 1.0) <= 1e-7
    assert len(spy.calls) == 1
    work_dir = _find_work_dir(tmp_path)
    assert work_dir.exists()
    assert any(warning_fragment in message and str(work_dir) in message for message in caplog.messages)
    _assert_neighbors_intact(tmp_path, neighbor_dir)
