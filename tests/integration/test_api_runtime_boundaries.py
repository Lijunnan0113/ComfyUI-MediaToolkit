"""经 SDK 调度的图像生成边界回归。只使用假传输与内存图片。"""

import json
import logging
import threading
import urllib.request
from types import SimpleNamespace

import pytest
from mediatoolkit.core import api_media
from mediatoolkit.core import api_protocols as protocols
from mediatoolkit.core.api_batch import BatchControl, BatchStopped

from .api_pipeline_support import RED, SENSITIVE, FakeResponse, RecordingTransport
from .test_api_pipeline_a import chat_ok, gemini_ok, run_branch, run_node, tensor_from_color
from .test_api_pipeline_c import b64, gemini, pixel, png_bytes


def test_hidden_stale_values_not_used_by_chat():
    transport = RecordingTransport(("chat/completions", chat_ok()))
    run_branch(transport, "chat", resolution=["obsolete"], google_search=["obsolete"])
    assert len(transport.calls) == 1
    assert b"obsolete" not in transport.calls[0][1]


def test_empty_nested_list_is_skipped():
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, images={"image_1": [tensor_from_color(RED), []]})
    assert transport.count("generateContent") == 1


def test_stopped_at_transport_boundary_does_not_register_or_send():
    transport = RecordingTransport(("mock", gemini_ok()))
    control = BatchControl(transport)
    control.enter_slot(0)
    with control.generation_request():
        opener = control.opener
        control.record_interrupt(InterruptedError())
        with pytest.raises(BatchStopped):
            opener(SimpleNamespace(full_url="mock", data=b""))
    assert not control.sent_slots() and not transport.calls


def test_progress_runs_on_coordinator_in_order(monkeypatch):
    import comfy_execution.progress as progress

    updates = []
    coordinator = threading.get_ident()
    registry = SimpleNamespace(
        update_progress=lambda node_id, value, max_value: updates.append((threading.get_ident(), value, max_value))
    )
    monkeypatch.setattr(progress, "get_progress_state", lambda: registry)
    run_node(RecordingTransport(("generateContent", gemini_ok())), image_count=[4])
    assert updates == [(coordinator, n, 4) for n in range(1, 5)]


def test_stopped_batch_skips_late_response_parsing(monkeypatch):
    transport = RecordingTransport(("generateContent", gemini_ok()))
    parsed = []
    original = protocols.parse_generation_response

    def parse(*args):
        parsed.append(True)
        return original(*args)

    def interrupt_after_send():
        if transport.calls:
            raise InterruptedError()

    transport.cancel_hooks.append(interrupt_after_send)
    monkeypatch.setattr(protocols, "parse_generation_response", parse)
    with pytest.raises(InterruptedError):
        run_node(transport)
    assert len(transport.calls) == 1 and not parsed


@pytest.mark.parametrize("field", ["inlineData", "inline_data"])
@pytest.mark.parametrize("empty", [None, {}, {"data": ""}])
def test_empty_metadata_preserves_valid_image(field, empty):
    parts = [{"inlineData": {"data": b64(RED)}}, {field: empty, "text": "done"}]
    image, text = protocols.parse_generation_response("v1beta/models", *gemini(parts), RecordingTransport())
    assert pixel(image) == RED and text == "done"


@pytest.mark.parametrize("template", ["![test]({}) Done", "{} Done"])
def test_chat_inline_payload_and_english_body(template):
    content = template.format("data:image/png;base64," + b64(RED))
    body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
    image, text = protocols.parse_generation_response("v1/chat/completions", 200, body, RecordingTransport())
    assert text == "Done" and pixel(image) == RED


@pytest.mark.parametrize("branch", ["gemini", "chat", "images", "runninghub"])
def test_non_object_response_is_controlled(branch):
    transport = RecordingTransport(("", FakeResponse(200, [])))
    with pytest.raises(RuntimeError, match="形态不符合预期"):
        run_branch(transport, branch)
    assert len(transport.calls) == 1


@pytest.mark.parametrize("stage", ["address", "construction", "encode", "chat", "download"])
def test_untrusted_diagnostics_do_not_echo(stage, monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise ValueError(SENSITIVE)

    bad_url = f"https://[{SENSITIVE}]/file.png"
    branch, overrides = "gemini", {}
    transport = RecordingTransport()
    if stage == "address":
        overrides["base_url"] = [bad_url]
    elif stage == "construction":
        monkeypatch.setattr(protocols, "build_generation_request", fail)
    elif stage == "encode":
        monkeypatch.setattr(api_media, "encode_png", fail)
        overrides["images"] = {"image_1": [tensor_from_color(RED)]}
    elif stage == "chat":
        branch = "chat"
        transport.plan = [("chat/completions", FakeResponse(200, {"choices": [{"message": {"content": bad_url}}]}))]
    else:
        branch = "images"
        transport.plan = [
            ("generations", FakeResponse(200, {"data": [{"url": "https://cdn.example/file.png"}]})),
            ("cdn.example", ValueError(SENSITIVE)),
        ]
    with pytest.raises((ValueError, RuntimeError)) as exc:
        run_branch(transport, branch, **overrides)
    assert SENSITIVE not in str(exc.getrepr(showlocals=False, style="short")) + caplog.text
    assert len(transport.calls) == {"chat": 1, "download": 2}.get(stage, 0)
    if stage in ("construction", "encode"):
        assert "已发 0" in str(exc.value) and "计费" not in str(exc.value)


def test_untrusted_response_headers_not_logged(caplog):
    transport = RecordingTransport(
        ("generations", FakeResponse(200, {"data": [{"url": "https://cdn.example/file.png"}]})),
        ("cdn.example", FakeResponse(200, png_bytes(RED), {"Content-Type": SENSITIVE})),
    )
    with caplog.at_level(logging.INFO):
        run_branch(transport, "images")
    assert SENSITIVE not in caplog.text


def test_partial_local_failure_does_not_report_failed_request_charges(monkeypatch):
    original = urllib.request.Request
    attempts = iter([True, False])

    def build(*args, **kwargs):
        if next(attempts):
            raise ValueError(SENSITIVE)
        return original(*args, **kwargs)

    monkeypatch.setattr(urllib.request, "Request", build)
    transport = RecordingTransport(("generateContent", gemini_ok()))
    status = run_node(transport, image_count=[2]).result[2]
    assert "已发 1，成功 1，失败 1" in status and len(transport.calls) == 1
    assert SENSITIVE not in status and "计费" not in status


@pytest.mark.parametrize("first", ["data:image/png;base64,%%%", "data:image/png;base64,"])
def test_malformed_first_chat_image_keeps_next_explicit_source(first):
    content = first + "\n![other](https://cdn.example/second.png)"
    transport = RecordingTransport(
        ("chat/completions", FakeResponse(200, {"choices": [{"message": {"content": content}}]})),
        ("cdn.example", FakeResponse(200, png_bytes(RED))),
    )
    output = run_branch(transport, "chat")
    assert pixel(output.result[0][0]) == RED
    assert transport.count("chat/completions") == transport.count("second.png") == 1


def test_malformed_images_payload_uses_same_item_url():
    item = {"b64_json": [SENSITIVE], "url": "https://cdn.example/file.png"}
    transport = RecordingTransport(
        ("generations", FakeResponse(200, {"data": [item]})),
        ("cdn.example", FakeResponse(200, png_bytes(RED))),
    )
    output = run_branch(transport, "images")
    assert pixel(output.result[0][0]) == RED and SENSITIVE not in output.result[2]
    assert transport.count("generations") == transport.count("file.png") == 1
