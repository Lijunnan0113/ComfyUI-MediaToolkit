"""PS-01 / PS-05：Photoshop 对象选择节点入口——Schema 契约、合法链路、固定 SDK 调度与非法输入回归。

原库以公开 API 替身替换 `_load_ps_select`，其余节点执行、核心服务、坐标转换、
PNG 写入/回读及固定 SDK 列表调度与结果合并均走真实实现。
"""

import ast
import asyncio
import hashlib
import inspect
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import comfy.model_management
import folder_paths
import numpy as np
import pytest
import torch
from comfy_api.internal import (
    _ComfyNodeInternal,
    _NodeOutputInternal,
    is_class,
    make_locked_method_func,
)
from comfy_api.latest import _io, io
from comfy_execution.graph_utils import ExecutionBlocker
from comfy_execution.utils import CurrentNodeContext, get_executing_context
from mediatoolkit.core import photoshop_selection
from mediatoolkit.nodes.segmentation.photoshop_object_selection import PhotoshopObjectSelection
from PIL import Image


def _make_image(width, height):
    """构造像素方向可验证的小图：四角各一色，(width//2, 0) 为 0.5 灰。"""
    image = torch.zeros(1, height, width, 3, dtype=torch.float32)
    image[0, 0, 0] = torch.tensor([1.0, 0.0, 0.0])
    image[0, 0, width - 1] = torch.tensor([0.0, 1.0, 0.0])
    image[0, height - 1, 0] = torch.tensor([0.0, 0.0, 1.0])
    image[0, height - 1, width - 1] = torch.tensor([1.0, 1.0, 1.0])
    image[0, 0, width // 2] = torch.full((3,), 0.5)
    return image


@dataclass(frozen=True)
class _StubBBox:
    left: int
    top: int
    width: int
    height: int


class _PsSelectSpy:
    """ps-select 公开 API 替身：真实打开 input.png 核对，写出真实原尺寸灰阶 Mask PNG。"""

    def __init__(self, width, height, bbox, white, gray, outside):
        self.width = width
        self.height = height
        self.expected_bbox = bbox
        self.white = white
        self.gray = gray
        self.outside = outside
        self.calls = []
        self.seen = {}

    def select_by_bbox(self, **kwargs):
        self.calls.append(kwargs)
        assert set(kwargs) == {"image_path", "bbox", "output_dir", "export_mask", "close_document"}
        assert kwargs["export_mask"] is True
        assert kwargs["close_document"] is True
        work_dir = Path(kwargs["output_dir"])
        image_path = Path(kwargs["image_path"])
        assert image_path == work_dir / "input.png"
        with Image.open(image_path) as opened:
            assert opened.format == "PNG"
            assert opened.mode == "RGB"
            assert opened.size == (self.width, self.height)
            self.seen["pixels"] = np.asarray(opened)
        assert kwargs["bbox"] == _StubBBox(*self.expected_bbox)
        assert all(type(getattr(kwargs["bbox"], field)) is int for field in ("left", "top", "width", "height"))
        mask = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        mask[self.white] = 255
        mask[self.gray] = 128
        mask[self.outside] = 200
        mask_path = work_dir / "selection-mask.png"
        with Image.fromarray(mask, mode="RGB") as mask_image:
            mask_image.save(mask_path, format="PNG")
        self.seen["work_dir"] = work_dir
        return SimpleNamespace(
            ok=True,
            stage="completed",
            error_code=None,
            error=None,
            mask_path=str(mask_path),
            pending_cleanup=False,
            cleanup_errors=[],
        )


def _install_spy(monkeypatch, spy):
    module = SimpleNamespace(BBox=_StubBBox, select_by_bbox=spy.select_by_bbox)
    monkeypatch.setattr(photoshop_selection, "_load_ps_select", lambda: module)


def _redirect_host_temp(monkeypatch, tmp_path):
    monkeypatch.setattr(folder_paths, "get_temp_directory", lambda: str(tmp_path))


class _RefusingLoad:
    """阻断替身：非法输入若触发原库加载立即失败，同时保留触发计数。"""

    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        raise AssertionError("非法输入不得加载 ps_select")


@pytest.fixture
def refuse_ps_select(monkeypatch):
    guard = _RefusingLoad()
    monkeypatch.setattr(photoshop_selection, "_load_ps_select", guard)
    return guard


@pytest.fixture
def count_image_saves(monkeypatch):
    """真实写盘边界的写入计数：Image.save 委托原实现并记录写入路径。"""
    saves = {"count": 0, "paths": []}
    original_save = Image.Image.save

    def counting_save(image_self, fp, *args, **kwargs):
        saves["count"] += 1
        saves["paths"].append(str(fp))
        return original_save(image_self, fp, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", counting_save)
    return saves


def _has_chinese(text):
    return bool(text) and any("一" <= char <= "\u9fff" for char in text)


# ---------------------------------------------------------------------------
# A. Schema 契约（PS-01）
# ---------------------------------------------------------------------------


def test_schema_contract_matches_ps01():
    schema = PhotoshopObjectSelection.GET_SCHEMA()
    assert schema.node_id == "MediaToolkit_PhotoshopObjectSelection"
    assert schema.display_name == "Photoshop 对象选择"
    assert schema.category == "MediaToolkit/分割"
    # 输入：恰好两个必填、顺序固定、真实类型为 IMAGE 与 BOX
    assert [item.id for item in schema.inputs] == ["image", "crop_box"]
    assert [item.get_io_type() for item in schema.inputs] == ["IMAGE", "BOX"]
    assert all(not item.optional for item in schema.inputs)
    assert all(not hasattr(item, "default") for item in schema.inputs)  # 无 widget 控件
    # 输出：恰好一个普通 MASK 槽
    assert [item.id for item in schema.outputs] == ["mask"]
    assert [item.get_io_type() for item in schema.outputs] == ["MASK"]
    assert [item.is_output_list for item in schema.outputs] == [False]
    # 列表与缓存语义：is_input_list 桥接、非输出根、默认缓存、无指纹覆写
    assert schema.is_input_list is True
    assert PhotoshopObjectSelection.INPUT_IS_LIST is True
    assert PhotoshopObjectSelection.OUTPUT_IS_LIST == [False]
    assert PhotoshopObjectSelection.RETURN_TYPES == ["MASK"]
    assert schema.hidden == []
    assert schema.not_idempotent is False
    assert PhotoshopObjectSelection.NOT_IDEMPOTENT is False
    assert schema.is_output_node is False
    assert "fingerprint_inputs" not in PhotoshopObjectSelection.__dict__
    # 中文帮助：说明涵盖前台鼠标与极性，两个输入与输出的名称和 tooltip 均为中文
    assert _has_chinese(schema.description)
    assert "鼠标" in schema.description
    assert "白色" in schema.description
    assert all(_has_chinese(item.tooltip) for item in schema.inputs + schema.outputs)
    assert all(_has_chinese(item.display_name) for item in schema.inputs + schema.outputs)


# ---------------------------------------------------------------------------
# B. 合法输入：完整真实链路（PS-01 场景一）
# ---------------------------------------------------------------------------


def test_execute_full_chain_single_image_single_box(tmp_path, monkeypatch, count_image_saves):
    """真实 execute → 真实服务 → 真实坐标转换 → 真实 PNG 写入 → 原库替身 → 真实掩码回读 → NodeOutput。"""
    image = _make_image(8, 5)
    crop_box = [2, 1, 7, 4]
    image_before = image.clone()
    crop_box_before = list(crop_box)
    spy = _PsSelectSpy(width=8, height=5, bbox=(2, 1, 5, 3), white=(2, 3), gray=(1, 4), outside=(0, 0))
    _install_spy(monkeypatch, spy)
    _redirect_host_temp(monkeypatch, tmp_path)

    output = PhotoshopObjectSelection.execute([image], [crop_box])

    assert isinstance(output, io.NodeOutput)
    assert len(output.result) == 1
    mask = output.result[0]
    assert list(mask.shape) == [1, 5, 8]
    assert mask.device.type == "cpu"
    assert mask.dtype == torch.float32
    # 原库恰好调用一次；BBox 由真实坐标转换得出 [2,1,7,4] → (left=2, top=1, width=5, height=3)
    assert len(spy.calls) == 1
    assert spy.calls[0]["bbox"] == _StubBBox(2, 1, 5, 3)
    # 输入 PNG 为完整原图尺寸，方向与量化正确（0.5→127）
    assert spy.seen["pixels"].shape == (5, 8, 3)
    pixels = spy.seen["pixels"]
    assert list(pixels[0, 0]) == [255, 0, 0]
    assert list(pixels[0, 7]) == [0, 255, 0]
    assert list(pixels[4, 0]) == [0, 0, 255]
    assert list(pixels[4, 7]) == [255, 255, 255]
    assert list(pixels[0, 4]) == [127, 127, 127]
    # 实际工作目录位于指定宿主 temp 下，成功后清理；快照证明清理后掩码张量仍可读
    work_dir = spy.seen["work_dir"]
    assert work_dir.is_relative_to(tmp_path)
    snapshot = mask.clone()
    assert not any(tmp_path.iterdir())
    # 像素值：白/灰/黑与框外非零像素保留
    assert mask[0, 2, 3].item() == pytest.approx(1.0, abs=1e-7)
    assert mask[0, 1, 4].item() == pytest.approx(128 / 255, abs=1e-7)
    assert mask[0, 0, 0].item() == pytest.approx(200 / 255, abs=1e-7)
    assert mask[0, 4, 7].item() == 0.0
    assert torch.equal(mask, snapshot)
    # 输入图像与原始坐标未被修改
    assert torch.equal(image, image_before)
    assert crop_box == crop_box_before
    # 写入边界：恰好两次真实写入——输入 PNG 与替身掩码，首个写入是 input.png
    assert count_image_saves["count"] == 2
    assert count_image_saves["paths"][0].endswith("input.png")


@pytest.mark.parametrize(
    "wrap_box",
    [
        pytest.param(lambda box: [tuple(box)], id="four-element-tuple"),
        pytest.param(lambda box: [[np.int64(value) for value in box]], id="numpy-int64-coordinates"),
        pytest.param(
            lambda box: [[np.uint32(box[0]), np.int64(box[1]), np.int64(box[2]), np.uint16(box[3])]],
            id="mixed-numpy-unsigned",
        ),
    ],
)
def test_execute_accepts_box_payload_variants(tmp_path, monkeypatch, count_image_saves, wrap_box):
    """BOX 内部为四元素 tuple 或 NumPy 整数：解包后同一服务路径，坐标转换一致、一次调用。"""
    image = _make_image(8, 5)
    spy = _PsSelectSpy(width=8, height=5, bbox=(2, 1, 5, 3), white=(2, 3), gray=(1, 4), outside=(0, 0))
    _install_spy(monkeypatch, spy)
    _redirect_host_temp(monkeypatch, tmp_path)

    output = PhotoshopObjectSelection.execute([image], wrap_box([2, 1, 7, 4]))

    assert len(spy.calls) == 1
    assert spy.calls[0]["bbox"] == _StubBBox(2, 1, 5, 3)
    assert all(type(getattr(spy.calls[0]["bbox"], field)) is int for field in ("left", "top", "width", "height"))
    mask = output.result[0]
    assert list(mask.shape) == [1, 5, 8]
    assert mask[0, 2, 3].item() == pytest.approx(1.0, abs=1e-7)
    assert mask[0, 0, 0].item() == pytest.approx(200 / 255, abs=1e-7)
    assert count_image_saves["count"] == 2
    assert not any(tmp_path.iterdir())


# ---------------------------------------------------------------------------
# C. 非法输入：副作用之前失败（PS-01 场景二）
# ---------------------------------------------------------------------------


def _assert_no_side_effects(tmp_path, count_image_saves, refuse_ps_select):
    """零写图（真实写盘边界计数）、零原库调用（阻断替身未触发）、临时目录无遗留工作区。"""
    assert count_image_saves["count"] == 0
    assert refuse_ps_select.calls == 0
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("make_image_payload", "crop_box_payload", "message"),
    [
        pytest.param(lambda: [], [[2, 1, 7, 4]], "恰好包含一项", id="empty-image-list"),
        pytest.param(lambda: "TWO_IMAGES", [[2, 1, 7, 4]], "实际收到 2 项", id="two-image-list"),
        pytest.param(lambda: "B2_TENSOR", [[2, 1, 7, 4]], "单帧", id="batch-two-tensor"),
        pytest.param(lambda: "SINGLE", [], "实际收到 0 项", id="empty-box-list"),
        pytest.param(lambda: "SINGLE", [[0, 0, 8, 5], [1, 1, 3, 2]], "实际收到 2 项", id="two-box-list"),
        pytest.param(lambda: "SINGLE", [[[0, 0, 8, 5], [1, 1, 3, 2]]], "实际长度为 2", id="nested-multi-box"),
        pytest.param(lambda: "SINGLE", [[5, 0, 3, 4]], "横向范围非法", id="invalid-coordinates"),
    ],
)
def test_execute_rejects_invalid_payloads_before_any_side_effect(
    tmp_path, monkeypatch, count_image_saves, refuse_ps_select, make_image_payload, crop_box_payload, message
):
    """空列表、多项、B>1、嵌套多框与非法坐标：中文 ValueError，零写图、零原库调用、无遗留目录。

    两张像素内容不同的真实 RGB 图像构成双项列表与 B=2 张量；节点层与核心层以不同
    错误片段区分（多项包装在节点层拒绝，嵌套多框与 B=2 交给核心服务校验）。
    """
    image_a = _make_image(8, 5)
    image_b = torch.zeros(1, 5, 8, 3)
    image_b[0, 2, 3] = 0.5
    payloads = {
        "TWO_IMAGES": [image_a, image_b],
        "B2_TENSOR": [torch.cat([image_a, image_b], dim=0)],
        "SINGLE": [image_a],
    }
    image_payload = make_image_payload()
    if isinstance(image_payload, str):
        image_payload = payloads[image_payload]
    _redirect_host_temp(monkeypatch, tmp_path)

    with pytest.raises(ValueError, match=message):
        PhotoshopObjectSelection.execute(image_payload, crop_box_payload)

    _assert_no_side_effects(tmp_path, count_image_saves, refuse_ps_select)


# ---------------------------------------------------------------------------
# D. 中断传递（PS-05）
# ---------------------------------------------------------------------------


class _HostInterrupt(BaseException):
    """宿主中断替身：继承 BaseException，验证中断不被吞掉、不被包装为普通异常。"""


def _patch_model_management(monkeypatch, behavior):
    monkeypatch.setattr(comfy.model_management, "throw_exception_if_processing_interrupted", behavior)


def test_host_interrupt_before_execution_propagates_unchanged(tmp_path, monkeypatch, count_image_saves, refuse_ps_select):
    """调用前已中断：宿主中断检查抛出的同一对象原样传播，零写图、零原库调用、无遗留目录。"""
    image = _make_image(8, 5)
    interrupt = _HostInterrupt("调用前已请求中断")
    calls = {"count": 0}

    def raising():
        calls["count"] += 1
        raise interrupt

    _patch_model_management(monkeypatch, raising)
    _redirect_host_temp(monkeypatch, tmp_path)

    with pytest.raises(_HostInterrupt) as excinfo:
        PhotoshopObjectSelection.execute([image], [[2, 1, 7, 4]])

    assert excinfo.value is interrupt
    assert type(excinfo.value) is _HostInterrupt
    assert calls["count"] == 1
    assert count_image_saves["count"] == 0
    assert refuse_ps_select.calls == 0
    assert not any(tmp_path.iterdir())


def test_interrupt_callback_passed_as_function_itself(tmp_path, monkeypatch, count_image_saves):
    """回调以函数本体传入而非预执行返回值：第二次检查才中断 → PNG 已写、原库 0 次、目录回滚。

    节点入口若预执行回调，第一次调用即中断（0 次写图），与本测试的「恰 2 次检查、
    1 次写图」断言矛盾；若传入返回值 None，服务端 None() 调用抛 TypeError 而非本中断。
    """
    image = _make_image(8, 5)
    spy = _PsSelectSpy(width=8, height=5, bbox=(2, 1, 5, 3), white=(2, 3), gray=(1, 4), outside=(0, 0))
    _install_spy(monkeypatch, spy)
    _redirect_host_temp(monkeypatch, tmp_path)
    interrupt = _HostInterrupt("第二次检查时中断")
    calls = {"count": 0}

    def raising_on_second():
        calls["count"] += 1
        if calls["count"] >= 2:
            raise interrupt

    _patch_model_management(monkeypatch, raising_on_second)

    with pytest.raises(_HostInterrupt) as excinfo:
        PhotoshopObjectSelection.execute([image], [[2, 1, 7, 4]])

    assert excinfo.value is interrupt
    assert calls["count"] == 2
    assert count_image_saves["count"] == 1
    assert len(spy.calls) == 0
    assert not any(tmp_path.iterdir())


# ---------------------------------------------------------------------------
# E. 固定 SDK 列表调度与结果合并（06A：真实 execution.py 路径）
# ---------------------------------------------------------------------------

EXECUTION_SDK_SOURCE = Path(__file__).resolve().parents[2] / ".agents" / "sdk-reference" / "execution.py"
EXECUTION_SDK_SHA256 = "3ce8f730e5a64c25c596351b4173edcf5a6948e8486d3531bd7d319f1eb114af"
EXECUTION_SDK_FUNCTIONS = frozenset(
    {
        "_async_map_node_over_list",
        "merge_result_data",
        "get_output_from_returns",
    }
)


@lru_cache(maxsize=1)
def _load_official_execution_functions():
    """校验固定 SDK execution.py 的 SHA256，并用 AST 提取真实列表调度与结果合并函数。"""
    source = EXECUTION_SDK_SOURCE.read_bytes()
    assert hashlib.sha256(source).hexdigest() == EXECUTION_SDK_SHA256
    tree = ast.parse(source)
    subset = ast.Module(
        body=[node for node in tree.body if getattr(node, "name", None) in EXECUTION_SDK_FUNCTIONS],
        type_ignores=[],
    )
    extracted = {getattr(node, "name", None) for node in subset.body}
    assert extracted == EXECUTION_SDK_FUNCTIONS
    namespace = {
        "asyncio": asyncio,
        "inspect": inspect,
        "_ComfyNodeInternal": _ComfyNodeInternal,
        "_NodeOutputInternal": _NodeOutputInternal,
        "is_class": is_class,
        "make_locked_method_func": make_locked_method_func,
        "_io": _io,
        "CurrentNodeContext": CurrentNodeContext,
        "ExecutionBlocker": ExecutionBlocker,
        "nodes": SimpleNamespace(before_node_execution=lambda: None),
    }
    exec(compile(subset, str(EXECUTION_SDK_SOURCE), "exec"), namespace)  # noqa: S102
    return (
        namespace["_async_map_node_over_list"],
        namespace["merge_result_data"],
        namespace["get_output_from_returns"],
    )


def _count_input_png_saves(count_image_saves):
    """仅统计 input.png 写入次数，与替身输出的掩码 PNG 区分。"""
    return sum(1 for path in count_image_saves["paths"] if Path(path).name == "input.png")


def _make_v3_upstream_node(io_output, make_input, node_id):
    """构造最小真实非列表 V3 上游节点，经固定 SDK 调度与合并产生宿主列表输入。"""

    class _UpstreamNode(io.ComfyNode):
        @classmethod
        def define_schema(cls):
            return io.Schema(
                node_id=node_id,
                display_name=node_id,
                category="Test",
                is_input_list=False,
                inputs=[make_input()],
                outputs=[io_output],
            )

        @classmethod
        def execute(cls, value):
            return io.NodeOutput(value)

    _UpstreamNode.GET_SCHEMA()
    return _UpstreamNode


def _make_empty_list_source(io_output, node_id):
    """构造输出空列表（OUTPUT_IS_LIST=[True]）的最小 V3 源节点，经固定 SDK 合并产生 0 项宿主列表 []。"""

    class _EmptySource(io.ComfyNode):
        @classmethod
        def define_schema(cls):
            return io.Schema(
                node_id=node_id,
                display_name=node_id,
                category="Test",
                is_input_list=False,
                inputs=[],
                outputs=[io_output],
            )

        @classmethod
        def execute(cls):
            return io.NodeOutput([])

    _EmptySource.GET_SCHEMA()
    assert _EmptySource.OUTPUT_IS_LIST == [True]
    return _EmptySource


def _make_mask_consumer():
    """普通非列表 V3 下游节点：直接记录收到的 MASK 类型、形状与关键像素，不做解包或修正。"""
    records = []

    class _MaskConsumer(io.ComfyNode):
        @classmethod
        def define_schema(cls):
            return io.Schema(
                node_id="Test_MaskConsumer",
                display_name="测试掩码消费",
                category="Test",
                is_input_list=False,
                inputs=[io.Mask.Input("mask", display_name="掩码")],
                outputs=[io.Mask.Output(id="mask", display_name="掩码")],
            )

        @classmethod
        def execute(cls, mask):
            records.append(
                {
                    "type": type(mask),
                    "shape": tuple(mask.shape),
                    "dtype": mask.dtype,
                    "device": mask.device,
                    "white": float(mask[0, 2, 3].item()),
                    "gray": float(mask[0, 1, 4].item()),
                    "black": float(mask[0, 4, 7].item()),
                    "outside": float(mask[0, 0, 0].item()),
                    "tensor": mask,
                    "context": get_executing_context(),
                }
            )
            return io.NodeOutput(mask)

    _MaskConsumer.GET_SCHEMA()
    return records, _MaskConsumer


async def _invoke_sdk_node(map_node, get_output, node_id, node_cls, input_data_all, *, scheduled=None):
    node_cls.GET_SCHEMA()
    pre_execute_cb = scheduled.append if scheduled is not None else None
    return_values = await map_node(
        "test-prompt",
        node_id,
        node_cls,
        input_data_all,
        node_cls.FUNCTION,
        pre_execute_cb=pre_execute_cb,
        v3_data={},
    )
    assert all(not isinstance(item, asyncio.Task) for item in return_values)
    output, ui, has_subgraph = get_output(return_values, node_cls)
    assert ui == {}
    assert has_subgraph is False
    return return_values, output


def _run_sdk_node(map_node, get_output, node_id, node_cls, input_data_all, *, scheduled=None):
    return asyncio.run(_invoke_sdk_node(map_node, get_output, node_id, node_cls, input_data_all, scheduled=scheduled))


def _produce_upstream_slot(map_node, get_output, node_cls, values):
    _, output = _run_sdk_node(map_node, get_output, node_cls.__name__, node_cls, {"value": list(values)})
    assert len(output) == 1
    return output[0]


def _produce_empty_slot(map_node, get_output, io_output, node_id):
    empty_source = _make_empty_list_source(io_output, node_id)
    _, output = _run_sdk_node(map_node, get_output, node_id, empty_source, {})
    assert output == [[]]
    return output[0]


def _assert_downstream_mask(records):
    assert len(records) == 1
    record = records[0]
    assert record["type"] is torch.Tensor
    assert record["shape"] == (1, 5, 8)
    assert record["dtype"] == torch.float32
    assert record["device"] == torch.device("cpu")
    assert record["white"] == pytest.approx(1.0, abs=1e-7)
    assert record["gray"] == pytest.approx(128 / 255, abs=1e-7)
    assert record["black"] == pytest.approx(0.0, abs=1e-7)
    assert record["outside"] == pytest.approx(200 / 255, abs=1e-7)
    expected = torch.zeros(1, 5, 8, dtype=torch.float32)
    expected[0, 2, 3] = 1.0
    expected[0, 1, 4] = 128 / 255
    expected[0, 0, 0] = 200 / 255
    assert torch.allclose(record["tensor"], expected, atol=1e-7)
    assert record["context"] is not None
    assert record["context"].prompt_id == "test-prompt"
    assert record["context"].node_id == "downstream"
    assert record["context"].list_index == 0


def _assert_sdk_downstream_consumes(map_node, get_output, mask_slot):
    consumer_records, mask_consumer = _make_mask_consumer()
    assert mask_consumer.INPUT_IS_LIST is False
    downstream_scheduled = []
    _, downstream_output = _run_sdk_node(
        map_node,
        get_output,
        "downstream",
        mask_consumer,
        {"mask": mask_slot},
        scheduled=downstream_scheduled,
    )
    assert downstream_scheduled == [0]
    _assert_downstream_mask(consumer_records)
    assert len(downstream_output) == 1 and len(downstream_output[0]) == 1
    assert downstream_output[0][0] is mask_slot[0]


def _make_distinct_image_pair():
    image_a = _make_image(8, 5)
    image_b = torch.zeros(1, 5, 8, 3, dtype=torch.float32)
    image_b[0, 2, 3] = torch.tensor([0.5, 0.25, 0.75])
    assert not torch.equal(image_a, image_b)
    return image_a, image_b


def test_sdk_single_image_single_box_dispatch_and_downstream_consume(tmp_path, monkeypatch, count_image_saves):
    """场景 A + B：真实 SDK 上游合并 → Photoshop V3 列表调度 → 结果合并 → 普通非列表下游消费。"""
    map_node, merge_result_data, get_output = _load_official_execution_functions()
    image = _make_image(8, 5)
    crop_box = [2, 1, 7, 4]
    image_before = image.clone()
    crop_box_before = list(crop_box)
    spy = _PsSelectSpy(width=8, height=5, bbox=(2, 1, 5, 3), white=(2, 3), gray=(1, 4), outside=(0, 0))
    _install_spy(monkeypatch, spy)
    _redirect_host_temp(monkeypatch, tmp_path)

    upstream_image = _make_v3_upstream_node(
        io.Image.Output(id="image"), lambda: io.Image.Input("value"), "Test_UpstreamImage"
    )
    upstream_box = _make_v3_upstream_node(
        io.Custom("BOX").Output(id="crop_box"), lambda: io.Custom("BOX").Input("value"), "Test_UpstreamBox"
    )
    assert upstream_image.OUTPUT_IS_LIST == [False]
    assert upstream_box.OUTPUT_IS_LIST == [False]

    image_slot = _produce_upstream_slot(map_node, get_output, upstream_image, [image])
    box_slot = _produce_upstream_slot(map_node, get_output, upstream_box, [crop_box])
    direct_image = merge_result_data([(image,)], upstream_image)[0]
    assert len(direct_image) == 1 and direct_image[0] is image
    assert box_slot == merge_result_data([(crop_box,)], upstream_box)[0]
    assert len(image_slot) == 1 and image_slot[0] is image
    assert box_slot == [[2, 1, 7, 4]]

    input_data_all = {"image": image_slot, "crop_box": box_slot}
    photoshop_scheduled = []
    photoshop_returns, mask_output = _run_sdk_node(
        map_node,
        get_output,
        "photoshop",
        PhotoshopObjectSelection,
        input_data_all,
        scheduled=photoshop_scheduled,
    )

    assert photoshop_scheduled == [0]
    assert len(photoshop_returns) == 1
    assert isinstance(photoshop_returns[0], io.NodeOutput)
    assert len(photoshop_returns[0].result) == 1
    assert len(spy.calls) == 1
    assert spy.calls[0]["bbox"] == _StubBBox(2, 1, 5, 3)
    assert all(type(getattr(spy.calls[0]["bbox"], field)) is int for field in ("left", "top", "width", "height"))
    assert _count_input_png_saves(count_image_saves) == 1
    assert count_image_saves["count"] == 2
    assert spy.seen["pixels"].shape == (5, 8, 3)
    assert list(spy.seen["pixels"][0, 0]) == [255, 0, 0]
    assert list(spy.seen["pixels"][0, 4]) == [127, 127, 127]
    assert spy.seen["work_dir"].is_relative_to(tmp_path)
    assert not any(tmp_path.iterdir())
    assert torch.equal(image, image_before)
    assert crop_box == crop_box_before

    assert len(mask_output) == 1
    assert len(mask_output[0]) == 1
    assert isinstance(mask_output[0], list)
    assert isinstance(mask_output[0][0], torch.Tensor)
    mask = mask_output[0][0]
    assert list(mask.shape) == [1, 5, 8]
    assert mask.dtype == torch.float32
    assert mask.device == torch.device("cpu")

    _assert_sdk_downstream_consumes(map_node, get_output, mask_output[0])


def _run_sdk_single_box_variant(tmp_path, monkeypatch, count_image_saves, crop_box):
    map_node, _, get_output = _load_official_execution_functions()
    image = _make_image(8, 5)
    image_before = image.clone()
    crop_box_before = list(crop_box)
    spy = _PsSelectSpy(width=8, height=5, bbox=(2, 1, 5, 3), white=(2, 3), gray=(1, 4), outside=(0, 0))
    _install_spy(monkeypatch, spy)
    _redirect_host_temp(monkeypatch, tmp_path)

    upstream_image = _make_v3_upstream_node(
        io.Image.Output(id="image"), lambda: io.Image.Input("value"), "Test_UpstreamImage"
    )
    upstream_box = _make_v3_upstream_node(
        io.Custom("BOX").Output(id="crop_box"), lambda: io.Custom("BOX").Input("value"), "Test_UpstreamBox"
    )
    image_slot = _produce_upstream_slot(map_node, get_output, upstream_image, [image])
    box_slot = _produce_upstream_slot(map_node, get_output, upstream_box, [crop_box])

    photoshop_scheduled = []
    photoshop_returns, mask_output = _run_sdk_node(
        map_node,
        get_output,
        "photoshop",
        PhotoshopObjectSelection,
        {"image": image_slot, "crop_box": box_slot},
        scheduled=photoshop_scheduled,
    )

    assert photoshop_scheduled == [0]
    assert len(photoshop_returns) == 1 and len(photoshop_returns[0].result) == 1
    assert len(spy.calls) == 1
    assert spy.calls[0]["bbox"] == _StubBBox(2, 1, 5, 3)
    assert all(type(getattr(spy.calls[0]["bbox"], field)) is int for field in ("left", "top", "width", "height"))
    assert _count_input_png_saves(count_image_saves) == 1
    assert count_image_saves["count"] == 2
    assert spy.seen["work_dir"].is_relative_to(tmp_path)
    assert not any(tmp_path.iterdir())
    assert torch.equal(image, image_before)
    assert len(crop_box) == len(crop_box_before)
    assert all(a == b and type(a) is type(b) for a, b in zip(crop_box, crop_box_before))
    assert len(mask_output) == 1 and len(mask_output[0]) == 1

    _assert_sdk_downstream_consumes(map_node, get_output, mask_output[0])
    return box_slot


@pytest.mark.parametrize(
    ("box_factory", "expected_type"),
    [
        pytest.param(lambda: [2, 1, 7, 4], list, id="python-list"),
        pytest.param(lambda: (2, 1, 7, 4), tuple, id="python-tuple"),
        pytest.param(
            lambda: [np.int64(2), np.int64(1), np.int64(7), np.int64(4)],
            list,
            id="numpy-int64-list",
        ),
    ],
)
def test_sdk_accepts_box_type_variants(tmp_path, monkeypatch, count_image_saves, box_factory, expected_type):
    """场景 C：list、tuple、NumPy int64 框走同一真实 SDK 调度与下游消费路径。"""
    box_slot = _run_sdk_single_box_variant(tmp_path, monkeypatch, count_image_saves, box_factory())
    assert len(box_slot) == 1 and isinstance(box_slot[0], expected_type)


@pytest.mark.parametrize(
    ("image_spec", "box_spec", "message"),
    [
        pytest.param("TWO_IMAGES", [[2, 1, 7, 4]], r"image.*实际收到 2 项", id="two-images-one-box"),
        pytest.param("SINGLE", [[2, 1, 7, 4], [1, 1, 3, 2]], r"crop_box.*实际收到 2 项", id="one-image-two-boxes"),
        pytest.param(
            "TWO_IMAGES", [[2, 1, 7, 4], [1, 1, 3, 2]], r"image.*实际收到 2 项", id="two-images-two-boxes"
        ),
        pytest.param("B2_TENSOR", [[2, 1, 7, 4]], r"图像必须为单帧.*实际批量为 2", id="batch-two-tensor"),
        pytest.param("SINGLE", [[[0, 0, 8, 5], [1, 1, 3, 2]]], r"crop_box.*实际长度为 2", id="nested-multi-box"),
        pytest.param([], [[2, 1, 7, 4]], r"image.*实际收到 0 项", id="empty-image-list"),
        pytest.param("SINGLE", [], r"crop_box.*实际收到 0 项", id="empty-box-list"),
    ],
)
def test_sdk_rejects_invalid_lists_and_batches_before_side_effect(
    tmp_path, monkeypatch, count_image_saves, refuse_ps_select, image_spec, box_spec, message
):
    """场景 D：经固定 SDK 调度非法列表/批次，is_input_list=True 阻止逐项循环，零写图零调用且下游无输出。"""
    assert PhotoshopObjectSelection.INPUT_IS_LIST is True
    map_node, _, get_output = _load_official_execution_functions()
    image_a, image_b = _make_distinct_image_pair()
    image_inputs = {
        "TWO_IMAGES": [image_a, image_b],
        "B2_TENSOR": [torch.cat([image_a, image_b], dim=0)],
        "SINGLE": [image_a],
    }
    raw_images = image_inputs[image_spec] if isinstance(image_spec, str) else image_spec
    if raw_images:
        upstream_image = _make_v3_upstream_node(
            io.Image.Output(id="image"), lambda: io.Image.Input("value"), "Test_UpstreamImage"
        )
        image_slot = _produce_upstream_slot(map_node, get_output, upstream_image, raw_images)
    else:
        image_slot = _produce_empty_slot(
            map_node, get_output, io.Image.Output(id="image", is_output_list=True), "Test_EmptyImage"
        )

    if box_spec:
        upstream_box = _make_v3_upstream_node(
            io.Custom("BOX").Output(id="crop_box"), lambda: io.Custom("BOX").Input("value"), "Test_UpstreamBox"
        )
        box_slot = _produce_upstream_slot(map_node, get_output, upstream_box, box_spec)
    else:
        box_slot = _produce_empty_slot(
            map_node, get_output, io.Custom("BOX").Output(id="crop_box", is_output_list=True), "Test_EmptyBox"
        )

    assert len(image_slot) == len(raw_images)
    assert all(actual is expected for actual, expected in zip(image_slot, raw_images))
    assert box_slot == box_spec

    consumer_records, mask_consumer = _make_mask_consumer()
    photoshop_scheduled = []
    downstream_scheduled = []
    downstream_outputs = []
    _redirect_host_temp(monkeypatch, tmp_path)

    async def run_graph():
        _, mask_output = await _invoke_sdk_node(
            map_node,
            get_output,
            "photoshop",
            PhotoshopObjectSelection,
            {"image": image_slot, "crop_box": box_slot},
            scheduled=photoshop_scheduled,
        )
        _, downstream_output = await _invoke_sdk_node(
            map_node,
            get_output,
            "downstream",
            mask_consumer,
            {"mask": mask_output[0]},
            scheduled=downstream_scheduled,
        )
        downstream_outputs.append(downstream_output)

    with pytest.raises(ValueError, match=message) as excinfo:
        asyncio.run(run_graph())

    assert _has_chinese(str(excinfo.value))
    assert photoshop_scheduled == [0]
    assert _count_input_png_saves(count_image_saves) == 0
    assert count_image_saves["count"] == 0
    assert refuse_ps_select.calls == 0
    assert not any(tmp_path.iterdir())
    assert downstream_scheduled == []
    assert consumer_records == []
    assert downstream_outputs == []
