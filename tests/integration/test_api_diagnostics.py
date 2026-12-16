"""经固定 SDK 调度，使用内存 HTTP 报文和可控的并发完成顺序。"""

import io
import logging
import re
import ssl
import threading
from http.client import HTTPResponse
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest
from mediatoolkit.core import api_diagnostics
from mediatoolkit.nodes.image.generate_image_by_api import BatchControl

from .api_pipeline_support import SENSITIVE, FakeResponse, RecordingTransport
from .test_api_pipeline_a import gemini_ok, run_branch, run_node, three_references


def wire_response(payload):
    sock = SimpleNamespace(makefile=lambda *args: io.BytesIO(b"HTTP/1.1 200 OK\r\n" + payload))
    response = HTTPResponse(sock)
    response.begin()
    return response


def batch_lines(caplog):
    return [r.message for r in caplog.records if r.message.startswith("[API图像 ")]


def test_early_failure_logged_while_other_requests_still_blocked(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    release = threading.Event()
    original = BatchControl.opener

    def opener(self, request, **kwargs):
        slot = self._slot_local.slot
        if slot != 2:
            assert release.wait(timeout=3)
        return original(self, request, **kwargs)

    def on_log(record):
        if "#3 失败" in record.getMessage():
            release.set()
        return True

    monkeypatch.setattr(BatchControl, "opener", opener)
    caplog.handler.addFilter(on_log)
    truncated = wire_response(b"Content-Length: 100\r\nX-Request-ID: req-12345678\r\n\r\nabc")
    transport = RecordingTransport(("generateContent", [truncated, gemini_ok(), gemini_ok()]))
    try:
        output = run_node(transport, hidden_node_id="146", image_count=[3], max_concurrency=[3], images=three_references())
    finally:
        caplog.handler.removeFilter(on_log)
    assert len(transport.calls) == 3 and len(output.result[0]) == 2
    status = output.result[2]
    assert "成功编号：1、2" in status and "IncompleteRead" in status and "req-" not in status
    lines = batch_lines(caplog)
    assert len(lines) == 5
    assert all(line.startswith(lines[0].split("]")[0] + "]") for line in lines)
    assert "节点 146" in lines[0] and "参考图 3 张 · 目标 3 张 · 最大并发 3" in lines[0] and "360s" in lines[0]
    assert "#3 失败" in lines[1] and "生成 HTTP 200" in lines[1] and "IncompleteRead" in lines[1]
    assert "已收 3 / 100 B，缺 97 B" in lines[1] and "请求ID=req-12345678" in lines[1]
    assert all("成功 4×3" in line and "req-" not in line for line in lines[2:4])
    assert "部分成功" in lines[-1] and "已发 3 · 成功 2 · 失败 1（#3）" in lines[-1]


def test_chunked_truncation_only_reports_lower_bound(caplog):
    broken = wire_response(b"Transfer-Encoding: chunked\r\n\r\n10\r\nPRIVATE-BODY-123\r\n5\r\nxy")
    with pytest.raises(RuntimeError, match="IncompleteRead"):
        run_node(RecordingTransport(("generateContent", broken)))
    assert "至少收到 16 B，缺口未知" in caplog.text and "PRIVATE-BODY" not in caplog.text
    assert "全部失败" in caplog.text and caplog.text.count("IncompleteRead") == 1


def test_repeated_batches_are_distinct_and_safe(caplog):
    caplog.set_level(logging.INFO)
    transport = RecordingTransport(("generateContent", gemini_ok()))
    for _ in range(2):
        run_node(transport, hidden_node_id="146", base_url=[f"https://api.example/{SENSITIVE}"])
    lines = batch_lines(caplog)
    assert len(lines) == 6 and len(set(re.findall(r"\[API图像 ([a-f0-9]{8})\]", caplog.text))) == 2
    assert SENSITIVE not in caplog.text and "api.example" in lines[0]
    assert "等响应头" in lines[1] and "读取" in lines[1] and "开始请求" not in caplog.text


@pytest.mark.parametrize("bad_id", ["req-1234\nforged", "sk-test1234", "xxxx1234" * 20, "private1234", "prompt1234"])
def test_sensitive_headers_ignored_without_affecting_output(caplog, bad_id):
    caplog.set_level(logging.INFO)
    response = gemini_ok()
    response.headers = {"X-Request-ID": bad_id, "Authorization": SENSITIVE, "Location": SENSITIVE}
    result = run_node(RecordingTransport(("generateContent", response)), api_key=["private1234"], prompt=["prompt1234"])
    assert len(result.result[0]) == 1 and "请求ID" not in caplog.text
    assert bad_id not in caplog.text and SENSITIVE not in caplog.text


@pytest.mark.parametrize(("response", "message"), [
    (TimeoutError(SENSITIVE), "生成 · 未收到响应头"),
    (HTTPError("https://example.org/", 429, SENSITIVE, {"X-Request-ID": "req-87654321"}, None),
     "生成 HTTP 429"),
    (FakeResponse(200, b"not JSON"), "生成 HTTP 200"),
])
def test_response_phases_and_no_retries(response, message, caplog):
    transport = RecordingTransport(("generateContent", response))
    with pytest.raises(RuntimeError):
        run_node(transport)
    assert message in caplog.text and SENSITIVE not in caplog.text and len(transport.calls) == 1
    if "429" in message:
        assert "请求ID=req-87654321" in caplog.text and "限流" in caplog.text
    if "200" in message:
        assert "有效 JSON" in caplog.text and "读取中断" not in caplog.text


def test_creation_query_and_download_have_independent_evidence(caplog):
    caplog.set_level(logging.INFO)
    transport = RecordingTransport(
        ("text-to-image", FakeResponse(200, {"taskId": SENSITIVE}, {"X-Request-ID": "req-12345678"})),
        ("query", [TimeoutError(SENSITIVE), FakeResponse(200, {
            "status": "SUCCESS", "results": [{"url": f"https://cdn.example/a.png?sig={SENSITIVE}"}]
        })]),
        ("cdn.example", TimeoutError(SENSITIVE)),
    )
    with pytest.raises(RuntimeError, match="下载成图失败"):
        run_branch(transport, "runninghub")
    assert len(transport.calls) == 4 and SENSITIVE not in caplog.text
    lines = batch_lines(caplog)
    assert "#1" in lines[1] and "继续等待" in lines[1]
    assert "生成 HTTP 200" in lines[2] and "请求ID=req-12345678" in lines[2]
    assert "查询 HTTP 200" in lines[2] and "下载 · 未收到响应头" in lines[2]


def test_preparation_failure_has_no_charge_warning(caplog):
    transport = RecordingTransport(("upload", TimeoutError(SENSITIVE)))
    with pytest.raises(ValueError, match="未提交"):
        run_branch(transport, "runninghub", images=three_references())
    assert "已发 0" in caplog.text and "上传 · 未收到响应头" in caplog.text
    assert "计费" not in caplog.text and len(transport.calls) == 1


def test_header_wait_and_read_use_distinct_clock_intervals(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    response = gemini_ok()
    transport = RecordingTransport(("generateContent", response))
    monkeypatch.setattr(api_diagnostics, "monotonic", transport.clock)
    transport.before_return = lambda url: transport.sleeper(21.5)
    read = response.read

    def delayed_body():
        transport.sleeper(0.125)
        return read()

    response.read = delayed_body
    run_node(transport)
    assert "等响应头 21.50s · 读取 125ms" in caplog.text
    assert "成功 4×3 | 21.62s" in caplog.text


def test_interrupt_does_not_log_late_success(caplog):
    caplog.set_level(logging.INFO)
    transport = RecordingTransport(("generateContent", gemini_ok()))

    def stop():
        if transport.calls:
            raise InterruptedError()

    transport.cancel_hooks.append(stop)
    with pytest.raises(InterruptedError):
        run_node(transport)
    assert "宿主中断 | 已发 1" in caplog.text and "成功" not in caplog.text


@pytest.mark.parametrize("wrapped", [True, False])
def test_certificate_failure_redacts_details_and_does_not_repeat(wrapped, caplog):
    error = ssl.SSLCertVerificationError(1, SENSITIVE)
    error.library = "SSL"
    error.reason = "CERTIFICATE_VERIFY_FAILED"
    error.verify_code = 20
    error.verify_message = SENSITIVE
    transport = RecordingTransport(("generateContent", URLError(error) if wrapped else error))
    with pytest.raises(RuntimeError) as exc:
        run_node(transport)
    assert len(transport.calls) == 1
    assert "生成 · 未收到响应头" in caplog.text
    for field in ("证书验证失败", "library=SSL", "reason=CERTIFICATE_VERIFY_FAILED", "errno=1", "verify_code=20"):
        assert field in caplog.text
    assert SENSITIVE not in caplog.text + str(exc.getrepr(showlocals=False, style="short"))
    assert "超时或断线" not in caplog.text


@pytest.mark.parametrize(("error", "category"), [
    (ssl.SSLEOFError(8, SENSITIVE), "TLS 连接提前结束"),
    (ssl.SSLError(1, SENSITIVE), "TLS 错误，具体原因未知"),
    (URLError(ConnectionResetError(SENSITIVE)), "连接被重置"),
    (URLError(TimeoutError(SENSITIVE)), "超时（TimeoutError）"),
])
def test_network_failure_after_headers(error, category, caplog):
    def broken_body():
        raise error

    if isinstance(error, ssl.SSLError):
        error.reason = SENSITIVE
        error.library = SENSITIVE
    response = FakeResponse(200, b"", {"X-Request-ID": "req-12345678"})
    response.read = broken_body
    transport = RecordingTransport(("generateContent", [response, gemini_ok()]))
    output = run_node(transport, image_count=[2], max_concurrency=[1])
    assert len(transport.calls) == 2 and "成功编号：2" in output.result[2]
    assert "生成 HTTP 200" in caplog.text and "读取中断" in caplog.text and "req-12345678" in caplog.text
    assert category in caplog.text and category in output.result[2]
    assert SENSITIVE not in caplog.text + output.result[2]


def test_queued_ssl_failure_uses_actual_request_start(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    error = ssl.SSLError(1, SENSITIVE)
    error.library = "SSL"
    error.reason = "WRONG_VERSION_NUMBER"
    transport = RecordingTransport(("generateContent", [gemini_ok(), URLError(error)]))
    monkeypatch.setattr(api_diagnostics, "monotonic", transport.clock)
    transport.before_return = lambda url: transport.sleeper(80 if len(transport.calls) == 1 else 3)
    run_node(transport, max_concurrency=[1], image_count=[2], timeout_seconds=[600])
    assert len(transport.calls) == 2 and transport.calls[1][2] == 600
    second = next(line for line in batch_lines(caplog) if "#2 失败" in line)
    assert "批次 +80.00s 发起" in second and "未收到响应头 · 等待 3.00s" in second
    assert f"请求体 {len(transport.calls[1][1]):,} B" in second
    assert "TLS 协议版本不匹配" in second and "reason=WRONG_VERSION_NUMBER" in second


def test_runninghub_ssl_query_then_download_keeps_stage_and_does_not_recreate(caplog):
    transport = RecordingTransport(
        ("text-to-image", FakeResponse(200, {"taskId": SENSITIVE})),
        ("query", [URLError(ssl.SSLEOFError(8, SENSITIVE)), FakeResponse(200, {
            "status": "SUCCESS", "results": [{"url": f"https://cdn.example/a.png?sig={SENSITIVE}"}]
        })]),
        ("cdn.example", ssl.SSLCertVerificationError(1, SENSITIVE)),
    )
    with pytest.raises(RuntimeError, match="下载成图失败"):
        run_branch(transport, "runninghub")
    assert transport.count("text-to-image") == 1 and transport.count("query") == 2
    assert "查询 · 未收到响应头" in caplog.text and "TLS 连接提前结束" in caplog.text
    assert "下载 · 未收到响应头" in caplog.text and "证书验证失败" in caplog.text
    assert SENSITIVE not in caplog.text


def test_ssl_upload_failure_has_no_generation_or_charge_warning(caplog):
    transport = RecordingTransport(("upload", URLError(ssl.SSLEOFError(8, SENSITIVE))))
    with pytest.raises(ValueError, match="已发 0"):
        run_branch(transport, "runninghub", images=three_references())
    assert "上传 · 未收到响应头" in caplog.text and "TLS 连接提前结束" in caplog.text
    assert "计费" not in caplog.text and SENSITIVE not in caplog.text and len(transport.calls) == 1
