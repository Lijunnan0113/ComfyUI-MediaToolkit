"""IMG-21。检查每批构造次数、独立传输、阶段归属和取消边界。"""

import base64
import json
import threading

import pytest
from mediatoolkit.core import api_http, api_protocols

from .api_pipeline_support import SENSITIVE, RecordingTransport
from .test_api_pipeline_a import BRANCHES, chat_ok, gemini_ok, images_ok, run_branch, run_node, three_references
from .test_api_pipeline_b import RunningHubTransport


@pytest.mark.parametrize("branch", BRANCHES)
@pytest.mark.parametrize("with_images", [True, False])
def test_one_immutable_body_per_batch(branch, with_images, monkeypatch):
    response = {"gemini": gemini_ok(), "chat": chat_ok()}.get(branch, images_ok())
    refs = three_references() if with_images else {}
    rh = branch == "runninghub"
    transport = RunningHubTransport() if rh else RecordingTransport(("", response))
    encode, dump, multipart = base64.b64encode, json.dumps, api_http._multipart_body
    send = transport.opener
    encoded, serialized, requests = [], [], []

    def count_encode(value, *args, **kwargs):
        encoded.append(len(value))
        return encode(value, *args, **kwargs)

    def count_json(value, *args, **kwargs):
        # 排除模拟响应和查询，只计创建正文。
        if isinstance(value, dict) and value.keys() & {"contents", "messages", "prompt"}:
            serialized.append("json")
        return dump(value, *args, **kwargs)

    def count_multipart(fields, files):
        if fields:
            serialized.append("multipart")
        return multipart(fields, files)

    def opener(request, **kwargs):
        if not rh or "to-image" in request.full_url:
            requests.append(request)
        return send(request, **kwargs)

    monkeypatch.setattr(base64, "b64encode", count_encode)
    monkeypatch.setattr(json, "dumps", count_json)
    monkeypatch.setattr(api_http, "_multipart_body", count_multipart)
    transport.opener = opener
    result = run_branch(transport, branch, images=refs, image_count=[3], max_concurrency=[3]).result
    assert len(requests) == len(result[0]) == 3 and "已发 3，成功 3" in result[2]
    assert len({id(req) for req in requests}) == len({id(req.headers) for req in requests}) == 3
    assert all(isinstance(req.data, bytes) and req.data == requests[0].data for req in requests)
    if rh:
        assert transport.sequence == {"upload": len(refs), "create": 3, "query": 3, "download": 3}
        assert sorted(json.loads(b)["taskId"] for b in transport.bodies("query")) == ["t-1", "t-2", "t-3"]
    editing = with_images and branch in ("gpt", "images")
    if editing:
        for req in requests:
            boundary = req.get_header("Content-type").split("boundary=")[1].encode()
            assert req.data.endswith(b"--" + boundary + b"--\r\n")
            positions = [req.data.index(f"image_{n}.png".encode()) for n in range(1, 4)]
            assert positions == sorted(positions)
    assert (len(encoded), serialized) == (len(refs) if branch in ("gemini", "chat") else 0,
                                          ["multipart" if editing else "json"])
    assert all(req.data is requests[0].data for req in requests)


def test_preparation_failure_never_creates(monkeypatch, caplog):
    transport = RunningHubTransport()
    attempts = []

    def fail(*args):
        attempts.append(True)
        raise ValueError(SENSITIVE)

    monkeypatch.setattr(api_protocols, "build_generation_request", fail)
    with pytest.raises(RuntimeError, match="已发 0") as exc:
        run_branch(transport, "runninghub", images=three_references(), image_count=[3])
    assert attempts == [True] and transport.sequence == {"upload": 3, "create": 0, "query": 0, "download": 0}
    assert all(s not in str(exc.value) + caplog.text for s in ("计费", SENSITIVE))


def test_cancel_while_serializing_blocks_late_submit(monkeypatch):
    class HostInterrupt(BaseException):
        pass

    original = api_protocols.build_generation_request
    gate = threading.Event()
    builders = []
    transport = RecordingTransport(("", gemini_ok()))
    interrupted = []

    def blocked(*args):
        builders.append(threading.current_thread())
        assert gate.wait(3)
        return original(*args)

    def stop():
        if builders and not interrupted:
            interrupted.append(True)
            raise HostInterrupt()

    transport.cancel_hooks.append(stop)
    monkeypatch.setattr(api_protocols, "build_generation_request", blocked)
    try:
        with pytest.raises(HostInterrupt):
            run_node(transport, images=three_references(), image_count=[3])
    finally:
        gate.set()
        for worker in builders:
            worker.join(timeout=3)
    assert len(builders) == 1 and not builders[0].is_alive() and not transport.calls


def test_payloads_never_cross_batches():
    transport = RecordingTransport(("", gemini_ok()))
    for label in ("first", "second", "first"):
        run_node(transport, base_url=[f"https://{label}.example"], model=[label], prompt=[label], image_count=[2])
    for index, label in enumerate(("first", "second", "first")):
        (url, body, _), (_, other, _) = transport.calls[2 * index:2 * index + 2]
        assert url == f"https://{label}.example/v1beta/models/{label}:generateContent"
        assert body is other and json.loads(body)["contents"][0]["parts"][0]["text"] == label
    assert transport.calls[0][1] is not transport.calls[4][1]
