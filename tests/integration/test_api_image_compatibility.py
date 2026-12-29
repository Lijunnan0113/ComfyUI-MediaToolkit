"""API 生图的代理路径、参考图、成图和服务商诊断回归。"""
import base64
import io
import json
from urllib.error import HTTPError

import pytest
import torch
from PIL import Image

from .api_pipeline_support import SENSITIVE, FakeResponse, RecordingTransport
from .test_api_pipeline_a import chat_ok, decode_first_inline, gemini_ok, images_ok, run_branch, run_node


@pytest.mark.parametrize("as_list", [True, False])
def test_rgba_and_bad_alpha_in_same_group(as_list):
    frames = torch.tensor([[[[1., 0., 0., .5]]], [[[0., 0., 1., float("nan")]]]])
    t = RecordingTransport(("generateContent", gemini_ok()))
    run_node(t, images={"image_1": list(frames.split(1)) if as_list else [frames]})
    [(_, data, _)] = t.calls
    parts = json.loads(data)["contents"][0]["parts"]
    assert decode_first_inline(data).getpixel((0, 0)) == (255, 0, 0, 127)
    with Image.open(io.BytesIO(base64.b64decode(parts[2]["inlineData"]["data"]))) as img:
        assert img.getpixel((0, 0)) == (0, 0, 255)
    assert torch.isnan(frames[-1, 0, 0, 3])


@pytest.mark.parametrize("branch,count,allowed", [
    ("gemini", 15, False), ("gpt", 16, True), ("gpt", 17, False),
    ("images", 17, True), ("chat", 17, True),
])
def test_model_limits(branch, count, allowed):
    t = RecordingTransport(("generateContent", gemini_ok()), ("images/edits", images_ok()), ("chat/", chat_ok()))
    images = {"image_1": [torch.zeros(count, 2, 2, 3)]}
    if allowed:
        run_branch(t, branch, images=images)
        [(_, data, _)] = t.calls
        assert data.count(b"image/png") == count
    else:
        with pytest.raises(ValueError, match="上限"):
            run_branch(t, branch, images=images)
        assert t.calls == []


def test_proxy_prefix_auto_and_custom_model():
    t = RecordingTransport(("generateContent", gemini_ok()))
    run_node(t, base_url=["https://proxy.example/openapi/team/v1beta"], model=["custom"],
             images={"image_16": [torch.zeros(17, 2, 2, 3)]}, **{"api_format.thinking_level": ["auto"]})
    [(url, data, _)] = t.calls
    assert url == "https://proxy.example/openapi/team/v1beta/models/custom:generateContent"
    assert "thinkingConfig" not in json.loads(data)["generationConfig"]
    assert data.count(b"image/png") == 17


@pytest.mark.parametrize("via_url", [False, True])
def test_decodable_tiff_in_gemini_and_download(via_url):
    buf = io.BytesIO()
    Image.new("RGBA", (3, 2), (255, 0, 0, 128)).save(buf, "TIFF")
    raw = buf.getvalue()
    part = {"inlineData": {"data": base64.b64encode(raw).decode(), "mimeType": "image/tiff"}}
    t = RecordingTransport(
        ("generateContent", FakeResponse(200, {"candidates": [{"content": {"parts": [part]}}]})),
        ("generations", FakeResponse(200, {"data": [{"url": "https://cdn.example/img"}]})),
        ("cdn.example", FakeResponse(200, raw)),
    )
    out = run_branch(t, "images" if via_url else "gemini")
    assert len(t.calls) == (2 if via_url else 1)
    [image] = out.result[0]
    assert image.shape == (1, 2, 3, 3) and image[0, 0, 0].tolist() == [1., 0., 0.]


@pytest.mark.parametrize("status,code,message,hint", [
    (403, "insufficient_quota", "用户 [1234567] 配额不足", "insufficient_quota"),
    (429, "RESOURCE_EXHAUSTED", "busy", "RESOURCE_EXHAUSTED"),
    (429, None, "服务器过载", "过载"),
    (403, SENSITIVE, "用户 [1234567] 配额不足", "配额不足"),
])
def test_provider_error_details(status, code, message, hint, caplog):
    raw = json.dumps({"error": {"code": code, "message": message + " " + SENSITIVE}}).encode()
    error = HTTPError("https://proxy.example", status, SENSITIVE, {"Retry-After": "27"}, io.BytesIO(raw))
    t = RecordingTransport(("generateContent", error))
    with pytest.raises(RuntimeError) as exc:
        run_node(t, image_count=[3], max_concurrency=[1], api_key=[SENSITIVE])
    diagnostic = str(exc.value) + caplog.text
    assert hint in caplog.text and hint not in str(exc.value) and "27 秒" in diagnostic
    assert all(x not in diagnostic for x in (SENSITIVE, "1234567", "无权限访问", "可能已计费"))
    assert len(t.calls) == 1


def test_unknown_provider_response_and_single_billing_notice(caplog):
    error = HTTPError("https://proxy.example", 503, SENSITIVE, {"Retry-After": SENSITIVE}, io.BytesIO(b"x"*50000))
    t = RecordingTransport(("generateContent", [error, TimeoutError(SENSITIVE)]))
    with pytest.raises(RuntimeError) as exc:
        run_node(t, image_count=[2], max_concurrency=[1])
    assert str(exc.value).count("可能已计费") == 1
    assert "HTTP 503" in str(exc.value) and len(t.calls) == 2
    assert SENSITIVE not in str(exc.value) + caplog.text


@pytest.mark.parametrize("branch", ["gemini", "images", "chat", "runninghub"])
def test_recover_independent_result_without_recreating(branch):
    good = json.loads(gemini_ok()._body)["candidates"][0]
    b64 = good["content"]["parts"][0]["inlineData"]["data"]
    url = "https://cdn.example/ready.png"
    bad = "https://cdn.example/bad.png"
    t = RecordingTransport(
        ("generateContent", FakeResponse(200, {"candidates": [
            {"content": {"parts": [{"inlineData": {"data": "%%"}}]}}, good,
        ]})),
        ("generations", FakeResponse(200, {"data": [{"url": bad}, {"url": bad}, {"b64_json": b64}]})),
        ("chat/completions", FakeResponse(200, {"choices": [
            {"message": {"content": "no image"}},
            {"message": {"content": None, "images": [{"image_url": {"url": "data:image/png;base64," + b64}}]}},
        ]})),
        ("text-to-image", FakeResponse(200, {"taskId": "test"})),
        ("query", FakeResponse(200, {"status": "SUCCESS", "results": [{"url": bad}, {"url": url}]})),
        ("bad.png", FakeResponse(200, b"broken")),
        ("ready.png", FakeResponse(200, base64.b64decode(b64))),
    )
    [image] = run_branch(t, branch).result[0]
    assert image[0, 0, 0].tolist() == [1., 0., 0.]
    assert len([u for u, body, _ in t.calls if body and "query" not in u]) == 1
    assert t.count("bad.png") == int(branch in ("images", "runninghub"))


def test_creation_headers_stop_new_slots_before_reading_detail(monkeypatch, caplog):
    from mediatoolkit.core.api_batch import BatchControl

    stopped = []
    original = BatchControl.close_dispatch

    def close(control):
        stopped.append(True)
        original(control)

    class Detail(io.BytesIO):
        def read(self, size=-1):
            assert stopped and 0 < size <= 8193
            return super().read(size)

    monkeypatch.setattr(BatchControl, "close_dispatch", close)
    detail = Detail(b'{"error":{"code":"insufficient_quota"}}')
    t = RecordingTransport(("generateContent", HTTPError("https://mock.example", 429, "test", {}, detail)))
    with pytest.raises(RuntimeError, match="HTTP 429"):
        run_node(t, image_count=[4], max_concurrency=[1])
    assert "insufficient_quota" in caplog.text
    assert len(t.calls) == 1 and detail.closed


def test_relay_envelope_with_unpadded_image_and_success_status():
    raw = json.loads(gemini_ok()._body)["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    t = RecordingTransport(("generateContent", FakeResponse(201, {"data": [{"b64_json": raw.rstrip("=")}]})))
    [image] = run_node(t).result[0]
    assert image[0, 0, 0].tolist() == [1., 0., 0.] and len(t.calls) == 1


def test_cancel_after_failed_download_does_not_try_next_url():
    class Interrupted(BaseException):
        pass

    t = RecordingTransport(
        ("generations", FakeResponse(200, {"data": [{"url": "https://cdn.example/a"}, {"url": "https://cdn.example/b"}]})),
        ("cdn.example", FakeResponse(200, b"bad")),
    )

    def stop():
        if t.count("cdn.example"):
            raise Interrupted()

    t.cancel_hooks.append(stop)
    with pytest.raises(Interrupted):
        run_branch(t, "images")
    assert t.count("generations") == 1 and t.count("cdn.example") == 1


@pytest.mark.parametrize("path", [
    "v1beta/models/model:generateContent", "v1/chat/completions", "v1/images/edits",
    "openapi/v2/query", "openapi/v2/media/upload/binary", "openapi/v2/m/image-to-image",
])
def test_complete_endpoint_still_rejected(path):
    t = RecordingTransport()
    with pytest.raises(ValueError, match="完整请求地址"):
        run_node(t, base_url=["https://proxy.example/team/" + path])
    assert not t.calls
