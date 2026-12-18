"""IMG-17 至 IMG-20。固定 V3 SDK、内存 HTTP 和模拟时钟，禁止联机。"""

import json
import logging
import threading
from types import SimpleNamespace

import pytest
from mediatoolkit.core import api_http, api_media

from .api_pipeline_support import SENSITIVE, FakeResponse, RecordingTransport
from .test_api_diagnostics import wire_response
from .test_api_pipeline_a import png_bytes, run_branch, run_node


@pytest.mark.parametrize("status", [401, 403, 404, 413, 429])
def test_creation_rejection(status):
    transport = RecordingTransport(("generateContent", FakeResponse(status, SENSITIVE)))
    with pytest.raises(RuntimeError) as exc:
        run_node(transport, image_count=[5], max_concurrency=[1])
    assert len(transport.calls) == 1
    assert f"HTTP {status}" in str(exc.value) and SENSITIVE not in str(exc.value)
    assert "目标 5，已发 1，成功 0，失败 1，未提交 4" in str(exc.value)


def download_transport(response):
    url = f"https://cdn.example/a.png?sig={SENSITIVE}"
    return RecordingTransport(("generations", FakeResponse(200, {"data": [{"url": url}]})), ("cdn.example", response))


def test_short_download_rejected_before_decode(caplog, monkeypatch):
    decoded = []
    monkeypatch.setattr(api_media, "decode_image_bytes", lambda *args: decoded.append(True))
    png = png_bytes()
    response = wire_response(f"Content-Length: {len(png)}\r\n\r\n".encode() + png[:-12])
    transport = download_transport(response)
    with pytest.raises(RuntimeError, match="下载.*未收全") as exc:
        run_branch(transport, "images")
    assert not decoded and len(transport.calls) == 2 and SENSITIVE not in str(exc.value) + caplog.text
    assert f"已收 {len(png)-12} / {len(png)} B，缺 12 B" in caplog.text


@pytest.mark.parametrize("mode", ["full", "unknown", "chunked", "broken", "over", "invalid"])
def test_download_boundaries(mode, monkeypatch, caplog):
    png = png_bytes()
    monkeypatch.setattr(api_http, "DOWNLOAD_MAX_BYTES", len(png))
    data = {
        "full": f"Content-Length: {len(png)}\r\n\r\n".encode() + png,
        "unknown": b"\r\n" + png,
        "chunked": f"Transfer-Encoding: chunked\r\n\r\n{len(png):x}\r\n".encode() + png + b"\r\n0\r\n\r\n",
        "broken": b"Transfer-Encoding: chunked\r\n\r\n2\r\nab\r\n3\r\nx",
        "over": b"\r\n" + png + b"x",
        "invalid": b"\r\n" + png[:12],
    }[mode]
    transport = download_transport(wire_response(data))
    errors = {"broken": "未收全", "over": "上限", "invalid": "解码"}
    if mode in errors:
        with pytest.raises(RuntimeError, match=errors[mode]):
            run_branch(transport, "images")
        if mode == "broken":
            assert "缺口未知" in caplog.text
    else:
        assert len(run_branch(transport, "images").result[0]) == 1
    assert len(transport.calls) == 2 and SENSITIVE not in caplog.text


def rh_transport(queries):
    return RecordingTransport(
        ("upload", FakeResponse(200, {"code": 0, "data": {"url": "https://cdn.example/input.png"}})),
        ("to-image", FakeResponse(200, {"taskId": SENSITIVE})),
        ("query", queries),
        ("cdn.example", FakeResponse(200, png_bytes())),
    )


@pytest.mark.parametrize("code,hint", [(401, "鉴权"), (403, "权限")])
def test_query_denied(code, hint, caplog):
    transport = rh_transport(FakeResponse(code, SENSITIVE))
    with pytest.raises(RuntimeError) as error:
        run_branch(transport, "runninghub")
    assert (transport.count("to-image"), transport.count("query"), transport.count("cdn.example"), transport.clock()) == (1, 1, 0, 2)
    message = str(error.value)
    assert all(x in message for x in ("查询", f"HTTP {code}", hint, "可能已计费"))
    assert "超时" not in message and SENSITIVE not in message + caplog.text


@pytest.mark.parametrize("response,reason", [
    (FakeResponse(429, SENSITIVE), "HTTP 429"), (FakeResponse(503, SENSITIVE), "HTTP 503"),
    (TimeoutError(SENSITIVE), "TimeoutError"), (FakeResponse(200, b"bad"), "无法解析"),
])
@pytest.mark.parametrize("recover", [True, False])
def test_transient_query(response, reason, recover, caplog):
    ok = FakeResponse(200, {"status": "SUCCESS", "results": [{"url": "https://cdn.example/a.png"}]})
    transport = rh_transport([response, ok] if recover else response)
    if recover:
        assert len(run_branch(transport, "runninghub").result[0]) == 1
        assert transport.count("query") == 2 and transport.count("cdn.example") == 1
    else:
        with pytest.raises(RuntimeError, match="查询超时") as exc:
            run_branch(transport, "runninghub")
        assert reason in str(exc.value) and SENSITIVE not in str(exc.value)
        assert transport.clock() == 600 and transport.count("cdn.example") == 0
    assert transport.count("to-image") == 1 and SENSITIVE not in caplog.text
    assert all(json.loads(body) == {"taskId": SENSITIVE} for body in transport.bodies("query"))


@pytest.mark.parametrize("state,hint", [("FAILED", "FAILED"), (SENSITIVE, "无法识别")])
def test_terminal_query(state, hint, caplog):
    transport = rh_transport(FakeResponse(200, {"status": state, "errorMessage": SENSITIVE}))
    with pytest.raises(RuntimeError, match=hint) as exc:
        run_branch(transport, "runninghub")
    assert len(transport.calls) == 2 and SENSITIVE not in str(exc.value) + caplog.text


def test_timeout_scopes(caplog):
    from .test_api_pipeline_a import tensor_from_color

    ok = FakeResponse(200, {"status": "SUCCESS", "results": [{"url": "https://cdn.example/a.png"}]})
    transport = rh_transport([FakeResponse(429, {}), ok])

    def advance(url):
        if "query" in url and transport.count("query") == 1:
            transport.clock.now += 590

    transport.before_return = advance
    with caplog.at_level(logging.INFO):
        run_branch(transport, "runninghub", images={"image_1": [tensor_from_color((1, 2, 3))]}, timeout_seconds=[600])
    assert [t for _, _, t in transport.calls] == [60, 600, 30, 5, 120]
    assert "生成请求超时 600s" in caplog.text


@pytest.mark.parametrize("code", [413, 429])
def test_creation_stops_only_new_slots(code, monkeypatch, caplog):
    import comfy_execution.progress as progress

    from .test_api_pipeline_a import gemini_ok

    updates = []
    coordinator = threading.get_ident()
    release = threading.Event()
    ready = threading.Barrier(2)

    def update(**kwargs):
        updates.append((threading.get_ident(), kwargs["value"], kwargs["max_value"]))
        release.set()

    def reject():
        ready.wait(2)
        return FakeResponse(code, SENSITIVE)

    def succeed():
        ready.wait(2)
        assert release.wait(2)
        return gemini_ok()

    registry = SimpleNamespace(update_progress=update)
    monkeypatch.setattr(progress, "get_progress_state", lambda: registry)
    transport = RecordingTransport(("generateContent", [reject, succeed]))
    output = run_node(transport, image_count=[5], max_concurrency=[2])
    assert len(transport.calls) == 2 and len(output.result[0]) == 1
    assert "目标 5，已发 2，成功 1，失败 1，未提交 3" in output.result[2]
    assert "3、4、5" in output.result[2] and "未提交 3（#3、#4、#5）" in caplog.text
    assert updates == [(coordinator, n, 5) for n in range(1, 6)]


@pytest.mark.parametrize("stage,expected", [("query", 3), ("download", 3), ("generation", 1)])
def test_only_creation_can_stop_dispatch(stage, expected):
    denied = FakeResponse(403, SENSITIVE)
    ok = FakeResponse(200, {"status": "SUCCESS", "results": [{"url": "https://cdn.example/a.png"}]})
    transport = RecordingTransport(
        ("to-image", denied if stage == "generation" else FakeResponse(200, {"taskId": SENSITIVE})),
        ("query", denied if stage == "query" else ok), ("cdn.example", denied),
    )
    with pytest.raises(RuntimeError, match=f"已发 {expected}"):
        run_branch(transport, "runninghub", image_count=[3], max_concurrency=[1])
    assert transport.count("to-image") == expected


@pytest.mark.parametrize("branch", ["gemini", "chat", "gpt", "images", "runninghub"])
@pytest.mark.parametrize("ratio", ["auto", "4:5"])
def test_effective_auto(branch, ratio, caplog):
    from .test_api_pipeline_a import chat_ok, gemini_ok, images_ok

    ok = FakeResponse(200, {"status": "SUCCESS", "results": [{"url": "https://cdn.example/a.png"}]})
    sizes = []
    for resolution in ("1K", "4K"):
        response = {"gemini": gemini_ok(), "chat": chat_ok()}.get(branch, images_ok())
        transport = rh_transport(ok) if branch == "runninghub" else RecordingTransport(("", response))
        caplog.clear()
        with caplog.at_level(logging.INFO):
            run_branch(transport, branch, aspect_ratio=[ratio], resolution=[resolution])
        body = json.loads(transport.bodies("to-image" if branch == "runninghub" else "")[0])
        auto = ratio == "auto"
        if branch == "gemini":
            shape = body["generationConfig"]["imageConfig"]
            assert shape.get("aspectRatio") == (None if auto else ratio) and shape["imageSize"] == resolution
        elif branch == "images":
            assert body.get("aspect_ratio") == (None if auto else ratio) and body["image_size"] == resolution
        elif branch == "gpt":
            sizes.append(body["size"])
            assert (body["size"] == "auto") == auto
            if auto:
                assert "size=auto" in caplog.text and "不生效" in caplog.text
        elif branch == "chat":
            assert any("4:5" in item["text"] for item in body["messages"][0]["content"]) != auto
            assert "resolution" not in body
        else:
            assert body.get("aspectRatio") == (None if auto else ratio) and body["resolution"] == resolution.lower()
            if auto:
                assert "不发送比例" in caplog.text
        assert (resolution in caplog.text) == (branch != "chat" and not (branch == "gpt" and auto))
    if sizes:
        assert (sizes[0] == sizes[1]) == auto


def test_poll_cancel_near_deadline_never_queries_again():
    class HostInterrupt(BaseException):
        pass

    transport = rh_transport(FakeResponse(503, SENSITIVE))
    before = []

    def stop():
        if transport.clock() >= 598 and not before:
            before.append(len(transport.calls))
            raise HostInterrupt()

    transport.cancel_hooks.append(stop)
    with pytest.raises(HostInterrupt):
        run_branch(transport, "runninghub")
    assert before == [len(transport.calls)] and transport.count("to-image") == 1


@pytest.mark.parametrize("status", [401, 403, 404, 413, 429])
def test_rejection_during_progress_closes_admission_before_queue_drain(monkeypatch, status):
    import comfy_execution.progress as progress
    from mediatoolkit.core import api_batch

    from .test_api_pipeline_a import gemini_ok

    updating = threading.Event()
    queued = threading.Event()
    seen = []

    class ObservedQueue(api_batch.SimpleQueue):
        def put(self, event):
            super().put(event)
            if event.reason:
                queued.set()

    def update(value, **kwargs):
        seen.append(value)
        if value == 1:
            updating.set()
            if not queued.wait(3):
                seen.append("missing rejection")

    def reject():
        assert updating.wait(3)
        return FakeResponse(status, SENSITIVE)

    monkeypatch.setattr(api_batch, "SimpleQueue", ObservedQueue)
    monkeypatch.setattr(progress, "get_progress_state", lambda: SimpleNamespace(update_progress=update))
    transport = RecordingTransport(("generateContent", [gemini_ok(), reject, gemini_ok()]))
    images, _, summary = run_node(transport, image_count=[5], max_concurrency=[2]).result
    assert seen == [1, 2, 3, 4, 5]
    assert len(transport.calls) == 2 and len(images) == 1
    assert f"HTTP {status}" in summary and "已发 2，成功 1，失败 1，未提交 3" in summary


@pytest.mark.parametrize("stage,failure", [
    ("transport", TimeoutError(SENSITIVE)), ("transport", FakeResponse(503, {})),
    ("transport", FakeResponse(200, b"bad")), ("parse", FakeResponse(200, b"bad")),
])
def test_late_query_failure_after_interruption_is_silent(stage, failure, monkeypatch, caplog):
    from mediatoolkit.core import api_protocols

    class HostInterrupt(BaseException):
        pass

    transport = rh_transport(failure)
    pending = threading.Event()
    release = threading.Event()
    workers = []

    def block():
        workers.append(threading.current_thread())
        pending.set()
        release.wait(3)

    def block_query(url):
        if "query" in url:
            block()

    def interrupt():
        if pending.is_set():
            raise HostInterrupt()

    if stage == "parse":
        parse = api_protocols._parse_json

        def delayed(body, label):
            if body == b"bad":
                block()
            return parse(body, label)

        monkeypatch.setattr(api_protocols, "_parse_json", delayed)
    else:
        transport.before_return = block_query
    transport.cancel_hooks.append(interrupt)
    caplog.set_level(logging.INFO)
    try:
        with pytest.raises(HostInterrupt):
            run_branch(transport, "runninghub")
        assert len(workers) == 1 and workers[0].is_alive()
        assert "宿主中断" in caplog.text
        before = len(caplog.records)
    finally:
        release.set()
        for worker in workers:
            worker.join(3)
    assert not workers[0].is_alive() and len(transport.calls) == 2
    assert len(caplog.records) == before and "继续等待" not in caplog.text


def test_runninghub_rejection_allows_inflight_task_to_finish(monkeypatch):
    """一项正在查询时另一项创建被限流。关闭新编号后，原任务仍能取图。"""
    import comfy_execution.progress as progress

    querying = threading.Event()
    rejected = threading.Event()
    updates = []

    def update(value, **kwargs):
        updates.append(value)
        rejected.set()

    def reject():
        assert querying.wait(3)
        return FakeResponse(429, SENSITIVE)

    def complete():
        querying.set()
        assert rejected.wait(3)
        return FakeResponse(200, {"status": "SUCCESS", "results": [{"url": "https://cdn.example/out.png"}]})

    monkeypatch.setattr(progress, "get_progress_state", lambda: SimpleNamespace(update_progress=update))
    transport = RecordingTransport(
        ("to-image", [FakeResponse(200, {"taskId": "mock-id"}), reject]),
        ("query", complete),
        ("cdn.example", FakeResponse(200, png_bytes())),
    )
    images, _, status = run_branch(transport, "runninghub", image_count=[5], max_concurrency=[2]).result
    assert transport.count("to-image") == 2 and transport.count("cdn.example") == 1
    assert [json.loads(body) for body in transport.bodies("query")] == [{"taskId": "mock-id"}]
    assert len(images) == 1 and "已发 2，成功 1，失败 1，未提交 3" in status
    assert "HTTP 429" in status and updates == [1, 2, 3, 4, 5]
