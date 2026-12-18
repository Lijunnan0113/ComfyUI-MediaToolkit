"""API 图像生成节点层测试（IMG-01/04/05/07 离线模拟）。

核心断言：并发上限与完成补位、乱序部分成功按编号保留原图、宿主列表不触发逐项执行。
"""

import base64
import io
import json
import logging
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from comfy_api.internal import make_locked_method_func
from comfy_api.latest import _io
from mediatoolkit.core import api_protocols as protocols
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI
from PIL import Image

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)


def png_bytes(color, size=(4, 3)):
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, format="PNG")
    return stream.getvalue()


def tensor_from_color(color, size=(4, 3)):
    array = np.asarray(Image.new("RGB", size, color), dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)


def gemini_ok(color=RED, size=(4, 3), text="画好了"):
    b64 = base64.b64encode(png_bytes(color, size)).decode()
    parts = []
    if text:
        parts.append({"text": text})
    parts.append({"inlineData": {"mimeType": "image/png", "data": b64}})
    return json.dumps({"candidates": [{"content": {"parts": parts}}]}).encode()


class _FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, amount=None):
        return self._body


class BarrierTransport:
    """传输屏障：记录每个 POST，直到放行前不返回响应（IMG-04 并发断言接缝）。"""

    def __init__(self, responses):
        self._lock = threading.Lock()
        self.submitted = []
        self._responses = list(responses)
        self._release_event = threading.Event()

    def cancel_check(self):
        pass

    def release(self):
        self._release_event.set()

    def opener(self, request, timeout=None):
        with self._lock:
            self.submitted.append(request.full_url)
        # 屏障：等放行（模拟服务端"暂扣响应"）。
        self._release_event.wait(timeout=5)
        with self._lock:
            body = self._responses.pop(0)
        return _FakeResponse(200, body)


class InstantTransport:
    """即时响应；可按槽位注入响应或异常（乱序/失败/限流脚本）。"""

    def __init__(self, plan):
        self._lock = threading.Lock()
        self.submitted = []
        self.plan = list(plan)

    def cancel_check(self):
        pass

    def opener(self, request, timeout=None):
        with self._lock:
            slot = len(self.submitted)
            self.submitted.append(request.full_url)
        item = self.plan[slot] if slot < len(self.plan) else Exception("unexpected extra request")
        if isinstance(item, Exception):
            raise item
        if isinstance(item, _FakeResponse):
            return item  # 直接给定 HTTP 状态（如 429 限流）：在真实层面模拟，不经传输异常
        body = item() if callable(item) else item
        return _FakeResponse(200, body)


def node_kwargs(**overrides):
    kwargs = {
        "prompt": ["让图 1 的模特穿上图 2 的上衣"],
        "api_format": ["v1beta/models"],
        "api_key": ["test-key"],
        "base_url": ["https://api.apiyi.com"],
        "model": ["gemini-nano-banana-2.1"],
        "image_count": [4],
        "aspect_ratio": ["4:5"],
        "resolution": ["2K"],
        "timeout_seconds": [360],
        "google_search": [False],
    }
    images = overrides.pop("images", {})
    kwargs.update({f"images.{k}": v for k, v in images.items()})
    kwargs.update(overrides)
    if kwargs["api_format"] == ["v1beta/models"]:
        kwargs.setdefault("api_format.response_modalities", ["IMAGE"])
        kwargs.setdefault("api_format.thinking_level", ["medium"])
    return kwargs


def run_node(transport, **overrides):
    """按 execution.py 先展开 Schema，再将列表输入组装为 V3 动态字典。"""
    values = node_kwargs(**overrides)
    live = {k: v[0] if v else None for k, v in values.items()}
    node = GenerateImageByAPI
    node.VALIDATE_CLASS()
    _, _, data = _io.get_finalized_class_inputs(node.INPUT_TYPES(), live)
    inputs = _io.build_nested_inputs(values, data, input_is_list=node.INPUT_IS_LIST)
    data["hidden_inputs"] = {}
    clone = node.PREPARE_CLASS_CLONE(data)
    clone._transport = classmethod(lambda cls: transport)
    return make_locked_method_func(node, node.FUNCTION, clone)(**inputs)


@pytest.mark.parametrize(
    "protocol, selection",
    [
        ("v1beta/models", {"response_modalities": "IMAGE+TEXT", "thinking_level": "high"}),
        ("v1/images", {"request_format": "通用"}),
        ("v1/images", {"request_format": "GPT Image 2", "request_format.quality": "high",
                       "request_format.moderation": "low"}),
        ("v1/chat/completions", {}),
        ("runninghub-/openapi/v2", {"quality": "high"}),
    ],
)
def test_sdk_dynamic_protocol_and_multiline_prompt(monkeypatch, protocol, selection):
    requests = []

    def generate(transport, config, prepared):
        assert isinstance(prepared.data, bytes)
        requests.append((config, config["prompt"]))
        return tensor_from_color(RED), ""

    monkeypatch.setattr(protocols, "execute_generation", generate)
    run_node(
        InstantTransport([]), prompt=["  第一行\n第二行  "], image_count=[1], aspect_ratio=["1:1"],
        api_format=[protocol], **{f"api_format.{k}": [v] for k, v in selection.items()},
    )
    ((config, prompt),) = requests
    assert prompt == "  第一行\n第二行  "
    assert config["api_format"] == protocol
    for name, value in selection.items():
        assert config[name.split(".")[-1]] == value


# ── IMG-01：预检在网络调用前完成 ──────────────────────────────────────


@pytest.mark.parametrize(
    "overrides, match",
    [
        ({"api_key": [""]}, "API Key 未提供"),
        ({"api_key": ["••••••••"]}, "重新填写"),
        ({"api_key": ["mtk-rsa1:bad"]}, "重新填写"),
        ({"api_key": ["test-key\nheader"]}, "无效字符"),
        ({"prompt": ["   "]}, "提示词"),
        ({"prompt": []}, "提示词"),
        ({"prompt": [42]}, "提示词必须是文本"),
        ({"api_format": ["v1beta/models", "v1/images"]}, "接口协议收到多个值"),
        ({"api_format.thinking_level": ["high", "medium"]}, "思考强度收到多个值"),
        ({"api_format": ["runninghub-/openapi/v2"], "api_format.quality": ["low"]}, "画质"),
        ({"api_format": ["v1/images"], "api_format.request_format": ["GPT Image 2"],
          "api_format.request_format.quality": ["high"], "api_format.request_format.moderation": []}, "审核"),
        ({"model": [""]}, "模型名"),
        ({"base_url": ["http://api.apiyi.com"]}, "HTTPS"),
        ({"max_concurrency": [0]}, "最大并发数"),
        ({"max_concurrency": [17]}, "最大并发数"),
        ({"max_concurrency": [True]}, "最大并发数必须是整数"),
        ({"max_concurrency": [2.0]}, "最大并发数必须是整数"),
        ({"max_concurrency": [1, 2]}, "最大并发数收到多个值"),
        ({"image_count": [0]}, "生成张数"),
        ({"image_count": [17]}, "生成张数"),
        ({"image_count": [True]}, "生成张数必须是整数"),
        ({"aspect_ratio": ["9:21"]}, "画面比例"),
        ({"timeout_seconds": [10]}, "单次超时"),
    ],
)
def test_invalid_configuration_fails_before_any_request(monkeypatch, overrides, match):
    monkeypatch.delenv("APIYI_API_KEY", raising=False)
    transport = InstantTransport([])
    with pytest.raises((ValueError, RuntimeError), match=match):
        run_node(transport, **overrides)
    assert transport.submitted == []  # 上传和生成调用数均为零


def test_multi_value_scalar_rejected_not_silently_first():
    transport = InstantTransport([])
    with pytest.raises(ValueError, match="多个值"):
        run_node(transport, prompt=["a", "b"])
    assert transport.submitted == []


# ── IMG-04：最大并发数、补位与取消 ───────────────────────────


@pytest.mark.parametrize("count", list(range(1, 17)))
def test_full_concurrency_when_limit_allows_1_to_16(count):
    transport = BarrierTransport([gemini_ok() for _ in range(count)])

    def run():
        run_node(transport, image_count=[count], max_concurrency=[16])

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    # 屏障未放行前轮询等待提交数达到 N（IMG-04：首个响应返回前已观察到 N 个提交）。
    deadline = time.monotonic() + 10
    while len(transport.submitted) < count and time.monotonic() < deadline:
        time.sleep(0.005)
    assert len(transport.submitted) == count, f"放行前应观察到 {count} 个提交，实际 {len(transport.submitted)}"
    transport.release()
    thread.join(timeout=30)
    assert not thread.is_alive()


def test_concurrency_appended_as_optional_control():
    schema = GenerateImageByAPI.define_schema()
    assert schema.inputs[-1].id == "max_concurrency"
    kind, field = GenerateImageByAPI.INPUT_TYPES()["optional"]["max_concurrency"]
    assert kind == "INT"
    assert (field["default"], field["min"], field["max"]) == (2, 1, 16)


@pytest.mark.parametrize("limit", [None, 1, 3])
def test_rolling_limit_refills_after_failure_and_success(monkeypatch, limit):
    """阻塞首项，其他名额持续推进。缺省参数模拟旧工作流。"""
    cap = limit or 2
    first_wave = threading.Barrier(cap, timeout=3)
    last_started = threading.Event()
    lock = threading.Lock()
    active = set()
    starts = []
    peak = []
    original = protocols.execute_generation

    def tracked(control, config, prepared):
        slot = control._slot_local.slot
        with lock:
            starts.append(slot)
            active.add(slot)
            peak.append(len(active))
        try:
            if slot < cap:
                first_wave.wait()
            if slot == 4:
                last_started.set()
            if cap > 1 and slot == 0:
                assert last_started.wait(3)
            elif slot == 1:
                raise ValueError("local construction failure")
            return original(control, config, prepared)
        finally:
            with lock:
                active.remove(slot)

    monkeypatch.setattr(protocols, "execute_generation", tracked)
    transport = InstantTransport([gemini_ok()] * 4)
    inputs = {} if limit is None else {"max_concurrency": [limit]}
    output = run_node(transport, image_count=[5], **inputs)
    assert sorted(starts) == list(range(5)) and max(peak) == cap
    assert len(transport.submitted) == 4
    assert "成功编号：1、3、4、5" in output.result[2]


def test_each_request_carries_full_reference_group():
    red = tensor_from_color(RED, (6, 9))
    green = tensor_from_color(GREEN, (4, 4))
    captured = []

    def capture_opener(request, timeout=None):
        captured.append(json.loads(request.data.decode()))
        return _FakeResponse(200, gemini_ok())

    transport = InstantTransport([])
    transport.opener = capture_opener
    run_node(transport, images={"image_1": [red], "image_2": [green]}, image_count=[2])
    assert len(captured) == 2
    for payload in captured:
        images = [p for p in payload["contents"][0]["parts"] if "inlineData" in p]
        assert len(images) == 2  # 每个请求都带齐两图


# ── IMG-05：乱序部分成功 ──────────────────────────────────────────────


def test_out_of_order_completion_preserves_pixels_and_numbers(monkeypatch):
    """4、2、3、1 依次返回，3 超时。每个编号的像素和尺寸保持不变。"""
    order = [3, 1, 2, 0]
    ready = [threading.Event() for _ in order]
    ready[3].set()
    images = [torch.zeros(1, h, w, 3) for h, w in [(8, 6), (4, 4), (1, 1), (5, 7)]]

    def generate(control, config, prepared):
        slot = control._slot_local.slot
        assert ready[slot].wait(3)
        pos = order.index(slot)
        if pos + 1 < len(order):
            ready[order[pos + 1]].set()
        if slot == 2:
            raise protocols.ProtocolError("模拟超时")
        return images[slot], f"text-{slot + 1}"

    monkeypatch.setattr(protocols, "execute_generation", generate)
    result = run_node(InstantTransport([]), image_count=[4], max_concurrency=[4]).result
    assert len(result[0]) == 3
    for actual, idx in zip(result[0], [0, 1, 3]):
        assert actual is images[idx]
    assert result[1] == "[1] text-1\n[2] text-2\n[4] text-4"
    assert "成功编号：1、2、4" in result[2] and "第 3 张失败" in result[2]


def test_original_png_sizes_and_edge_pixels_preserved(caplog):
    caplog.set_level(logging.INFO)
    transport = InstantTransport([gemini_ok(RED, (6, 8)), gemini_ok(GREEN, (4, 4))])
    images, _, status = run_node(transport, image_count=[2], max_concurrency=[1]).result
    assert len(images) == 2
    assert torch.equal(images[0], tensor_from_color(RED, (6, 8)))
    assert torch.equal(images[1], tensor_from_color(GREEN, (4, 4)))
    assert all(word not in status + caplog.text for word in ("缩放", "补黑边", "尺寸已对齐", "尺寸基准"))


def test_images_output_is_per_image_list_selectable_by_index(monkeypatch):
    """IMG-05：images 为 is_output_list 逐张列表；按索引取项只得到那一张，而非全部成图。"""
    from mediatoolkit.core.api_batch import BatchControl

    # 明确让编号 2 先进入传输拿到蓝图，编号 1 后拿到红图，验证按编号交付。
    second_returned = threading.Event()
    original = BatchControl.opener

    def reversed_opener(self, request, **kwargs):
        if self._slot_local.slot == 0:
            assert second_returned.wait(3)
        response = original(self, request, **kwargs)
        second_returned.set()
        return response

    monkeypatch.setattr(BatchControl, "opener", reversed_opener)
    transport = InstantTransport([gemini_ok(BLUE, (4, 3)), gemini_ok(RED, (4, 3))])
    output = run_node(transport, image_count=[2])
    images = output.result[0]
    assert isinstance(images, list) and len(images) == 2
    assert all(image.shape == (1, 3, 4, 3) for image in images)
    assert np.allclose(images[0][0, 0, 0].numpy(), np.array(RED, dtype="float32") / 255.0)
    assert np.allclose(images[1][0, 0, 0].numpy(), np.array(BLUE, dtype="float32") / 255.0)
    # 宿主列表选择节点按索引取项：索引 0 是单张 [1,H,W,3]，不是整批。
    assert images[0].shape == (1, 3, 4, 3)
    schema = GenerateImageByAPI.define_schema()
    assert [x.is_output_list for x in schema.outputs] == [True, False, False]
    assert GenerateImageByAPI.GET_NODE_INFO_V1()["output_is_list"] == [True, False, False]


def test_all_failed_raises_chinese_summary_without_placeholders():
    transport = InstantTransport([protocols.ProtocolError("响应中没有任何成图")] * 3)
    with pytest.raises(RuntimeError, match="目标 3，已发 3，成功 0") as exc_info:
        run_node(transport, image_count=[3])
    message = str(exc_info.value)
    assert "test-key" not in message  # 错误不含密钥
    assert "让图 1" not in message  # 不含提示词


def test_rate_limit_keeps_other_results():
    plan = [gemini_ok() for _ in range(16)]
    plan[5] = _FakeResponse(429, b"")  # 限流在真实层面是 HTTP 状态，不是传输异常
    transport = InstantTransport(plan)
    output = run_node(transport, image_count=[16], max_concurrency=[1])
    assert len(output.result[0]) == 5
    assert len(transport.submitted) == 6 and "未提交 10" in output.result[2]
    assert "HTTP 429" in output.result[2]


# ── 取消（IMG-04 场景） ───────────────────────────────────────────────


def test_opener_interrupted_error_is_an_ordinary_transport_failure():
    class CancellingTransport(InstantTransport):
        def opener(self, request, timeout=None):
            with self._lock:
                self.submitted.append(request.full_url)
            raise InterruptedError("transport")

    transport = CancellingTransport([gemini_ok() for _ in range(4)])
    with pytest.raises(RuntimeError, match="已发 4.*InterruptedError"):
        run_node(transport, image_count=[4], max_concurrency=[1])
    assert len(transport.submitted) == 4  # 已发出 4 个，不再补发


# ── IMG-07 / node-package：宿主列表形态 ───────────────────────────────


def test_host_list_image_input_single_batch_not_per_item():
    """宿主列表三图 + 张数 4：一次调度只有 4 个生成请求，各含三图（防逐项收费）。"""
    red = tensor_from_color(RED)
    green = tensor_from_color(GREEN)
    blue = tensor_from_color(BLUE)
    captured = []

    def capture_opener(request, timeout=None):
        captured.append(json.loads(request.data.decode()))
        return _FakeResponse(200, gemini_ok())

    transport = InstantTransport([])
    transport.opener = capture_opener
    # 宿主列表形态：端口 1 一个 list 含三帧（INPUT_IS_LIST 下宿主列表项）。
    run_node(transport, images={"image_1": [red, green, blue]})
    assert len(captured) == 4
    for payload in captured:
        images = [p for p in payload["contents"][0]["parts"] if "inlineData" in p]
        assert len(images) == 3  # 三图都在，不是只取第一张


def test_text_to_image_zero_references():
    transport = InstantTransport([gemini_ok() for _ in range(2)])
    output = run_node(transport, image_count=[2])
    assert len(output.result[0]) == 2


def test_d1_ordinary_cache_no_fingerprint_or_not_idempotent():
    """D1 未决：不设 fingerprint_inputs / not_idempotent（普通缓存）。"""
    assert "fingerprint_inputs" not in GenerateImageByAPI.__dict__
    assert not GenerateImageByAPI.define_schema().not_idempotent


def test_cancel_during_generation_stops_local_wait(monkeypatch, caplog):
    import comfy_execution.progress as progress

    class HostInterrupt(BaseException):
        pass

    transport = BarrierTransport([gemini_ok()] * 5)
    interrupt = HostInterrupt()
    raised, caught, updates, workers = [], [], [], []
    original = transport.opener

    def opener(*args, **kwargs):
        workers.append(threading.current_thread())
        return original(*args, **kwargs)

    def check():
        with transport._lock:
            if len(transport.submitted) == 2 and not raised:
                raised.append(True)
                raise interrupt

    def execute():
        try:
            run_node(transport, image_count=[5], max_concurrency=[2])
        except BaseException as exc:
            caught.append(exc)

    registry = SimpleNamespace(update_progress=lambda **kwargs: updates.append(kwargs))
    monkeypatch.setattr(progress, "get_progress_state", lambda: registry)
    transport.opener = opener
    transport.cancel_check = check
    caplog.set_level(logging.INFO)
    coordinator = threading.Thread(target=execute)
    coordinator.start()
    try:
        coordinator.join(timeout=2)
        assert not coordinator.is_alive() and caught == [interrupt]
        assert len(transport.submitted) == 2 and not updates
    finally:
        transport.release()
        for worker in workers:
            worker.join(timeout=2)
    assert len(transport.submitted) == 2 and not updates
    assert "宿主中断" in caplog.text and "成功" not in caplog.text
