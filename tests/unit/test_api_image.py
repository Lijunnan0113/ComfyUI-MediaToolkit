"""API 图像生成协议层测试（IMG-02/03/06 离线模拟）。

传输层经 core.api_http.Transport 注入；所有响应为固定样本，无真实网络。
"""

import base64
import io
import json
import socket
import urllib.request
from email import policy
from email.parser import BytesParser

import numpy as np
import pytest
import torch
from mediatoolkit.core import api_http, api_media
from mediatoolkit.core import api_protocols as protocols
from mediatoolkit.core.api_http import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    validate_base_url,
    validate_download_url,
    validate_model_id,
)
from PIL import Image


def png_bytes(color, size=(3, 2)):
    image = Image.new("RGB", size, color)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def tensor_from_color(color, size=(3, 2)):
    image = Image.new("RGB", size, color)
    array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)


RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)


def gemini_config(**overrides):
    config = {
        "api_format": "v1beta/models",
        "api_key": "test-key",
        "base_url": DEFAULT_BASE_URL,
        "model": DEFAULT_MODEL,
        "prompt": "让图 1 的模特穿上图 2 的上衣",
        "image_count": 4,
        "aspect_ratio": "4:5",
        "resolution": "2K",
        "thinking_level": "medium",
        "response_modalities": "IMAGE",
        "google_search": False,
        "timeout_seconds": 360,
        "request_format": "通用",
        "quality": "medium",
        "moderation": "auto",
    }
    config.update(overrides)
    return config


class _NoNetworkControl:
    """单元测试用控制桩：无取消、无传输。"""

    def cancel_check(self):
        pass


def prepared_with(images_tensors):
    """按节点路径备料：collect -> prepare_batch_media（编码一次，Gemini 不上传）。"""
    references = api_media.collect_reference_images(
        {f"image_{i + 1}": [t] for i, t in enumerate(images_tensors)}
    )
    return protocols.prepare_batch_media(_NoNetworkControl(), gemini_config(), references)


# ── IMG-02：完整有序参考图 ────────────────────────────────────────────


def test_collect_references_orders_by_port_number_not_arrival():
    red = tensor_from_color(RED)
    blue = tensor_from_color(BLUE)
    # 到达序为 10、2（宿主 dict 顺序不保证数字序）。
    references = api_media.collect_reference_images({"image_10": [blue], "image_2": [red]})
    assert [r.index for r in references] == [1, 2]
    assert (references[0].pixels == np.asarray(Image.new("RGB", (3, 2), RED))).all()
    assert (references[1].pixels == np.asarray(Image.new("RGB", (3, 2), BLUE))).all()


def test_collect_references_expands_batch_frames_red_and_green():
    """设计 §2.2 第 4 点：旧 tensor2pil(...)[0] 只留红图，新实现红绿两帧都保留。"""
    red = tensor_from_color(RED)
    green = tensor_from_color(GREEN)
    batch = torch.cat([red, green], dim=0)  # 端口 1 接红绿两帧批次
    references = api_media.collect_reference_images({"image_1": [batch]})
    assert len(references) == 2
    assert (references[0].pixels[0, 0] == np.array(RED)).all()
    assert (references[1].pixels[0, 0] == np.array(GREEN)).all()


def test_collect_references_keeps_duplicates_skips_empty_and_rejects_extra():
    red = tensor_from_color(RED)
    dup = api_media.collect_reference_images({"image_1": [red], "image_2": [red]})
    assert len(dup) == 2 and dup[0].pixels.shape == dup[1].pixels.shape
    assert api_media.collect_reference_images({}) == ()
    for empty in ([], [torch.zeros(0, 4, 4, 3)], None):
        with pytest.raises(ValueError, match="全部为空"):
            api_media.collect_reference_images({"image_1": empty})
    mixed = api_media.collect_reference_images({"image_1": [torch.zeros(0, 4, 4, 3), red], "image_2": [None, red]})
    assert len(mixed) == 2
    fifteen = {f"image_{i}": [red] for i in range(1, 16)}
    with pytest.raises(ValueError, match="超出本节点上限"):
        api_media.collect_reference_images(fifteen, limit=14)
    with pytest.raises(ValueError, match="image_N"):
        api_media.collect_reference_images({"port_x": [red]})


def test_gemini_request_carries_all_references_in_order():
    """IMG-02 场景：人模、上衣、裤子三图 + 张数 4，单请求内三图齐全且按序、保各自比例。"""
    model_ref = tensor_from_color(RED, size=(6, 9))  # 2:3 人模
    top_ref = tensor_from_color(GREEN, size=(4, 4))  # 1:1 上衣
    pants_ref = tensor_from_color(BLUE, size=(6, 8))  # 3:4 裤子
    prepared = prepared_with([model_ref, top_ref, pants_ref])
    body = protocols.build_generation_request(gemini_config(), prepared)
    url, payload = body.url, json.loads(body.data)
    assert url == f"{DEFAULT_BASE_URL}/v1beta/models/{DEFAULT_MODEL}:generateContent"
    parts = payload["contents"][0]["parts"]
    assert parts[0]["text"].startswith(prepared.prompt)
    images = [p for p in parts if "inlineData" in p]
    assert len(images) == 3  # 不是 1 张，是全部 3 张
    decoded = [Image.open(io.BytesIO(base64.b64decode(p["inlineData"]["data"]))) for p in images]
    assert decoded[0].size == (6, 9) and decoded[1].size == (4, 4) and decoded[2].size == (6, 8)
    assert (np.asarray(decoded[0])[0, 0] == np.array(RED)).all()
    assert payload["generationConfig"]["imageConfig"]["aspectRatio"] == "4:5"
    assert payload["generationConfig"]["imageConfig"]["imageSize"] == "2K"
    assert "tools" not in payload


def test_gemini_request_controls_mapping_and_search():
    prepared = protocols.PreparedMedia("p")
    config = gemini_config(
        aspect_ratio="auto", resolution="4K", thinking_level="high",
        response_modalities="IMAGE+TEXT", google_search=True,
    )
    payload = json.loads(protocols.build_gemini_request(config, prepared).data)
    gen = payload["generationConfig"]
    assert "aspectRatio" not in gen["imageConfig"]  # auto 省略比例
    assert gen["imageConfig"]["imageSize"] == "4K"
    assert gen["responseModalities"] == ["TEXT", "IMAGE"]
    assert gen["thinkingConfig"]["thinkingLevel"] == "high"
    assert payload["tools"] == [{"googleSearch": {}}]


def test_gemini_request_single_version_segment_for_custom_url():
    prepared = protocols.PreparedMedia("p")
    # 节点路径先经 validate_base_url 规范化（去尾斜杠与 /v1beta 段）再构造请求。
    from mediatoolkit.core.api_http import validate_base_url

    config = gemini_config(
        base_url=validate_base_url("https://relay.example/v1beta/", "v1beta/models"),
        model=validate_model_id("my-image"),
    )
    url = protocols.build_gemini_request(config, prepared).url
    assert url == "https://relay.example/v1beta/models/my-image:generateContent"


# ── IMG-03：Images / Chat / RunningHub 请求 ───────────────────────────


def multipart_parts(body):
    header = f"Content-Type: {body.content_type}\r\n\r\n".encode()
    message = BytesParser(policy=policy.default).parsebytes(header + body.data)
    return [(part.get_param("name", header="content-disposition"), part.get_filename(),
             part.get_payload(decode=True)) for part in message.iter_parts()]


def test_images_generations_and_edits_field_split():
    prepared = protocols.PreparedMedia("p")
    config = gemini_config(api_format="v1/images", request_format="通用", aspect_ratio="4:5", resolution="2K")
    body = protocols.build_images_request(config, prepared)
    assert body.url.endswith("/v1/images/generations")
    assert body.content_type == "application/json"
    payload = json.loads(body.data)
    assert payload["response_format"] == "url" and payload["image_size"] == "2K"
    assert payload["aspect_ratio"] == "4:5" and payload["n"] == 1
    # 带图走 edits，M 份文件按序进入同一份 multipart。
    red = tensor_from_color(RED)
    green = tensor_from_color(GREEN)
    prepared2 = prepared_with([red, green])
    body2 = protocols.build_images_request(config, prepared2)
    assert body2.url.endswith("/v1/images/edits")
    parts = multipart_parts(body2)
    files = [part for part in parts if part[1]]
    assert [f[2] for f in files] == list(prepared2.encoded)
    assert [f[0] for f in files] == ["image", "image"]
    assert [f[1] for f in files] == ["image_1.png", "image_2.png"]
    names = [name for name, filename, _ in parts if not filename]
    assert "response_format" in names and "image_size" in names and "aspect_ratio" in names


def test_images_gpt_image2_fields_and_size_mapping():
    prepared = protocols.PreparedMedia("p")
    config = gemini_config(api_format="v1/images", request_format="GPT Image 2", aspect_ratio="1:1", resolution="1K")
    body = protocols.build_images_request(config, prepared)
    assert body.content_type == "application/json"
    payload = json.loads(body.data)
    assert payload["size"] == "1248x1248"  # 1K 档固定表
    assert payload["quality"] == "medium" and payload["moderation"] == "auto"
    assert "aspect_ratio" not in payload and "image_size" not in payload
    # 2K 换算：4:3 → 最接近 16 倍数且面积不超标的像素尺寸。
    config2 = gemini_config(api_format="v1/images", request_format="GPT Image 2", aspect_ratio="4:3", resolution="2K")
    body2 = protocols.build_images_request(config2, prepared)
    size = json.loads(body2.data)["size"]
    w, h = (int(x) for x in size.split("x"))
    assert w % 16 == 0 and h % 16 == 0
    assert w / h == pytest.approx(4 / 3, rel=0.05)
    assert w * h <= 8294400 and max(w, h) <= 3840
    # multipart 的 image[] 字段名。
    prepared3 = prepared_with([tensor_from_color(RED)])
    body3 = protocols.build_images_request(config2, prepared3)
    assert body3.url.endswith("/v1/images/edits")
    parts = multipart_parts(body3)
    files = [part for part in parts if part[1]]
    assert [f[2] for f in files] == list(prepared3.encoded)
    assert [f[0] for f in files] == ["image[]"]
    names = [name for name, filename, _ in parts if not filename]
    assert "size" in names and "quality" in names and "moderation" in names


def test_chat_request_single_message_text_then_images_in_order():
    red = tensor_from_color(RED)
    green = tensor_from_color(GREEN)
    prepared = prepared_with([red, green])
    config = gemini_config(api_format="v1/chat/completions", aspect_ratio="9:16")
    body = protocols.build_generation_request(config, prepared)
    url, payload = body.url, json.loads(body.data)
    assert url.endswith("/v1/chat/completions")
    content = payload["messages"][0]["content"]
    assert content[0]["type"] == "text"
    assert content[0]["text"] == prepared.prompt
    assert content[1] == {"type": "text", "text": "Aspect ratio: 9:16"}
    images = [c for c in content if c["type"] == "image_url"]
    assert len(images) == 2
    first = images[0]["image_url"]["url"]
    assert first.startswith("data:image/png;base64,")
    decoded = Image.open(io.BytesIO(base64.b64decode(first.split(",", 1)[1])))
    assert (np.asarray(decoded)[0, 0] == np.array(RED)).all()  # 第一项是红图
    assert payload["modalities"] == ["text", "image"] and payload["stream"] is False and payload["n"] == 1


def test_runninghub_submit_requires_uploaded_urls_in_order():
    prepared = protocols.PreparedMedia(
        "p", remote_urls=("https://cdn.example/u1.png", "https://cdn.example/u2.png")
    )
    config = gemini_config(
        api_format="runninghub-/openapi/v2", model="rhart-image", resolution="2K", aspect_ratio="16:9"
    )
    body = protocols.build_generation_request(config, prepared)
    url, payload = body.url, json.loads(body.data)
    assert url.endswith("/openapi/v2/rhart-image/image-to-image")
    assert payload["imageUrls"] == ["https://cdn.example/u1.png", "https://cdn.example/u2.png"]  # 完整数组按引用顺序
    assert payload["aspectRatio"] == "16:9" and payload["resolution"] == "2k"
    # 无图走 text-to-image。
    body2 = protocols.build_runninghub_submit(config, protocols.PreparedMedia("p"))
    assert body2.url.endswith("/text-to-image") and "imageUrls" not in json.loads(body2.data)


# ── IMG-03：响应解析（终稿、中间稿、损坏） ─────────────────────────────


def parse_inline(api_format, payload):
    return protocols.parse_generation_response(api_format, 200, json.dumps(payload).encode(), _NoNetworkControl())


def test_gemini_parse_takes_last_draft_and_skips_thought():
    draft = png_bytes(GREEN)
    final = png_bytes(RED)
    result = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "先画个草图", "thought": True},
                        {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(draft).decode()}},
                        {"text": "好的，这是终稿"},
                        {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(final).decode()}},
                        {"text": "还有什么可以帮您？"},
                    ]
                }
            }
        ]
    }
    image, text = parse_inline("v1beta/models", result)
    pixels = (image.squeeze(0).numpy() * 255).astype("uint8")
    assert (pixels[0, 0] == np.array(RED)).all()  # 终稿，不是草稿
    assert text == "好的，这是终稿\n还有什么可以帮您？"  # 思考段不入正文


def test_gemini_parse_corrupted_final_never_falls_back_to_draft():
    draft = png_bytes(GREEN)
    result = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(draft).decode()}},
                        {"inlineData": {"mimeType": "image/png", "data": "bm90LWFuLWltYWdl"}},
                    ]
                }
            }
        ]
    }
    with pytest.raises(protocols.ProtocolError, match="不是可解码图片"):
        parse_inline("v1beta/models", result)


def test_gemini_parse_http_200_without_image_fails():
    result = {"candidates": [{"content": {"parts": [{"text": "只有文字"}]}}]}
    with pytest.raises(protocols.ProtocolError, match="没有任何成图"):
        parse_inline("v1beta/models", result)


def test_images_parse_prefers_b64_then_url(monkeypatch):
    png = png_bytes(RED)
    b64_result = {"data": [{"b64_json": base64.b64encode(png).decode()}]}
    image, _ = parse_inline("v1/images", b64_result)
    assert image.shape[0] == 1
    url_result = {"data": [{"url": "https://cdn.example/out.png"}]}
    checks = []

    def validate(url):
        checks.append(url)
        return validate_download_url(url)

    monkeypatch.setattr(api_http, "validate_download_url", validate)
    transport = FakeTransport([FakeResponse(200, png)])
    downloaded, _ = protocols.parse_generation_response("v1/images", 200, json.dumps(url_result).encode(), transport)
    assert torch.equal(downloaded, tensor_from_color(RED))
    assert transport.calls == [("https://cdn.example/out.png", None)]
    assert checks == ["https://cdn.example/out.png"]
    with pytest.raises(protocols.ProtocolError, match="没有 data 项"):
        parse_inline("v1/images", {"data": []})


def test_chat_parse_data_uri_markdown_and_pure_text():
    png = png_bytes(BLUE)
    data_uri = "data:image/png;base64," + base64.b64encode(png).decode()
    list_result = {"choices": [{"message": {"content": [
        {"type": "text", "text": "画好了"}, {"type": "image_url", "image_url": {"url": data_uri}}
    ]}}]}
    image, text = parse_inline("v1/chat/completions", list_result)
    pixels = (image.squeeze(0).numpy() * 255).astype("uint8")
    assert (pixels[0, 0] == np.array(BLUE)).all()
    assert text == "画好了"
    markdown_result = {"choices": [{"message": {"content": "![图](https://cdn.example/x.png) 完成"}}]}
    transport = FakeTransport([FakeResponse(200, png)])
    downloaded, text = protocols.parse_generation_response(
        "v1/chat/completions", 200, json.dumps(markdown_result).encode(), transport
    )
    assert torch.equal(downloaded, tensor_from_color(BLUE)) and text == "完成"
    assert transport.calls == [("https://cdn.example/x.png", None)]
    pure_text = {"choices": [{"message": {"content": "抱歉我无法生成图片"}}]}
    with pytest.raises(protocols.ProtocolError, match="没有任何成图"):
        parse_inline("v1/chat/completions", pure_text)


def test_non_200_translated_without_server_body():
    with pytest.raises(protocols.ProtocolError, match="限流") as exc_info:
        protocols.parse_generation_response("v1beta/models", 429, b'{"error": "secret-internal"}', _NoNetworkControl())
    assert "secret-internal" not in str(exc_info.value)


# ── IMG-06：连接校验与密钥隔离 ────────────────────────────────────────


def test_base_url_validation_matrix():
    assert validate_base_url("https://api.apiyi.com/", "v1beta/models") == "https://api.apiyi.com"
    assert validate_base_url("https://relay.example/v1beta", "v1beta/models") == "https://relay.example"
    for bad in (
        "http://api.apiyi.com",
        "https://user:pass@api.apiyi.com",
        "https://api.apiyi.com/v1beta/models/x:generateContent",
        "https://api.apiyi.com/?key=1",
        "https://api.apiyi.com/#frag",
        "https://127.0.0.1",
        "https://localhost",
        "",
    ):
        with pytest.raises(ValueError):
            validate_base_url(bad, "v1beta/models")


def test_model_id_validation_matrix():
    assert validate_model_id(" gemini-nano-banana-2.1 ") == "gemini-nano-banana-2.1"
    for bad in ("", "https://x.com/m", "a/b", "..\\x", "m?x=1"):
        with pytest.raises(ValueError):
            validate_model_id(bad)


def test_api_key_priority_direct_then_env_only_for_default_gemini(monkeypatch):
    from mediatoolkit.core.api_http import resolve_api_key

    monkeypatch.setenv("APIYI_API_KEY", "env-secret")
    assert resolve_api_key(" direct ", "v1beta/models", DEFAULT_BASE_URL) == "direct"
    assert resolve_api_key("", "v1beta/models", DEFAULT_BASE_URL) == "env-secret"
    with pytest.raises(ValueError, match="自定义服务地址不继承环境密钥"):
        resolve_api_key("", "v1beta/models", "https://relay.example")
    monkeypatch.delenv("APIYI_API_KEY")
    with pytest.raises(ValueError, match="API Key 未提供"):
        resolve_api_key("", "v1beta/models", DEFAULT_BASE_URL)


def test_download_url_rejects_private_and_non_https():
    assert validate_download_url("https://cdn.example/x.png").startswith("https://")
    for bad in (
        "http://cdn.example/x.png",
        "https://10.0.0.1/x.png",
        "https://192.168.1.2/x.png",
        "https://user:pw@cdn.example/x.png",
        "https://localhost/x.png",
    ):
        with pytest.raises(ValueError):
            validate_download_url(bad)


def test_literal_private_and_reserved_hosts_rejected_without_dns(monkeypatch):
    def fail_resolve(*args, **kwargs):
        raise AssertionError("地址预检不应解析 DNS")

    monkeypatch.setattr(socket, "getaddrinfo", fail_resolve)
    for bad in ("https://198.18.0.7", "https://[fc00::1]", "https://100.64.0.1", "https://127.1", "https://localhost"):
        with pytest.raises(ValueError):
            validate_base_url(bad, "v1beta/models")
        with pytest.raises(ValueError):
            validate_download_url(bad + "/x.png")


def test_transport_does_not_resolve_dns_before_connect(monkeypatch):
    def fail_resolve(*args, **kwargs):
        raise AssertionError("连接前不应解析 DNS")

    monkeypatch.setattr(socket, "getaddrinfo", fail_resolve)
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    opened = []

    class StubResponse:
        status = 200
        code = 200
        msg = "OK"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def info(self):
            return {}

        def read(self, amount=None):
            return b"{}"

    def stub_https_open(self, request):
        opened.append(request.full_url)
        return StubResponse()

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", stub_https_open)
    transport = api_http.default_transport()
    url = "https://api.apiyi.com/v1beta/models/gemini-nano-banana-2.1:generateContent"
    status, body = api_http.send_post(transport, api_http.PostBody.json(url, {"contents": []}), "test-key", 10)
    assert status == 200 and body == b"{}"
    assert opened == [url]


# ── RunningHub 上传/轮询接缝 ─────────────────────────────────────────


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, amount=None):
        return self._body


class FakeTransport:
    def __init__(self, responses):
        import threading

        self.calls = []
        self.responses = list(responses)
        self._lock = threading.Lock()
        self.clock = lambda: 0.0
        self.slept = []

    def sleeper(self, seconds):
        self.slept.append(seconds)

    def cancel_check(self):
        pass

    def opener(self, request, timeout=None):
        with self._lock:
            self.calls.append((request.full_url, request.data))
            response = self.responses.pop(0)
        return response


def test_runninghub_upload_extracts_download_url_and_failure_blocks():
    config = gemini_config(api_format="runninghub-/openapi/v2")
    reference = api_media.ReferenceImage(1, np.asarray(Image.new("RGB", (2, 2), RED)))
    ok = FakeTransport([FakeResponse(200, {"code": 0, "data": {"download_url": "https://cdn.example/a.png"}})])
    url = protocols.runninghub_upload(ok, config, reference)
    assert url == "https://cdn.example/a.png"
    upload_url, body = ok.calls[0]
    assert upload_url.endswith("/openapi/v2/media/upload/binary")
    assert b"PNG" in body  # multipart 内是 PNG 字节
    failed = FakeTransport([FakeResponse(200, {"code": 1, "message": "quota"})])
    with pytest.raises(protocols.ProtocolError, match="上传被拒绝.*未创建任何生成任务"):
        protocols.runninghub_upload(failed, config, reference)


def test_runninghub_poll_budget_and_failed_terminal():
    """沿用源实现轮询预算：间隔 2 起步；FAILED 立即停。"""
    config = gemini_config(api_format="runninghub-/openapi/v2")
    transport = FakeTransport([FakeResponse(200, {"status": "FAILED", "errorMessage": "内容违规"})])
    with pytest.raises(protocols.ProtocolError, match="任务失败"):
        protocols.runninghub_poll(transport, config, "task-1")
    assert transport.slept[0] == 2  # 首间隔 2 秒


def test_runninghub_extract_image_url_shapes():
    assert next(protocols._runninghub_urls({"data": {"url": "https://a/x.png"}})) == "https://a/x.png"
    assert next(protocols._runninghub_urls({"results": ["https://a/y.png"]})) == "https://a/y.png"
    assert next(protocols._runninghub_urls({"status": "SUCCESS"}), None) is None


def test_gemini_large_reference_retains_original_rgb_pixels():
    pixels = np.random.default_rng(7).integers(0, 256, size=(300, 2304, 3), dtype=np.uint8)
    prepared = prepared_with([torch.from_numpy(pixels).float().unsqueeze(0) / 255])
    (data,) = prepared.encoded
    assert len(data) > 1_572_864
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == (2304, 300)
        np.testing.assert_array_equal(np.asarray(image), pixels)
