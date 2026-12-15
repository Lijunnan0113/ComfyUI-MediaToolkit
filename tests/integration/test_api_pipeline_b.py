"""B 组回归：请求编排、取消与输出对齐（IMG-10、IMG-11、IMG-12）。

对应 acceptance.md 的 B01–B09。RunningHub 用 1:1 避免比例缺陷掩盖并发缺陷；
中断通过模拟 comfy.model_management.InterruptProcessingException 一次性抛出来注入。
"""

import base64
import io
import json
import threading
import time

import pytest
from mediatoolkit.core import api_protocols as protocols
from PIL import Image

from .api_pipeline_support import BLUE, RED, SENSITIVE, FakeResponse, RecordingTransport
from .test_api_pipeline_a import chat_ok, gemini_ok, images_ok, run_branch, run_node, three_references

RH = {"api_format": ["runninghub-/openapi/v2"], "api_format.quality": ["high"], "model": ["test-model"],
      "aspect_ratio": ["1:1"]}


def png_bytes(color=(9, 9, 9), size=(5, 5)):
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, format="PNG")
    return stream.getvalue()


class RunningHubTransport(RecordingTransport):
    """RunningHub 四类端点的默认成功脚本；可按序号注入失败。"""

    def __init__(self, fail_upload_at=(), fail_create_at=(), clock=None, poll_states=None, out_size=(5, 5), garbage_download=None):
        super().__init__(clock=clock)
        self.garbage_download = garbage_download
        self.fail_upload_at = set(fail_upload_at)
        self.fail_create_at = set(fail_create_at)
        self.poll_states = poll_states or {}
        self.out_size = out_size
        self.lock = threading.Lock()
        self.sequence = {"upload": 0, "create": 0, "query": 0, "download": 0}

    def opener(self, request, timeout=None):
        url = request.full_url
        if "upload" in url:
            kind = "upload"
        elif "to-image" in url:
            kind = "create"
        elif "query" in url:
            kind = "query"
        else:
            kind = "download"
        with self.lock:
            self.sequence[kind] += 1
            n = self.sequence[kind]
            self.calls.append((url, request.data, timeout))
        if kind == "upload":
            if n in self.fail_upload_at:
                return FakeResponse(200, {"code": 1, "message": SENSITIVE})
            return FakeResponse(200, {"code": 0, "data": {"download_url": f"https://cdn.example/in-{n}.png"}})
        if kind == "create":
            if n in self.fail_create_at:
                raise TimeoutError(SENSITIVE)
            return FakeResponse(200, {"taskId": f"t-{n}"})
        if kind == "query":
            state = self.poll_states.get(n, "SUCCESS")
            return FakeResponse(200, {"status": state, "results": [{"url": f"https://cdn.example/out-{n}.png"}],
                                       "errorMessage": SENSITIVE})
        if self.garbage_download is not None:
            return FakeResponse(200, b"garbage" + self.garbage_download.encode())
        return FakeResponse(200, png_bytes(size=self.out_size))


def run_rh(transport, count=4, images="three", **overrides):
    references = three_references() if images == "three" else images
    return run_node(transport, **{**RH, "image_count": [count], "images": references, **overrides})


# ── B01/B02：上传一次、失败阻断 ─────────────────────────────────────


def test_b01_three_uploads_then_four_creates_with_identical_image_urls():
    transport = RunningHubTransport()
    run_rh(transport, count=4)
    counts = transport.sequence
    assert (counts["upload"], counts["create"], counts["query"], counts["download"]) == (3, 4, 4, 4)
    first_create = next(i for i, (url, _, _) in enumerate(transport.calls) if "to-image" in url)
    last_upload = max(i for i, (url, _, _) in enumerate(transport.calls) if "upload" in url)
    assert last_upload < first_create
    payloads = [json.loads(body) for url, body, _ in transport.calls if "to-image" in url]
    assert all(p["imageUrls"] == ["https://cdn.example/in-1.png", "https://cdn.example/in-2.png", "https://cdn.example/in-3.png"] for p in payloads)


def test_b01_single_image_still_uploads_three_and_zero_images_uploads_none():
    transport = RunningHubTransport()
    run_rh(transport, count=1)
    assert (transport.sequence["upload"], transport.sequence["create"]) == (3, 1)
    transport = RunningHubTransport()
    run_rh(transport, count=2, images={})
    assert transport.sequence["upload"] == 0
    assert all("text-to-image" in url for url, _, _ in transport.calls if "to-image" in url)


def test_b02_upload_failure_blocks_every_create_and_reports_zero_sent():
    transport = RunningHubTransport(fail_upload_at={1})
    with pytest.raises(ValueError, match="上传") as error:
        run_rh(transport, count=4)
    assert "已发 0" in str(error.value)
    assert (transport.sequence["create"], transport.sequence["query"], transport.sequence["download"]) == (0, 0, 0)
    assert transport.sequence["upload"] <= 3  # 不重传


def test_b02_all_uploads_fail_zero_sent():
    transport = RunningHubTransport(fail_upload_at={1, 2, 3})
    with pytest.raises(ValueError, match="已发 0"):
        run_rh(transport, count=4)
    assert transport.sequence["create"] == 0


# ── B03：素材只编码一次，每请求完整 ──────────────────────────────────


@pytest.mark.parametrize("branch", ["gemini", "images", "gpt", "chat"])
def test_b03_each_request_carries_same_complete_media(branch):
    transport = RecordingTransport(
        ("generateContent", gemini_ok()), ("images/edits", images_ok()), ("chat/completions", chat_ok()),
    )
    original = protocols.encode_png
    encoded = []
    def counting(pixels):
        data = original(pixels)
        encoded.append(len(data))
        return data
    protocols.encode_png = counting
    try:
        run_branch(transport, branch, image_count=[4], images=three_references(), model=["m"])
    finally:
        protocols.encode_png = original
    assert transport.count("generateContent") + transport.count("images/edits") + transport.count("chat/completions") == 4
    assert len(encoded) == 3, "三张图各编码一次"
    for body in transport.bodies("generateContent") + transport.bodies("images/edits") + transport.bodies("chat/completions"):
        if branch == "gemini":
            parts = json.loads(body)["contents"][0]["parts"]
            images = [Image.open(io.BytesIO(base64.b64decode(p["inlineData"]["data"]))) for p in parts if "inlineData" in p]
            assert [i.size for i in images] == [(6, 9), (4, 4), (6, 8)]
        elif branch in ("images", "gpt"):
            field = b'name="image[]"' if branch == "gpt" else b'name="image"'
            assert body.count(field) == 3
        else:
            content = json.loads(body)["messages"][0]["content"]
            assert len([c for c in content if c["type"] == "image_url"]) == 3


# ── B04：N=1…16，每编号至多一次创建 ─────────────────────────────────


@pytest.mark.parametrize("count", list(range(1, 17)))
def test_b04_creates_visible_before_first_response_and_no_resubmission(count):
    transport = RecordingTransport()
    gate = threading.Event()
    transport.gate = gate
    transport.plan = [("generateContent", gemini_ok())] * count
    results = []
    thread = threading.Thread(target=lambda: results.append(run_node(transport, image_count=[count])), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while transport.count("generateContent") < count and time.monotonic() < deadline:
        time.sleep(0.005)
    assert transport.count("generateContent") == count
    gate.set()
    thread.join(timeout=30)
    assert not thread.is_alive() and transport.count("generateContent") == count
    assert results[0].result[0].shape[0] == count


def test_b04_rate_limit_and_timeout_do_not_resubmit():
    transport = RecordingTransport(("generateContent", [gemini_ok(), FakeResponse(429, b""), TimeoutError(SENSITIVE), gemini_ok()]))
    output = run_node(transport, image_count=[4])
    assert transport.count("generateContent") == 4
    assert output.result[0].shape[0] == 2
    assert "限流" in output.result[2] and "超时" in output.result[2]
    assert output.result[2].count("远端结果未知") <= 2


# ── B05/B06：一次性宿主中断 ─────────────────────────────────────────


def install_one_shot_interrupt(monkeypatch, transport, after_calls=None):
    """注入一次性宿主中断：官方 InterruptProcessingException 直接继承 BaseException，
    且 throw_exception_if_processing_interrupted 抛出后清除标志（ComfyUI 08ff3c11）。"""
    import comfy.model_management as mm

    fired = threading.Event()

    class InterruptProcessingException(BaseException):
        pass

    mm.InterruptProcessingException = InterruptProcessingException
    def throw():
        if after_calls is not None and transport.count(after_calls[0]) < after_calls[1]:
            return
        if not fired.is_set():
            fired.set()
            raise InterruptProcessingException("simulated host interrupt")
    monkeypatch.setattr(mm, "throw_exception_if_processing_interrupted", throw)
    transport.cancel_hooks.append(throw)
    return fired, InterruptProcessingException


def test_b05_interrupt_before_preparation_makes_zero_network_calls(monkeypatch):
    import comfy.model_management as mm

    class InterruptProcessingException(BaseException):
        pass

    mm.InterruptProcessingException = InterruptProcessingException
    calls = []
    def throw():
        calls.append(1)
        raise InterruptProcessingException("x")
    transport = RunningHubTransport()
    transport.cancel_hooks.append(throw)
    with pytest.raises(InterruptProcessingException):
        run_rh(transport, count=2)
    assert transport.calls == []


@pytest.mark.parametrize("stage", ["upload", "create", "query", "download"])
def test_b05_one_shot_interrupt_during_stage_propagates_and_stops_new_calls(monkeypatch, stage):
    transport = RunningHubTransport()
    keyword = {"upload": "upload", "create": "to-image", "query": "query", "download": "cdn.example/out"}[stage]
    fired, interrupt_type = install_one_shot_interrupt(monkeypatch, transport, (keyword, 1))
    with pytest.raises(interrupt_type):
        run_rh(transport, count=2)
    assert fired.is_set()
    time.sleep(0.05)
    if stage == "upload":
        assert transport.sequence["create"] == 0
    if stage == "create":
        assert transport.sequence["query"] == 0
    if stage == "query":
        assert transport.sequence["download"] == 0
    assert transport.sequence["create"] <= 2


def test_b06_interrupt_exits_while_response_is_still_blocked(monkeypatch):
    transport = RecordingTransport()
    gate = threading.Event()
    transport.gate = gate
    transport.plan = [("generateContent", gemini_ok())] * 2
    entered = threading.Event()
    transport.before_return = lambda url: entered.set()
    results = []

    def run_and_capture():
        try:
            results.append(run_node(transport, image_count=[2]))
        except BaseException as error:  # noqa: BLE001 - 官方中断直接继承 BaseException，用于断言类型
            results.append(error)

    # 中断只在两个请求都已进入传输（响应仍被 gate 阻塞）后才触发。
    _, interrupt_type = install_one_shot_interrupt(monkeypatch, transport, ("generateContent", 2))
    thread = threading.Thread(target=run_and_capture, daemon=True)
    thread.start()
    assert entered.wait(timeout=5)
    time.sleep(0.05)
    thread.join(timeout=2)
    try:
        assert not thread.is_alive(), "节点应在中断后退出，而非等待远端响应"
        assert isinstance(results[0], interrupt_type)
    finally:
        gate.set()
        thread.join(timeout=5)


def test_b05_cancel_check_in_transport_propagates_host_interrupt_not_item_failure():
    class CancellingTransport(RecordingTransport):
        def cancel_check(self):
            raise InterruptedError("host")

    transport = CancellingTransport(("generateContent", gemini_ok()))
    with pytest.raises(InterruptedError):
        run_node(transport, image_count=[2])


# ── B07：轮询预算 ────────────────────────────────────────────────────


class PollTransport(RecordingTransport):
    def __init__(self, states):
        super().__init__()
        self.states = list(states)
        self.tasks = []

    def opener(self, request, timeout=None):
        url = request.full_url
        body = request.data
        with self._lock:
            self.calls.append((url, body, timeout))
        if "query" in url:
            self.tasks.append(json.loads(body)["taskId"])
            state = self.states.pop(0) if self.states else "SUCCESS"
            return FakeResponse(200, {"status": state, "results": [{"url": "https://cdn.example/out.png"}]})
        if "upload" in url:
            return FakeResponse(200, {"code": 0, "data": {"download_url": "https://cdn.example/in.png"}})
        if "to-image" in url:
            return FakeResponse(200, {"taskId": f"t-{self.count('to-image')}"})
        return FakeResponse(200, png_bytes())


def test_b07_poll_intervals_and_budget_boundary():
    transport = PollTransport(["QUEUED", "RUNNING", "RUNNING", "SUCCESS"])
    run_rh(transport, count=1, images={})
    assert transport.clock.slept == [2, 3, 4, 5]
    assert transport.count("query") == 4
    assert all(t == "t-1" for t in transport.tasks)


def test_b07_poll_exhausts_budget_without_extra_query_and_never_recreates():
    transport = PollTransport(["RUNNING"] * 500)
    with pytest.raises(RuntimeError, match="查询超时"):
        run_rh(transport, count=1, images={})
    assert transport.count("to-image") == 1
    assert transport.clock() <= protocols.RH_POLL_TOTAL_SECONDS
    for url, _, timeout in transport.calls:
        if "query" in url:
            assert 1 <= timeout <= protocols.RH_QUERY_TIMEOUT_SECONDS


def test_b07_interleaved_tasks_do_not_cross_poll():
    transport = PollTransport([])
    gate = threading.Event()
    original = transport.opener

    def gated(request, timeout=None):
        if "to-image" in request.full_url:
            gate.wait(timeout=5)
        return original(request, timeout)
    transport.opener = gated
    results = []
    thread = threading.Thread(target=lambda: results.append(run_rh(transport, count=2, images={})), daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while transport.count("to-image") < 2 and time.monotonic() < deadline:
        time.sleep(0.005)
    gate.set()
    thread.join(timeout=10)
    assert results[0].result[0].shape[0] == 2
    assert sorted(transport.tasks) == ["t-1", "t-2"] or sorted(set(transport.tasks)) == ["t-1", "t-2"]


def test_b07_failed_terminal_and_missing_task_id_do_not_recreate():
    transport = PollTransport(["FAILED"])
    with pytest.raises(RuntimeError, match="任务失败") as error:
        run_rh(transport, count=1, images={})
    assert SENSITIVE not in str(error.value)
    assert transport.count("to-image") == 1
    transport = RecordingTransport(("to-image", FakeResponse(200, {"status": "QUEUED"})), ("query", FakeResponse(200, {"status": "SUCCESS", "results": [{"url": "https://cdn.example/o.png"}]})), ("o.png", FakeResponse(200, png_bytes())))
    with pytest.raises(RuntimeError, match="taskId"):
        run_rh(transport, count=1, images={})
    assert transport.count("query") == 0


# ── B08/B09：发送阶段与原编号 ───────────────────────────────────────


def test_b08_sent_then_corrupt_image_reports_sent_with_billing_risk():
    bad = json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": "bm90LWFuLWltYWdl"}}]}}]}).encode()
    transport = RecordingTransport(("generateContent", FakeResponse(200, bad)))
    with pytest.raises(RuntimeError, match="已发 1") as error:
        run_node(transport, image_count=[1])
    assert "可能已计费" in str(error.value) and "请求未发出" not in str(error.value)


def test_b08_create_transport_timeout_counts_as_sent():
    transport = RunningHubTransport(fail_create_at={1})
    with pytest.raises(RuntimeError, match="已发 1") as error:
        run_rh(transport, count=1, images={})
    assert "可能已计费" in str(error.value)


def test_b08_upload_failure_summary_lists_zero_sent_and_reason():
    transport = RunningHubTransport(fail_upload_at={2})
    with pytest.raises(ValueError, match="已发 0") as error:
        run_rh(transport, count=4)
    assert SENSITIVE not in str(error.value)


def test_b09_first_fails_later_sizes_differ_base_is_second_number():
    sizes = {2: (4, 4), 3: (6, 8)}
    transport = RecordingTransport()
    original = transport.opener
    seen = []

    def sized(request, timeout=None):
        if "generateContent" in request.full_url:
            seen.append(1)
            n = len(seen)
            if n == 1:
                with transport._lock:
                    transport.calls.append((request.full_url, request.data, timeout))
                raise TimeoutError("first")
            return gemini_ok(RED if n == 2 else BLUE, sizes[n])
        return original(request, timeout)
    transport.opener = sized
    output = run_node(transport, image_count=[3])
    images = output.result[0]
    assert images.shape == (2, 4, 4, 3)
    status = output.result[2]
    assert "成功编号：2、3" in status and "基准为编号 2" in status and "第 3 张" in status and "缩放" in status
    assert output.result[1] == ""  # RunningHub 纯图无正文


def test_b09_progress_updates_once_per_number_including_failures(monkeypatch):
    """IMG-12 SDK 进度：经真实入口 comfy_execution.progress.get_progress_state().update_progress
    观察更新；不替换被测进度实现。更新以 (value, max) 记录，每个编号完成一次。"""
    import comfy_execution.progress as sdk_progress

    updates = []

    class RecordingRegistry:
        node_ids = []

        def update_progress(self, node_id, value, max_value):
            updates.append((value, max_value))
            self.node_ids.append(node_id)

    monkeypatch.setattr(sdk_progress, "get_progress_state", lambda: RecordingRegistry())
    transport = RecordingTransport(("generateContent", [gemini_ok(), FakeResponse(429, b""), gemini_ok()]))
    run_node(transport, image_count=[3])
    assert updates[-1] == (3, 3)
    assert sorted(v for v, _ in updates) == [1, 2, 3]
    assert len(set(RecordingRegistry.node_ids)) == 1
    assert RecordingRegistry.node_ids[0]


def test_b09_out_of_order_completion_keeps_existing_regression():
    from .test_api_generation_concurrency import test_out_of_order_completion_aligns_by_number
    test_out_of_order_completion_aligns_by_number()
