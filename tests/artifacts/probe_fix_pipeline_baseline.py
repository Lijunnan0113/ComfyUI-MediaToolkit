"""Baseline probe for fix-api-image-generation-pipeline (run against 0965545 behaviour)."""
import base64
import io
import json
import sys
import threading

sys.path.insert(0, "tests")
import sdk_harness

sdk_harness.install_sdk()
sys.path.insert(0, ".")

import mediatoolkit.core.api_protocols as protocols  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402

from tests.integration.test_api_generation_concurrency import (  # noqa: E402
    BLUE,
    GREEN,
    RED,
    InstantTransport,
    _FakeResponse,
    run_node,
    tensor_from_color,
)

GPT = {"api_format.request_format": ["GPT Image 2"], "api_format.request_format.quality": ["high"],
       "api_format.request_format.moderation": ["low"]}


def png_download(color=(1, 2, 3), size=(5, 5)):
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, format="PNG")
    return stream.getvalue()


class Marker(Exception):
    pass


class Rec(InstantTransport):
    """记录 URL/请求体后以标记异常中止（用于只关心地址与请求数的探针）。"""

    def __init__(self, plan=()):
        super().__init__(list(plan))
        self.bodies = []

    def opener(self, request, timeout=None):
        self.submitted.append(request.full_url)
        self.bodies.append(request.data)
        raise Marker()


print("== A01 ==")
for protocol, sel in [("v1beta/models", {}), ("v1/images", {"api_format.request_format": ["通用"]}), ("v1/images", GPT), ("v1/chat/completions", {}),
                      ("runninghub-/openapi/v2", {"api_format.quality": ["high"]})]:
    t = InstantTransport([])
    try:
        run_node(t, api_format=[protocol], aspect_ratio=["4:5"], image_count=[1], **sel)
        print("A01", protocol, sel.get("api_format.request_format"), "-> passed")
    except Exception as e:  # noqa: BLE001
        print("A01", protocol, sel.get("api_format.request_format"), "->", type(e).__name__, str(e)[:60])

print("== A05 ==")
for protocol, sel, url in [("v1/images", {"api_format.request_format": ["通用"]}, "https://relay.example/v1/"), ("v1/chat/completions", {}, "https://relay.example/proxy/v1/"),
                           ("v1beta/models", {}, "https://relay.example/proxy/v1beta/")]:
    t = Rec([])
    try:
        run_node(t, api_format=[protocol], base_url=[url], aspect_ratio=["1:1"], image_count=[1], **sel)
    except Exception:
        pass
    print("A05", protocol, url, "->", t.submitted[0])

print("== A06 ==")
for ch in (1, 3, 4, 2, 5):
    t = Rec([])
    try:
        run_node(t, images={"image_1": [torch.zeros(1, 4, 4, ch)]}, image_count=[1], aspect_ratio=["1:1"])
        print("A06 ch", ch, "-> unexpected success")
    except Exception as e:  # noqa: BLE001
        print("A06 ch", ch, "->", type(e).__name__, str(e)[:90], "| submitted", len(t.submitted))
t = Rec([])
try:
    run_node(t, images={"image_1": [torch.zeros(1, 4, 4, 3, dtype=torch.bfloat16)]}, image_count=[1], aspect_ratio=["1:1"])
    print("A06 bf16 -> passed; submitted", len(t.submitted))
except Marker:
    print("A06 bf16 -> passed; submitted", len(t.submitted))
except Exception as e:  # noqa: BLE001
    print("A06 bf16 ->", type(e).__name__, str(e)[:90], "| submitted", len(t.submitted))


def rh_transport(fail_first_upload=False):
    counts = {"upload": 0, "create": 0, "query": 0, "download": 0}
    lock = threading.Lock()

    class T:
        clock = staticmethod(lambda: 0.0)

        def sleeper(self, s):
            pass

        def cancel_check(self):
            pass

        def opener(self, request, timeout=None):
            url = request.full_url
            with lock:
                if "upload" in url:
                    counts["upload"] += 1
                    kind = "upload"
                elif "to-image" in url:
                    counts["create"] += 1
                    kind = "create"
                elif "query" in url:
                    counts["query"] += 1
                    kind = "query"
                else:
                    counts["download"] += 1
                    kind = "download"
                n = counts[kind]
            if kind == "upload":
                if fail_first_upload and n == 1:
                    return _FakeResponse(200, json.dumps({"code": 1, "message": "MOCK-SENSITIVE-UPLOAD"}).encode())
                return _FakeResponse(200, json.dumps({"code": 0, "data": {"download_url": f"https://cdn.example/in-{n}.png"}}).encode())
            if kind == "create":
                return _FakeResponse(200, json.dumps({"taskId": f"t-{n}"}).encode())
            if kind == "query":
                return _FakeResponse(200, json.dumps({"status": "SUCCESS", "results": [{"url": f"https://cdn.example/out-{n}.png"}]}).encode())
            return _FakeResponse(200, png_download())

    return T(), counts


print("== B01/B02 ==")
red, green, blue = tensor_from_color(RED, (6, 9)), tensor_from_color(GREEN, (4, 4)), tensor_from_color(BLUE, (6, 8))
for fail in (False, True):
    t, counts = rh_transport(fail)
    try:
        out = run_node(t, **{"api_format": ["runninghub-/openapi/v2"], "api_format.quality": ["high"], "image_count": [4],
                             "aspect_ratio": ["1:1"], "model": ["test-model"],
                             "images": {"image_1": [red], "image_2": [green], "image_10": [blue]}})
        print("B01 fail=%s" % fail, counts, "|", out.result[2].splitlines()[0])
    except Exception as e:  # noqa: BLE001
        print("B02 fail=%s" % fail, counts, "->", type(e).__name__, str(e)[:140])

print("== C06 ==")


class RhFail:
    clock = staticmethod(lambda: 0.0)

    def sleeper(self, s):
        pass

    def cancel_check(self):
        pass

    def opener(self, request, timeout=None):
        url = request.full_url
        if "to-image" in url:
            return _FakeResponse(200, json.dumps({"taskId": "t-1", "status": "FAILED", "errorMessage": "MOCK-SENSITIVE-MARKER"}).encode())
        if "query" in url:
            return _FakeResponse(200, json.dumps({"status": "FAILED", "errorMessage": "MOCK-SENSITIVE-MARKER"}).encode())
        return _FakeResponse(200, json.dumps({"code": 0, "data": {"download_url": "https://cdn.example/in-1.png"}}).encode())


t = RhFail()
try:
    run_node(t, api_format=["runninghub-/openapi/v2"], image_count=[1], aspect_ratio=["1:1"], model=["m"])
except Exception as e:  # noqa: BLE001
    print("C06 ->", type(e).__name__, "| marker in str:", "MOCK-SENSITIVE-MARKER" in str(e), "| cause:", type(e.__cause__).__name__, "|", str(e)[:100])

print("== B08 ==")
t = InstantTransport([json.dumps({"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": "bm90LWFuLWltYWdl"}}]}}]}).encode()])
try:
    run_node(t, image_count=[1])
except Exception as e:  # noqa: BLE001
    print("B08 ->", str(e)[:140])

print("== C01 ==")
green_b64 = base64.b64encode(png_download((0, 255, 0))).decode()
draft_bad = json.dumps({"candidates": [{"content": {"parts": [
    {"inlineData": {"mimeType": "image/png", "data": "bm90LWFuLWltYWdl"}},
    {"text": "完成"},
    {"inlineData": {"mimeType": "image/png", "data": green_b64}},
]}}]}).encode()
try:
    img, text = protocols.parse_generation_response("v1beta/models", 200, draft_bad)
    print("C01 ->", img.shape, repr(text))
except Exception as e:  # noqa: BLE001
    print("C01 ->", type(e).__name__, str(e)[:80])

print("== C02 ==")
final_empty = json.dumps({"candidates": [{"content": {"parts": [
    {"inlineData": {"mimeType": "image/png", "data": green_b64}},
    {"inlineData": {"mimeType": "image/png", "data": ""}},
]}}]}).encode()
img, text = protocols.parse_generation_response("v1beta/models", 200, final_empty)
print("C02 ->", img.shape, "(old logic returns draft)")


def chat(content):
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


print("== C03/C04 ==")
cases = [
    ("bare", "https://cdn.example/a.png"),
    ("md", "![img](https://cdn.example/a.png?sig=MOCK)"),
    ("md+text", "![x](https://cdn.example/a.png) 完成了"),
    ("datauri", "data:image/png;base64," + base64.b64encode(png_download()).decode()),
    ("bare+query", "https://cdn.example/a.png?sig=MOCK\n完成"),
]
for label, content in cases:
    try:
        img, text = protocols.parse_generation_response("v1/chat/completions", 200, chat(content))
        print("C03", label, "->", img if isinstance(img, tuple) else img.shape, repr(text))
    except Exception as e:  # noqa: BLE001
        print("C03", label, "->", type(e).__name__, str(e)[:60])
