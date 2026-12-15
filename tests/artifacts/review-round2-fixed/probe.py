"""修复后对照探针（fix-api-image-generation-review-round2）：与 tests/artifacts/review-6b22e88/review.py 同场景，
前端三种控件形态全部用真实 SDK 结构绑定。离线诊断，无服务器，无真实网络。"""
import json
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path("tests").resolve()))
import sdk_harness

sdk_harness.install_sdk()
import torch
from mediatoolkit.core import api_protocols as p
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI as N

m = __import__("runpy").run_path("tests/integration/test_api_generation_concurrency.py")
run = m["run_node"]
tclass = m["InstantTransport"]
ok = m["gemini_ok"]
rh = {"api_format": ["runninghub-/openapi/v2"], "api_format.quality": ["high"], "image_count": [1], "images": {"image_1": [torch.zeros(1, 4, 4, 3)]}}
info = N.GET_NODE_INFO_V1()
js = r"""
const fs=require('fs');
const data=JSON.parse(fs.readFileSync(0,'utf8'));
let ext;
const src=fs.readFileSync('web/api_linkage.js','utf8').replace(/^import .*;$/gm,'').replace(/^export /gm,'');
new Function('app',src)({registerExtension(e){ext=e}});
let ratios=data.input.required.aspect_ratio[1].options;
for(const mode of ['sdk+combo','sdk+array']){
 const protocol={name:'api_format',value:'v1beta/models'};
 const ratio={name:'aspect_ratio',value:'4:5',options:mode.endsWith('array')?[...ratios]:{values:[...ratios]}};
 const node={comfyClass:data.name,constructor:{nodeData:data},widgets:[protocol,ratio]};
 ext.nodeCreated(node);
 console.log(mode,'callback',typeof protocol.callback,'ratio',ratio.value);
 ratio.value='1:3';protocol.callback();
 console.log('invalid ratio after refresh',ratio.value, ratio.__mtkPendingReselect === true);
}
"""
subprocess.run(["node", "-e", js], input=json.dumps(info), text=True, check=True)


class InterruptProcessingException(BaseException):
    pass


class Once(tclass):
    def __init__(self):
        super().__init__([ok(), ok()])
        self.trigger = threading.Event()

    def cancel_check(self):
        if threading.current_thread() is not threading.main_thread() and not self.trigger.is_set():
            self.trigger.set()
            raise InterruptProcessingException()


t = Once()
try:
    print("one-shot worker interrupt:", run(t, image_count=[2]).result[2], "actual calls", len(t.submitted))
except InterruptProcessingException:
    print("interrupt propagated")


def attempt(t, **kwargs):
    try:
        print("output:", run(t, **{"image_count": [1], **kwargs}).result[2])
    except BaseException as e:  # noqa: BLE001
        print(type(e).__name__, str(e)[:210])
    print("opener count", len(t.submitted))


print("mixed list with zero batch")
attempt(tclass([ok()]), images={"image_1": [torch.ones(1, 4, 4, 3), torch.empty(0, 4, 4, 3)]})
print("RH upload timeout")
attempt(tclass([TimeoutError("mock")]), **rh)
print("transport ValueError")
attempt(tclass([ValueError("MOCK-SENSITIVE-MARKER")]))
print("pre-transport failure via injected construction failure")
with patch.object(p, "build_generation_request", side_effect=ValueError("local construction failed")):
    attempt(tclass([]))
print("progress")
from types import SimpleNamespace

import comfy_execution.progress as progress

updates = []
with patch.object(progress, "get_progress_state", return_value=SimpleNamespace(update_progress=lambda node_id, value, max_value, image=None: updates.append((node_id, value, max_value)))):
    attempt(tclass([ok(), ok()]), image_count=[2])
print("SDK progress events", len(updates))
print("mixed chat images", p._scan_chat_text("https://cdn.example/first.png\n![x](https://cdn.example/second.png)"))
print("oversize image")
steps = []


class StubImage:
    size = (11000, 10000)

    def convert(self, mode):
        steps.append("convert")
        return self


with patch.object(p.Image, "open", return_value=StubImage()):
    try:
        p.decode_image_bytes(b"", "test")
    except p.ProtocolError:
        steps.append("pixel rejection")
print(steps)
print("blocked RH upload")
started = threading.Event()
release = threading.Event()
cancelled = threading.Event()
outcome = []


class Stall(tclass):
    def opener(self, request, timeout=None):
        started.set()
        release.wait(4)
        return m["_FakeResponse"](200, b'{"code":0,"data":{"download_url":"https://cdn.example/x.png"}}')

    def cancel_check(self):
        if cancelled.is_set():
            raise InterruptProcessingException()


def do_run():
    try:
        run(Stall([]), **rh)
    except BaseException as e:  # noqa: BLE001
        outcome.append(type(e).__name__)


w = threading.Thread(target=do_run)
w.start()
try:
    assert started.wait(2)
    cancelled.set()
    w.join(0.35)
    print("alive after 350 ms before release:", w.is_alive())
finally:
    release.set()
    w.join(2)
print("after release", outcome)
print("one-shot coordinator interrupt and late image download")


class Late(tclass):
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
            return m["_FakeResponse"](200, b'{"data":[{"url":"https://cdn.example/result.png"}]}')
        self.downloaded.set()
        r = m["_FakeResponse"](200, m["png_bytes"](m["RED"]))
        r.headers = {}
        return r


t = Late()
try:
    run(t, api_format=["v1/images"], image_count=[1], **{"api_format.request_format": ["通用"]})
except InterruptProcessingException:
    print("coordinator interrupted, calls so far", len(t.submitted))
finally:
    t.release.set()
print("download after cancellation", t.downloaded.wait(0.6), "calls", len(t.submitted))
print("upload bad JSON top-level")
attempt(tclass([b"[]"]), **rh)
print("raw response diagnostics")
attempt(tclass([b'{"data":[{"url":"https://[MOCK-SENSITIVE-MARKER]/result.png"}]}']), api_format=["v1/images"], **{"api_format.request_format": ["通用"]})
print("bare chat link whose query contains an image name")
print(p._scan_chat_text("https://cdn.example/help?example=demo.png"))
print("input 0.5 quantized to", p.frame_uint8_rgb(torch.full((1, 1, 3), 0.5), "mock")[0, 0].tolist())
