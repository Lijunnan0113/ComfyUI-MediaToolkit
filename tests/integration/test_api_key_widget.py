"""用浏览器 stub、宿主回调、固定 SDK 和模拟 HTTP 核对 IMG-06。"""

import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from comfy_api.internal import first_real_override
from mediatoolkit import extension
from mediatoolkit.core import api_credentials as credentials
from mediatoolkit.core.api_http import DEFAULT_BASE_URL as BASE
from mediatoolkit.core.api_http import resolve_api_key
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI
from PIL import Image, PngImagePlugin

from .api_pipeline_support import RecordingTransport
from .test_api_pipeline_a import gemini_ok, run_branch, run_node, three_references

ROOT = Path(__file__).resolve().parents[2]
NODE = "MediaToolkit_GenerateImageByAPI"
KEY = "dummy-widget-secret"
REFILL = "⟦请重新填写 API Key⟧"


@pytest.fixture
def browser():
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node.js 验证前端控件")
    result = subprocess.run(
        [node, "tests/verify_api_key_js.js"], cwd=ROOT, check=True, capture_output=True, text=True
    )
    return json.loads(result.stdout)


def save(key=KEY, base=BASE, node="180", workflow="workflow", previous=""):
    return credentials.store_key(dict(workflow_id=workflow, node_id=node, base_url=base,
                                      api_key=key, previous=previous))


def queued(value, url=BASE, node="180", workflow="workflow"):
    payload = {
        "extra_data": {"extra_pnginfo": {"workflow": {"id": workflow}}},
        "prompt": {node: {"class_type": NODE, "inputs": {"api_key": value, "base_url": url}}},
    }
    assert credentials.protect_prompt_keys(payload) is payload
    return payload["prompt"][node]["inputs"]["api_key"]


def resolve(value, url=BASE, node="180"):
    return resolve_api_key(value, "v1beta/models", url, node)


def test_export_and_reuse_after_refresh(browser):
    assert browser["export"]["180"]["inputs"] == {"api_key": "", "base_url": BASE + "/"}
    assert browser["mask"] == "•" * 8
    assert browser["secret"] not in json.dumps(browser["export"])
    assert browser["secret"] not in json.dumps(browser["sent"])
    assert browser["secret"] not in json.dumps(browser["storage"])
    before = os.environ.get("APIYI_API_KEY")
    stored = credentials.store_key(browser["post"])
    assert resolve(queued(stored)) == browser["secret"]
    assert os.environ.get("APIYI_API_KEY") == before


@pytest.mark.parametrize("existing", [False, True])
def test_legacy_store_never_opened_or_replaced(tmp_path, monkeypatch, existing):
    # 旧实现从模块路径定位节点根目录。用独立副本覆盖导入、保存、入队和清空。
    root = tmp_path / "MediaToolkit"
    module = root / "core" / "api_credentials.py"
    module.parent.mkdir(parents=True)
    shutil.copyfile(credentials.__file__, module)
    old = root / "api_key_store.json"
    content = b'{"nodes":{"180":{"api_key":"old-key","base_url":"https://api.apiyi.com"}}}'
    if existing:
        old.write_bytes(content)
    monkeypatch.chdir(tmp_path)
    original_open = open

    def check_open(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)):
            assert Path(file).name != old.name, "凭据模块访问了旧文件"
        return original_open(file, *args, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr("builtins.open", check_open)
        guard.setattr("io.open", check_open)
        spec = importlib.util.spec_from_file_location("isolated_credentials", module)
        local = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(local)
        data = dict(workflow_id="wf", node_id="180", base_url=BASE, api_key=KEY)
        ref = local.store_key(data)
        inputs = dict(base_url=BASE, api_key=ref)
        local.protect_prompt_keys({
            "prompt": {"180": {"class_type": NODE, "inputs": inputs}},
            "extra_data": {"extra_pnginfo": {"workflow": {"id": "wf"}}},
        })
        assert local.resolve_submitted_key(inputs["api_key"], BASE, "180") == KEY
        local.store_key(dict(data, previous=ref, api_key=""))
    assert (old.read_bytes() if old.exists() else None) == (content if existing else None)
    assert not (tmp_path / old.name).exists()


def test_real_extension_registration_and_local_queue(browser, monkeypatch, caplog):
    from aiohttp import web

    handlers = []
    server = SimpleNamespace(routes=web.RouteTableDef(), app=web.Application(),
                             add_on_prompt_handler=handlers.append)
    monkeypatch.setitem(sys.modules, "server", SimpleNamespace(PromptServer=SimpleNamespace(instance=server)))
    asyncio.run(extension.MediaToolkitExtension().on_load())
    assert handlers == [credentials.protect_prompt_keys]
    route, = server.routes
    assert (route.method, route.path) == ("POST", "/mediatoolkit/api-key")

    async def post(data):
        async def body():
            return data

        return await route.handler(SimpleNamespace(json=body, content_type="application/json"))

    assert asyncio.run(post({})).status == 400
    response = asyncio.run(post(browser["post"]))
    assert response.status == 200 and browser["secret"] not in response.text
    sent = browser["sent"]
    fields = sent["output"]["180"]["inputs"]
    fields["api_key"] = json.loads(response.text)["reference"]
    payload = {"prompt": sent["output"], "extra_data": {"extra_pnginfo": {"workflow": sent["workflow"]}}}
    handlers[0](payload)
    assert browser["secret"] not in json.dumps(payload)
    assert resolve(fields["api_key"]) == browser["secret"]
    assert browser["secret"] not in caplog.text


@pytest.mark.parametrize("source", ["canvas", "external"])
def test_queued_prompt_and_workflow_in_png(browser, tmp_path, source):
    sent = browser["sent"]
    secret = browser["secret"]
    value = credentials.store_key(browser["post"]) if source == "canvas" else secret
    sent["output"]["180"]["inputs"]["api_key"] = value
    payload = {"prompt": sent["output"], "extra_data": {"extra_pnginfo": {"workflow": sent["workflow"]}}}
    credentials.protect_prompt_keys(payload)
    info = PngImagePlugin.PngInfo()
    info.add_text("prompt", json.dumps(payload["prompt"]))
    info.add_text("workflow", json.dumps(payload["extra_data"]["extra_pnginfo"]["workflow"]))
    path = tmp_path / "generated.png"
    Image.new("RGB", (1, 1)).save(path, pnginfo=info)
    with Image.open(path) as image:
        assert secret not in json.dumps(image.text)
        assert json.loads(image.text["workflow"]) == sent["workflow"]
        token = json.loads(image.text["prompt"])["180"]["inputs"]["api_key"]
        assert token != value and resolve(token) == secret
        assert queued(token) == REFILL


def test_external_only_replaces_api_key_without_touching_canvas(browser, monkeypatch, caplog):
    monkeypatch.setenv("APIYI_API_KEY", "fallback")
    reference = save()
    fields = browser["export"]["180"]["inputs"]
    fields["api_key"] = "only-external-key"
    payload = credentials.protect_prompt_keys({"prompt": browser["export"]})
    assert "only-external-key" not in json.dumps(payload)
    assert fields["api_key"] == queued("only-external-key")
    assert fields["api_key"] != queued("different-key")
    transport = RecordingTransport(("generateContent", gemini_ok()))
    original = transport.opener

    def capture(request, timeout=None):
        assert request.get_header("Authorization") == "Bearer only-external-key"
        return original(request, timeout)

    transport.opener = capture
    run_node(transport, hidden_node_id="180", **{k: [v] for k, v in fields.items()})
    assert transport.count(BASE) == 1
    assert "only-external-key" not in caplog.text
    assert resolve("raw-key") == "raw-key"
    assert resolve(queued("")) == "fallback"
    assert resolve(queued(reference)) == KEY


def test_queue_snapshot_stable_during_replacement_and_clear():
    first = save()
    original = queued(first)
    assert original == queued(first, f" {BASE}/// ")
    assert original != first and KEY not in original
    second = save("dummy-another-secret", previous=first)
    changed = queued(second)
    assert original != changed
    assert resolve(original) == KEY
    assert resolve(changed) == "dummy-another-secret"
    assert queued(first) == REFILL
    assert save("", previous=second) == ""
    assert queued(second) == REFILL
    assert resolve(changed) == "dummy-another-secret"


def test_multiple_workflows_and_subgraphs():
    refs = [save(), save("other", workflow="other"), save("nested", node="23")]
    assert resolve(queued(refs[0])) == KEY
    assert resolve(queued(refs[1], workflow="other")) == "other"
    assert resolve(queued(refs[2], node="7:23"), node="7:23") == "nested"
    assert queued(refs[0], workflow="other") == REFILL
    assert queued(refs[0], workflow=[]) == REFILL
    assert queued(refs[0], node="181") == REFILL


def test_refill_from_new_tab_supersedes_only_same_scope():
    first = save()
    snapshot = queued(first)
    other = save("other", base=BASE + "/other")
    second = save("replacement")
    assert queued(first) == REFILL
    assert save("", previous=first) == ""
    assert save("replacement", previous=second) == second
    assert resolve(queued(second)) == "replacement"
    assert resolve(queued(other, BASE + "/other"), BASE + "/other") == "other"
    assert resolve(snapshot) == KEY
    assert len(credentials._sessions) == 2


def test_canvas_eviction_keeps_recent_bindings_and_queued_tasks(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-fallback")
    recent = save(node="1")
    oldest = save(node="2")
    snapshot = queued(oldest, node="2")
    for index in range(3, 1025):
        save(node=str(index))
    queued(recent, node="1")
    newest = save(node="1025")
    assert len(credentials._sessions) == 1024
    assert queued(oldest, node="2") == REFILL
    assert resolve(snapshot, node="2") == KEY
    for ref, node in [(recent, "1"), (newest, "1025")]:
        assert resolve(queued(ref, node=node), node=node) == KEY


def test_restarted_host_requires_refill(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-fallback")
    ref = save()
    token = queued(ref)
    credentials._sessions.clear()
    credentials._queued.clear()
    for value in [queued(ref), token, "••••••••", "prefix••••suffix", "mtk-rsa1:bad"]:
        with pytest.raises(ValueError, match="重新填写"):
            resolve(value)


def test_expired_input_or_changed_address_prevents_upload_and_env(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-fallback")
    ref = save()
    bound = queued(ref)
    dest = BASE + ":444"
    transport = RecordingTransport()
    for token, url in [(queued(ref, dest), dest), (bound, dest), (bound, BASE + "/prefix"),
                       (queued(ref, ["77", 0]), BASE), (queued(ref, workflow="other"), BASE),
                       (queued(bound), BASE), (REFILL, BASE), ("⟦mtk:1⟧bad", BASE)]:
        for branch in ("runninghub", "gemini"):
            with pytest.raises(ValueError, match="重新填写"):
                run_branch(transport, branch, hidden_node_id="180", base_url=[url],
                           api_key=[token], images=three_references())
    assert not transport.calls and resolve(queued(ref)) == KEY
    with pytest.raises(ValueError, match="重新填写"):
        resolve(bound, node="181")
    with pytest.raises(ValueError, match="无效字符"):
        resolve("bad\nkey")


def test_other_nodes_links_and_external_linked_endpoint():
    other = {"class_type": "Other", "inputs": {"api_key": "other"}}
    linked = {"class_type": NODE, "inputs": {"api_key": ["21", 0]}}
    payload = {"prompt": {"4": other, "5": linked}}
    before = json.dumps(payload)
    credentials.protect_prompt_keys(payload)
    assert json.dumps(payload) == before
    assert resolve(queued("external", ["12", 0])) == "external"
    assert first_real_override(GenerateImageByAPI, "validate_inputs") is None


def test_credential_cache_hits_failures_and_requeue():
    from tests.unit.test_video_ancestor_cache import Fingerprints, Graph, official_cache_types

    from .api_pipeline_support import FakeResponse

    key_type, cache_type = official_cache_types(extra_nodes={NODE: GenerateImageByAPI})
    cache = cache_type(key_type)
    transport = RecordingTransport(("generateContent", [FakeResponse(401, {}), gemini_ok(), gemini_ok()]))

    def enqueue(ref):
        token = queued(ref)
        graph = Graph({"180": {"class_type": NODE, "inputs": {"api_key": token, "base_url": BASE}}})
        asyncio.run(cache.set_prompt(graph, ["180"], Fingerprints(1)))
        cache.clean_unused()
        if cache.get_local("180") is None:
            result = run_node(transport, hidden_node_id="180", api_key=[token])
            cache.set_local("180", result)

    def cancel():
        raise InterruptedError()

    first = save()
    transport.cancel_hooks.append(cancel)
    with pytest.raises(InterruptedError):
        enqueue(first)
    assert not transport.calls
    transport.cancel_hooks.clear()
    with pytest.raises(RuntimeError, match="401"):
        enqueue(first)
    assert len(transport.calls) == 1
    enqueue(first)
    assert len(transport.calls) == 2
    enqueue(first)
    assert len(transport.calls) == 2
    enqueue(save("dummy-new-secret", previous=first))
    assert len(transport.calls) == 3
