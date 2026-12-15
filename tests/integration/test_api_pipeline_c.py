"""C 组回归：终稿选择、正文分离与密钥保护（IMG-13、IMG-14、IMG-15）。

对应 acceptance.md 的 C01–C08。解析层直接调用 protocols.parse_generation_response，
诊断层经 run_node 观察异常链、日志与状态输出。
"""

import base64
import io
import json
import logging

import pytest
from mediatoolkit.core import api_protocols as protocols
from mediatoolkit.core.api_http import resolve_api_key
from PIL import Image

from .api_pipeline_support import RED, SENSITIVE, FakeResponse, RecordingTransport
from .test_api_pipeline_a import run_branch, run_node, tensor_from_color, three_references

DRAFT = (0, 255, 0)
FINAL = (255, 0, 0)
THOUGHT = (0, 0, 255)
BAD_B64 = "bm90LWFuLWltYWdl"


def png_bytes(color, size=(4, 3)):
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, format="PNG")
    return stream.getvalue()


def b64(color, size=(4, 3)):
    return base64.b64encode(png_bytes(color, size)).decode()


def pixel(tensor):
    return tuple((tensor.squeeze(0).numpy()[0, 0] * 255).astype("uint8"))


def gemini(parts):
    return 200, json.dumps({"candidates": [{"content": {"parts": parts}}]}).encode()


def decode_calls(monkeypatch):
    calls = []
    original = protocols.decode_image_bytes
    def counting(data, label):
        calls.append(len(data))
        return original(data, label)
    monkeypatch.setattr(protocols, "decode_image_bytes", counting)
    return calls


# ── C01/C02：Gemini 终稿 ────────────────────────────────────────────


def test_c01_damaged_draft_does_not_block_valid_final(monkeypatch):
    calls = decode_calls(monkeypatch)
    image, text = protocols.parse_generation_response("v1beta/models", *gemini([
        {"text": "先想一下", "thought": True},
        {"inlineData": {"mimeType": "image/png", "data": BAD_B64}},
        {"text": "草稿完成"},
        {"inlineData": {"mimeType": "image/png", "data": b64(THOUGHT)}, "thought": True},
        {"text": "终稿"},
        {"inlineData": {"mimeType": "image/png", "data": b64(FINAL)}},
        {"text": "还有什么可以帮您？"},
    ]))
    assert pixel(image) == FINAL
    assert text == "草稿完成\n终稿\n还有什么可以帮您？"
    assert calls == [len(png_bytes(FINAL))]  # 只解码一次


@pytest.mark.parametrize("field", ["inlineData", "inline_data"])
@pytest.mark.parametrize("final_part", [
    {"mimeType": "image/png", "data": ""},
    {"mimeType": "image/png"},
    {"mimeType": "image/png", "data": BAD_B64},
    {"mimeType": "image/png", "data": base64.b64encode(b"not-an-image").decode()},
])
def test_c02_invalid_final_never_falls_back_to_draft(field, final_part):
    status, body = gemini([
        {"inlineData": {"mimeType": "image/png", "data": b64(DRAFT)}},
        {field: final_part},
    ])
    with pytest.raises(protocols.ProtocolError):
        protocols.parse_generation_response("v1beta/models", status, body)


def test_c02_declared_non_image_media_never_replaces_image():
    status, body = gemini([
        {"inlineData": {"mimeType": "image/png", "data": b64(DRAFT)}},
        {"inlineData": {"mimeType": "text/plain", "data": b64(FINAL)}},  # 声明为非图像，不占据终稿位置
    ])
    image, text = protocols.parse_generation_response("v1beta/models", status, body)
    assert image is not None and tuple(image.shape[1:3]) == (3, 4)  # 仍是前一个图片段（草稿尺寸 4×3）


def test_c02_thought_only_or_text_only_fails():
    with pytest.raises(protocols.ProtocolError, match="没有任何成图"):
        protocols.parse_generation_response("v1beta/models", *gemini([{"inlineData": {"mimeType": "image/png", "data": b64(THOUGHT)}, "thought": True}]))
    with pytest.raises(protocols.ProtocolError, match="没有任何成图"):
        protocols.parse_generation_response("v1beta/models", *gemini([{"text": "只有文字"}]))


def test_c02_legacy_response_without_mime_still_validates_content():
    image, _ = protocols.parse_generation_response("v1beta/models", *gemini([{"inlineData": {"data": b64(FINAL)}}]))
    assert pixel(image) == FINAL


# ── C03/C04：Chat 解析 ──────────────────────────────────────────────


def chat(content):
    return 200, json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def test_c03_bare_url_line_and_markdown_in_text_array_both_download_once():
    for content in ("https://cdn.example/a.png", [{"type": "text", "text": "![图](https://cdn.example/a.png)"}]):
        transport = RecordingTransport(("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": content}}]}).encode())),
                                       ("cdn.example/a.png", FakeResponse(200, png_bytes(FINAL))))
        output = run_branch(transport, "chat", model=["m"])
        assert pixel(output.result[0][0]) == FINAL
        assert transport.count("cdn.example/a.png") == 1


def test_c03_structured_image_url_and_query_string_line():
    cases = [
        [{"type": "image_url", "image_url": {"url": "https://cdn.example/a.png?sig=MOCK"}}],
        [{"type": "text", "text": "https://cdn.example/a.PNG?x=1"},
         {"type": "text", "text": "正文在下一行"}],
    ]
    for content in cases:
        transport = RecordingTransport(("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": content}}]}).encode())),
                                       ("cdn.example/a.", FakeResponse(200, png_bytes(FINAL))))
        output = run_branch(transport, "chat", model=["m"])
        assert pixel(output.result[0][0]) == FINAL
        assert transport.count("cdn.example/a.") == 1


@pytest.mark.parametrize("content", [
    "请访问 https://example.com/page 了解更多",
    "图片在 https://cdn.example/a.png.exe 文件里",
    "看这个页面：https://cdn.example/a.html",
    "纯文字回复",
])
def test_c03_normal_links_and_text_do_not_download(content):
    transport = RecordingTransport(("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": content}}]}).encode())))
    with pytest.raises(RuntimeError, match="没有任何成图"):
        run_branch(transport, "chat", model=["m"])
    assert transport.count("cdn.example") == 0


def test_c04_markdown_image_with_signature_removed_from_body():
    transport = RecordingTransport(
        ("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": "![x](https://cdn.example/a.png?sig=MOCK)\n完成了\n第二行英文 keep this line"}}]}).encode())),
        ("cdn.example/a.png", FakeResponse(200, png_bytes(FINAL))),
    )
    output = run_branch(transport, "chat", model=["m"])
    assert output.result[1] == "完成了\n第二行英文 keep this line"
    assert "sig=" not in output.result[1] and "![" not in output.result[1]


def test_c04_pure_image_body_is_empty_and_only_first_image_used():
    data_uri = "data:image/png;base64," + b64(DRAFT)
    transport = RecordingTransport(
        ("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": [
            {"type": "image_url", "image_url": {"url": data_uri}},
            {"type": "text", "text": "完成"},
        ]}}]}).encode())),
    )
    output = run_branch(transport, "chat", model=["m"])
    assert pixel(output.result[0][0]) == DRAFT
    assert output.result[1] == "完成"
    transport = RecordingTransport(("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": "![a](https://cdn.example/a.png) ![b](https://cdn.example/b.png)"}}]}).encode())),
                                   ("cdn.example/a.png", FakeResponse(200, png_bytes(FINAL))))
    output = run_branch(transport, "chat", model=["m"])
    assert output.result[1] == "" and transport.count("cdn.example/b.png") == 0


def test_c04_data_uri_in_text_array_not_swallowed_by_next_line():
    transport = RecordingTransport(("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": [
        {"type": "text", "text": "data:image/png;base64," + b64(DRAFT)},
        {"type": "text", "text": "keep this line"},
    ]}}]}).encode())))
    output = run_branch(transport, "chat", model=["m"])
    assert output.result[1] == "keep this line"


def test_c04_bare_data_uri_string_with_trailing_text():
    transport = RecordingTransport(("chat/completions", FakeResponse(200, json.dumps({"choices": [{"message": {"content": "data:image/png;base64," + b64(DRAFT) + "\n完成"}}]}).encode())))
    output = run_branch(transport, "chat", model=["m"])
    assert output.result[1] == "完成" and pixel(output.result[0][0]) == DRAFT


# ── C05：Images 资源检查 ────────────────────────────────────────────


def test_c05_b64_preferred_zero_download_url_only_downloads_once():
    transport = RecordingTransport(("images/generations", FakeResponse(200, json.dumps({"data": [{"b64_json": b64(FINAL), "url": "https://cdn.example/x.png"}]}).encode())))
    output = run_branch(transport, "images", model=["m"])
    assert pixel(output.result[0][0]) == FINAL and transport.count("cdn.example") == 0
    transport = RecordingTransport(("images/generations", FakeResponse(200, json.dumps({"data": [{"url": "https://cdn.example/x.png"}]}).encode())),
                                   ("cdn.example/x.png", FakeResponse(200, png_bytes(FINAL))))
    output = run_branch(transport, "images", model=["m"])
    assert pixel(output.result[0][0]) == FINAL and transport.count("cdn.example/x.png") == 1


@pytest.mark.parametrize("payload, match", [
    ({"data": "not-a-list"}, "data"),
    ({"data": [42]}, "图片项"),
    ({"data": [{"b64_json": BAD_B64}]}, "不是可解码图片"),
    ({"data": [{"url": "http://cdn.example/x.png"}]}, "结果图片地址不合法"),  # 非 HTTPS：受控拒绝，不回显地址
    ({"data": [{"b64_json": b64(FINAL), "url": "https://cdn.example/x.png"}]}, "never"),
])
def test_c05_images_errors_are_controlled_without_alternative_creation(payload, match):
    transport = RecordingTransport(("images/generations", FakeResponse(200, json.dumps(payload).encode())))
    if match == "never":
        run_branch(transport, "images", model=["m"])
        return
    with pytest.raises(RuntimeError, match=match):
        run_branch(transport, "images", model=["m"])
    assert transport.count("images/generations") == 1


def test_c05_redirect_not_followed_and_download_has_no_authorization():
    class Redirect(RecordingTransport):
        def opener(self, request, timeout=None):
            with self._lock:
                self.calls.append((request.full_url, request.data, timeout, dict(request.header_items())))
            if "cdn.example" in request.full_url:
                import urllib.error
                raise urllib.error.HTTPError(request.full_url, 302, "found", {"Location": "https://evil.example/x"}, io.BytesIO(b""))
            return FakeResponse(200, json.dumps({"data": [{"url": "https://cdn.example/x.png"}]}).encode())
    transport = Redirect()
    with pytest.raises(RuntimeError, match="重定向|下载"):
        run_branch(transport, "images", model=["m"])
    download = next(c for c in transport.calls if "cdn.example" in c[0])
    assert not any(k.lower() == "authorization" for k in download[3])


def test_c05_oversized_download_rejected_before_pixel_allocation():
    transport = RecordingTransport(("images/generations", FakeResponse(200, json.dumps({"data": [{"url": "https://cdn.example/x.png"}]}).encode())),
                                   ("cdn.example", FakeResponse(200, b"\x89PNG\r\n" + b"0" * 100)))
    from mediatoolkit.core import api_http
    original = api_http.DOWNLOAD_MAX_BYTES
    api_http.DOWNLOAD_MAX_BYTES = 50
    try:
        with pytest.raises(RuntimeError, match="上限"):
            run_branch(transport, "images", model=["m"])
    finally:
        api_http.DOWNLOAD_MAX_BYTES = original


# ── C06：诊断不含远端原文 ───────────────────────────────────────────


@pytest.mark.parametrize("stage", ["upload", "create", "query", "download", "parse"])
def test_c06_sensitive_markers_never_reach_errors_logs_or_status(stage, caplog):
    from .test_api_pipeline_b import RH, RunningHubTransport

    caplog.set_level(logging.DEBUG)
    if stage == "upload":
        transport = RunningHubTransport(fail_upload_at={1})
    elif stage == "create":
        transport = RunningHubTransport(fail_create_at={1})
    elif stage == "query":
        transport = RunningHubTransport(poll_states={1: "FAILED"})
    elif stage == "download":
        transport = RunningHubTransport(garbage_download=SENSITIVE)
    else:
        transport = RecordingTransport(("generateContent", FakeResponse(200, json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": BAD_B64 + SENSITIVE}}]}}]}).encode())))

    outcome = {}
    try:
        if stage == "parse":
            outcome["output"] = run_node(transport, image_count=[1])
        else:
            outcome["output"] = run_node(transport, **RH, image_count=[2], images=three_references())
    except Exception as error:  # noqa: BLE001 - 收集异常链用于泄露检查
        outcome["error"] = error
        chain = []
        current = error
        while current is not None:
            chain.append(current)
            current = current.__cause__ or current.__context__
        for item in chain:
            assert SENSITIVE not in str(item), f"{stage}: {type(item).__name__} 泄露标记"
    output = outcome.get("output")
    if output is not None:
        assert SENSITIVE not in output.result[2], f"{stage}: 状态输出泄露标记"
    assert "error" in outcome or output is not None
    assert SENSITIVE not in caplog.text
    if "error" in outcome and stage in ("create", "upload"):
        message = str(outcome["error"])
        assert ("已发 1" if stage == "create" else "已发 0") in message


def test_c06_partial_failure_status_keeps_stage_and_billing_hint():
    from .test_api_pipeline_b import RH, RunningHubTransport
    transport = RunningHubTransport(poll_states={1: "FAILED"})
    output = run_node(transport, **RH, image_count=[2], images=three_references())
    status = output.result[2]
    assert SENSITIVE not in status and "失败 1" in status and "可能已计费" in status


def test_c06_malformed_upload_code_is_not_echoed():
    from .test_api_pipeline_b import RH
    transport = RecordingTransport(("upload", FakeResponse(200, {"code": SENSITIVE, "message": SENSITIVE})))
    with pytest.raises(ValueError, match="上传") as error:
        run_node(transport, **RH, image_count=[1], images={"image_1": [tensor_from_color(RED)]})
    assert SENSITIVE not in str(error.value)


# ── C07/C08：凭据连续性 ─────────────────────────────────────────────


def test_c08_env_fallback_only_for_default_gemini_with_empty_key(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-secret")
    assert resolve_api_key("", "v1beta/models", "https://api.apiyi.com/") == "env-secret"
    with pytest.raises(ValueError, match="不继承"):
        resolve_api_key("", "v1beta/models", "https://api.apiyi.com/v1beta/")
    with pytest.raises(ValueError, match="不继承"):
        resolve_api_key("", "v1/images", "https://api.apiyi.com")
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key("••••••••", "v1beta/models", "https://api.apiyi.com")
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key("mtk-rsa1:bad", "v1beta/models", "https://api.apiyi.com")


def test_c08_mask_or_invalid_ciphertext_never_falls_back_to_env(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-secret")
    transport = RecordingTransport()
    with pytest.raises(ValueError, match="重新填写"):
        run_node(transport, api_key=["••••••••"])
    assert transport.calls == []


def test_c08_direct_key_wins_over_env(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-secret")
    assert resolve_api_key("direct", "v1beta/models", "https://api.apiyi.com") == "direct"
