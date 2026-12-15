"""第二轮修订回归（fix-api-image-generation-review-round2）：独立复查 REVIEW.md 的 18 项观察逐条固化为测试。

每条测试对应 acceptance.md 的一行；修复前输出见 tests/artifacts/review-6b22e88/review.log。
中断类按 ComfyUI 08ff3c11 comfy/model_management.py 的真实定义模拟：直接继承 BaseException，
且 throw_exception_if_processing_interrupted 抛出后清除标志（只抛一次）。
"""

import json
import threading
import time
from unittest.mock import patch

import pytest
import torch
from mediatoolkit.core import api_protocols as protocols

from tests.integration.api_pipeline_support import RED, RecordingTransport
from tests.integration.test_api_generation_concurrency import (
    InstantTransport,
    _FakeResponse,
    gemini_ok,
    png_bytes,
    run_node,
)

RH = {"api_format": ["runninghub-/openapi/v2"], "api_format.quality": ["high"], "model": ["test-model"], "aspect_ratio": ["1:1"]}
MARKER = "MOCK-SENSITIVE-MARKER"


class InterruptProcessingException(BaseException):
    """与官方 comfy.model_management.InterruptProcessingException 同继承关系。"""


# ── R1 中断 ──────────────────────────────────────────────────────────────


class OneShotWorkerTransport(InstantTransport):
    """首个非主线程取消检查一次性抛出宿主中断（宿主检查函数抛出后清除标志）。"""

    def __init__(self):
        super().__init__([gemini_ok(), gemini_ok()])
        self.trigger = threading.Event()

    def cancel_check(self):
        if threading.current_thread() is not threading.main_thread() and not self.trigger.is_set():
            self.trigger.set()
            raise InterruptProcessingException()


def test_r1_one_shot_worker_interrupt_propagates_without_second_submission(monkeypatch):
    import comfy.model_management as mm

    monkeypatch.setattr(mm, "InterruptProcessingException", InterruptProcessingException, raising=False)
    transport = OneShotWorkerTransport()
    with pytest.raises(InterruptProcessingException):
        run_node(transport, image_count=[2])
    # 中断向宿主传播；不计为单图失败、不返回部分结果、不再提交第二项。
    assert len(transport.submitted) <= 1


class LateDownloadTransport(InstantTransport):
    """协调线程在响应被扣住时捕获一次性中断；放行后迟到的响应不得启动下载。"""

    def __init__(self):
        super().__init__([])
        self.submitted_event = threading.Event()
        self.release = threading.Event()
        self.downloaded = threading.Event()
        self.interrupted = False

    def cancel_check(self):
        if self.submitted_event.is_set() and threading.current_thread() is threading.main_thread() and not self.interrupted:
            self.interrupted = True
            raise InterruptProcessingException()

    def opener(self, request, timeout=None):
        self.submitted.append(request.full_url)
        if request.get_method() == "POST":
            self.submitted_event.set()
            self.release.wait(3)
            return _FakeResponse(200, json.dumps({"data": [{"url": "https://cdn.example/result.png"}]}).encode())
        self.downloaded.set()
        response = _FakeResponse(200, png_bytes(RED))
        response.headers = {}
        return response


def test_r1_coordinator_interrupt_blocks_late_download():
    transport = LateDownloadTransport()
    try:
        run_node(transport, api_format=["v1/images"], image_count=[1], **{"api_format.request_format": ["通用"]})
    except InterruptProcessingException:
        pass
    else:
        pytest.fail("协调线程捕获的中断必须向宿主传播")
    calls_at_interrupt = len(transport.submitted)
    transport.release.set()
    assert not transport.downloaded.wait(0.6), "迟到响应不得启动下载"
    assert len(transport.submitted) == calls_at_interrupt


class StalledUploadTransport(RecordingTransport):
    """RunningHub 上传在传输层阻塞；取消后节点必须在检查点退出，不等上传返回。"""

    def __init__(self):
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()
        self.cancelled = threading.Event()

    def opener(self, request, timeout=None):
        self.started.set()
        self.release.wait(4)
        return _FakeResponse(200, json.dumps({"code": 0, "data": {"download_url": "https://cdn.example/x.png"}}).encode())

    def cancel_check(self):
        if self.cancelled.is_set():
            raise InterruptProcessingException()


def test_r1_upload_wait_is_stoppable_before_release():
    transport = StalledUploadTransport()
    outcome = []

    def run_rh():
        try:
            run_node(transport, images={"image_1": [torch.zeros(1, 4, 4, 3)]}, **RH)
        except BaseException as error:  # noqa: BLE001 - 官方中断继承 BaseException
            outcome.append(error)

    worker = threading.Thread(target=run_rh, daemon=True)
    worker.start()
    try:
        assert transport.started.wait(2)
        transport.cancelled.set()
        worker.join(0.5)
        assert not worker.is_alive(), "取消后应在检查点退出本地等待，而非等待上传返回"
        assert isinstance(outcome[0], InterruptProcessingException)
    finally:
        transport.release.set()
        worker.join(2)


def test_r1_batch_exit_is_bounded_after_interrupt(monkeypatch):
    """N 个线程全部阻塞时，中断后整批退出不随线程数线性增长。"""
    import comfy.model_management as mm

    monkeypatch.setattr(mm, "InterruptProcessingException", InterruptProcessingException, raising=False)

    class BlockedAll(InstantTransport):
        def __init__(self):
            super().__init__([gemini_ok() for _ in range(8)])
            self.entered = threading.Event()

        def opener(self, request, timeout=None):
            self.submitted.append(request.full_url)
            self.entered.set()
            self.release.wait(3)
            return _FakeResponse(200, gemini_ok()())

        def cancel_check(self):
            if self.entered.is_set() and threading.current_thread() is threading.main_thread():
                raise InterruptProcessingException()

    transport = BlockedAll()
    transport.release = threading.Event()
    started = time.monotonic()
    with pytest.raises(InterruptProcessingException):
        run_node(transport, image_count=[8])
    elapsed = time.monotonic() - started
    transport.release.set()
    assert elapsed < 0.5, f"中断后退出耗时 {elapsed:.3f}s，应远小于逐线程 join 累加"


# ── R4 已发登记 ──────────────────────────────────────────────────────────


def test_r4_upload_timeout_is_zero_sent_without_billing_hint():
    transport = InstantTransport([TimeoutError("mock")])
    with pytest.raises(ValueError, match="已发 0") as error:
        run_node(transport, images={"image_1": [torch.zeros(1, 4, 4, 3)]}, **RH)
    assert "计费" not in str(error.value)
    assert "未创建" in str(error.value)


def test_r4_pre_transport_failure_is_zero_sent():
    transport = InstantTransport([])
    with patch.object(protocols, "build_generation_request", side_effect=ValueError("local construction failed")):
        with pytest.raises(RuntimeError, match="已发 0") as error:
            run_node(transport, image_count=[1])
    assert "计费" not in str(error.value)
    assert transport.submitted == []


def test_r4_sent_count_matches_opener_calls():
    transport = InstantTransport([gemini_ok(), _FakeResponse(500, b""), gemini_ok()])
    output = run_node(transport, image_count=[3])
    assert len(transport.submitted) == 3
    assert "已发 3，成功 2，失败 1" in output.result[2]


# ── R3 诊断 ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["upload", "create", "download"])
def test_r3_generic_exception_text_never_reaches_status(kind, caplog):
    if kind == "upload":
        transport = InstantTransport([ValueError(MARKER)])
        kwargs = {**RH, "images": {"image_1": [torch.zeros(1, 4, 4, 3)]}}
    else:
        transport = InstantTransport([ValueError(MARKER)])
        kwargs = {"image_count": [1]}
    with pytest.raises((RuntimeError, ValueError)) as error:
        run_node(transport, **kwargs)
    chain = []
    current = error.value
    while current is not None:
        chain.append(str(current))
        # __cause__ or __context__ 被显式 from None 抑制后不进入可见异常链。
        current = None if current.__suppress_context__ else (current.__cause__ or current.__context__)
    assert not any(MARKER in text for text in chain)
    assert MARKER not in caplog.text


def test_r3_url_parser_text_not_in_diagnostics():
    transport = InstantTransport([json.dumps({"data": [{"url": f"https://[{MARKER}]/result.png"}]}).encode()])
    with pytest.raises(RuntimeError, match="结果图片地址不合法") as error:
        run_node(transport, api_format=["v1/images"], image_count=[1], **{"api_format.request_format": ["通用"]})
    assert MARKER not in str(error.value)


def test_r3_upload_non_object_json_is_controlled():
    transport = InstantTransport([b"[]"])
    with pytest.raises(ValueError, match="形态不符合预期") as error:
        run_node(transport, images={"image_1": [torch.zeros(1, 4, 4, 3)]}, **RH)
    assert "已发 0" in str(error.value)


# ── R5 混合空批次 ────────────────────────────────────────────────────────


def test_r5_mixed_valid_and_empty_batch_rejected_before_any_network():
    transport = InstantTransport([gemini_ok()])
    with pytest.raises(ValueError, match="第 2 张收到空批次"):
        run_node(transport, images={"image_1": [torch.ones(1, 4, 4, 3), torch.empty(0, 4, 4, 3)]})
    assert transport.submitted == []


# ── R6 像素检查顺序 ──────────────────────────────────────────────────────


def test_r6_pixel_limit_checked_before_convert(monkeypatch):
    steps = []

    class StubImage:
        size = (11000, 10000)

        def convert(self, mode):
            steps.append("convert")
            return self

    monkeypatch.setattr(protocols.Image, "open", lambda *_: StubImage())
    with pytest.raises(protocols.ProtocolError, match="像素数超过本地解码上限"):
        protocols.decode_image_bytes(b"", "test")
    assert steps == []


# ── R7 Chat 顺序与路径扩展名 ──────────────────────────────────────────────


def test_r7_chat_sources_ordered_by_text_offset():
    body, sources = protocols._scan_chat_text("https://cdn.example/first.png\n![x](https://cdn.example/second.png)")
    assert sources == ["https://cdn.example/first.png", "https://cdn.example/second.png"]
    assert "first.png" not in body and "second.png" not in body


def test_r7_bare_link_requires_path_extension():
    body, sources = protocols._scan_chat_text("https://cdn.example/help?example=demo.png")
    assert sources == []
    assert "demo.png" in body


def test_r7_bare_link_with_image_path_and_query_is_selected():
    _, sources = protocols._scan_chat_text("https://cdn.example/out/demo.png?sig=abc")
    assert sources == ["https://cdn.example/out/demo.png?sig=abc"]


# ── R8 SDK 进度 ──────────────────────────────────────────────────────────


def test_r8_progress_updates_through_sdk_registry(monkeypatch):
    import comfy_execution.progress as sdk_progress

    updates = []

    class Registry:
        def update_progress(self, node_id, value, max_value):
            updates.append((node_id, value, max_value))

    monkeypatch.setattr(sdk_progress, "get_progress_state", lambda: Registry())
    run_node(InstantTransport([gemini_ok(), gemini_ok()]), image_count=[2])
    assert sorted(value for _, value, _ in updates) == [1, 2]
    assert {node_id for node_id, _, _ in updates} == {"MediaToolkit_GenerateImageByAPI"}


def test_r8_progress_uses_executing_context_node_id(monkeypatch):
    import comfy_execution.progress as sdk_progress
    from comfy_execution.utils import CurrentNodeContext

    updates = []

    class Registry:
        def update_progress(self, node_id, value, max_value):
            updates.append(node_id)

    monkeypatch.setattr(sdk_progress, "get_progress_state", lambda: Registry())
    # 工作线程继承协调线程的上下文变量：节点 ID 为当前执行上下文。
    with CurrentNodeContext(prompt_id="p", node_id="42"):
        run_node(InstantTransport([gemini_ok()]), image_count=[1])
    assert updates == ["42"]


# ── R9 量化与上限 ────────────────────────────────────────────────────────


def test_r9_quantization_keeps_baseline_truncation():
    assert protocols.frame_uint8_rgb(torch.full((1, 1, 3), 0.5), "mock")[0, 0].tolist() == [127, 127, 127]


def test_r9_no_single_image_pixel_cap():
    assert not hasattr(protocols, "REFERENCE_MAX_PIXELS")
    # 大图不被编码前像素上限拒绝（只受参考图张数上限约束）。
    frame = torch.zeros(1, 3000, 3000, 3)
    assert protocols.frame_uint8_rgb(frame, "mock").shape == (3000, 3000, 3)
