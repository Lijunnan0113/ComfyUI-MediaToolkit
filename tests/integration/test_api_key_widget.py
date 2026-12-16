"""API Key 遮罩与本机记录：离线验证前端控件、宿主解析和节点执行。"""

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from comfy_api.internal import first_real_override
from mediatoolkit.core import api_credentials
from mediatoolkit.core import api_protocols as protocols
from mediatoolkit.core.api_http import DEFAULT_BASE_URL, resolve_api_key
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI

from .api_pipeline_support import RecordingTransport
from .test_api_pipeline_a import run_node, tensor_from_color

ROOT = Path(__file__).resolve().parents[2]
BASE = DEFAULT_BASE_URL


def _frontend_payload():
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node.js 验证前端控件")
    result = subprocess.run(
        [node, "tests/verify_api_key_js.js"], cwd=ROOT, check=True, capture_output=True, text=True
    )
    return json.loads(result.stdout)


def test_browser_widget_masks_without_webcrypto():
    payload = _frontend_payload()
    assert payload["mask"] == "•" * len("test-secret")
    assert "•" in payload["maskedWorkflow"] and payload["secret"] not in payload["maskedWorkflow"]
    assert payload["widgetValueStaysMasked"] is True
    assert payload["pastedCount"] == 4 and len(payload["pastedMasks"]) == 4
    assert all("•" in value for value in payload["pastedMasks"])


def test_frontend_mask_resolves_after_plain_key_saved():
    payload = _frontend_payload()
    assert resolve_api_key(payload["secret"], "v1beta/models", BASE, node_id="139") == payload["secret"]
    assert resolve_api_key(payload["maskedWorkflow"], "v1beta/models", BASE, node_id="139") == payload["secret"]
    assert api_credentials.lookup_saved_key("139", BASE) == payload["secret"]


def test_masked_submission_restores_saved_key_by_node_and_base(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-secret")
    secret = "test-secret-key-1234567890"
    mask = "••••••••••••••••••"
    assert resolve_api_key(secret, "v1beta/models", BASE, node_id="139") == secret
    assert resolve_api_key(mask, "v1beta/models", BASE, node_id="139") == secret
    # 服务地址与记录不符时不恢复旧密钥，避免把已存密钥发送到新地址。
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", "https://relay.example", node_id="139")
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", BASE, node_id="140")
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", BASE)
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key("mtk-rsa1:bad", "v1beta/models", BASE, node_id="139")
    with pytest.raises(ValueError, match="无效字符"):
        resolve_api_key("bad\nkey", "v1beta/models", BASE, node_id="141")
    assert api_credentials.lookup_saved_key("141") is None
    # 长度与可见字符都须与记录一致：长度不符或可见字符错位的遮罩拒绝。
    short_secret = "short-key-12345"
    assert resolve_api_key(short_secret, "v1beta/models", BASE, node_id="142") == short_secret
    assert resolve_api_key(short_secret[:4] + "•" * (len(short_secret) - 4), "v1beta/models", BASE, node_id="142") == short_secret
    # 可见字符与记录不符的遮罩拒绝；全圆点遮罩不泄露长度，按兼容规则放行。
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(short_secret[:3] + "x•" + short_secret[5:], "v1beta/models", BASE, node_id="142")
    assert resolve_api_key("•••", "v1beta/models", BASE, node_id="142") == short_secret
    # 清空删除该节点记录，随后恢复环境变量回退规则。
    assert resolve_api_key("", "v1beta/models", BASE, node_id="139") == "env-secret"
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", BASE, node_id="139")
    # 新直填值替换旧记录。
    replacement = "another-key-0987654321"
    assert resolve_api_key(replacement, "v1beta/models", BASE, node_id="139") == replacement
    assert resolve_api_key(mask, "v1beta/models", BASE, node_id="139") == replacement


def test_local_store_survives_host_restart(monkeypatch):
    monkeypatch.delenv("APIYI_API_KEY", raising=False)
    secret = "before-restart-123456"
    resolve_api_key(secret, "v1beta/models", BASE, node_id="139")
    stored = json.loads(api_credentials.STORE_FILE.read_text(encoding="utf-8"))
    assert stored == {"nodes": {"139": {"api_key": secret, "base_url": BASE}}}
    if os.name == "posix":
        assert api_credentials.STORE_FILE.stat().st_mode & 0o777 == 0o600
    # 与 relayapi 的 relay_config.json 一致：记录落盘，重启宿主后仅剩遮罩仍可恢复。
    assert api_credentials.lookup_saved_key("139", BASE) == secret
    assert resolve_api_key("••••••••", "v1beta/models", BASE, node_id="139") == secret
    assert resolve_api_key("fresh-key-123456", "v1beta/models", BASE, node_id="139") == "fresh-key-123456"


def test_corrupt_store_is_not_overwritten_by_save(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("APIYI_API_KEY", raising=False)
    good = tmp_path / "api_key_store.json"
    good.write_text(json.dumps({"nodes": {"100": {"api_key": "saved-other-key", "base_url": BASE}}}), encoding="utf-8")
    monkeypatch.setattr(api_credentials, "STORE_FILE", good)
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(api_credentials, "STORE_FILE", corrupt)
    with caplog.at_level(logging.WARNING):
        assert api_credentials.save_key("101", "new-key-1234567890", BASE) is False
    assert "无法读取" in caplog.text and "写入" not in caplog.text.split("无法读取")[1][:40]
    assert corrupt.read_text(encoding="utf-8") == "{not json"
    monkeypatch.setattr(api_credentials, "STORE_FILE", good)
    assert api_credentials.lookup_saved_key("100", BASE) == "saved-other-key"


def test_queue_validation_does_not_reject_masked_literal():
    assert first_real_override(GenerateImageByAPI, "validate_inputs") is None
    assert not hasattr(api_credentials, "masked_key_error")
    assert not hasattr(api_credentials, "has_saved_key")


def test_execute_saves_plain_key_and_reload_mask_reuses_it(monkeypatch):
    monkeypatch.delenv("APIYI_API_KEY", raising=False)
    seen = []

    def generate(transport, config, prepared):
        seen.append(config["api_key"])
        return tensor_from_color((255, 0, 0)), ""

    monkeypatch.setattr(protocols, "execute_generation", generate)
    secret = "test-reload-key-1234567890"
    run_node(RecordingTransport(), hidden_node_id="139", api_key=[secret])
    assert seen[-1] == secret
    assert api_credentials.lookup_saved_key("139", BASE) == secret
    # 重载工作流只提交遮罩，执行前从本机记录恢复同一密钥。
    run_node(RecordingTransport(), hidden_node_id="139", api_key=["••••••••"])
    assert seen[-1] == secret
    # 服务地址与记录不符时不恢复，避免把旧密钥发送到新地址。
    with pytest.raises(ValueError, match="重新填写"):
        run_node(
            RecordingTransport(), hidden_node_id="139", api_key=["••••••••"],
            base_url=["https://relay.example"],
        )
    with pytest.raises(ValueError, match="API Key 未提供"):
        run_node(RecordingTransport(), hidden_node_id="139", api_key=[""])
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key("••••••••", "v1beta/models", BASE, node_id="139")


def test_browser_binding_checked_before_persistence_upload_or_env(monkeypatch):
    from .test_api_pipeline_a import gemini_ok, run_branch, three_references

    data = _frontend_payload()
    monkeypatch.setenv("APIYI_API_KEY", "env-fallback")
    dest = BASE + ":444"
    assert resolve_api_key(data["bound"], "v1beta/models", f"  {BASE}/// ", "139") == data["secret"]
    transport = RecordingTransport(("generateContent", gemini_ok()))
    for token, url in [(data["bound"], dest), (data["bound"], BASE + "/prefix"),
                       (data["invalid"], BASE), (data["paired"], BASE), ("⟦mtk:1⟧bad", BASE)]:
        for branch in ("runninghub", "gemini"):
            with pytest.raises(ValueError, match="重新填写"):
                run_branch(transport, branch, hidden_node_id="139", base_url=[url],
                           api_key=[token], images=three_references())
        assert not transport.calls and api_credentials.lookup_saved_key("139", BASE) == data["secret"]
    run_node(transport, hidden_node_id="139", api_key=[data["paired"]], base_url=[dest])
    assert transport.count(dest) == 1 and api_credentials.lookup_saved_key("139", dest) == data["newKey"]
    assert resolve_api_key("direct-key", "v1beta/models", BASE, "140") == "direct-key"


@pytest.mark.parametrize("event", [
    "dialog", "afterUndo", "afterChange", "edit", "reloaded", "cancelled", "configured", "oldReader", "configDuringEdit",
])
def test_stale_or_pending_browser_input_cannot_send_or_change_store(monkeypatch, event):
    from .test_api_pipeline_a import gemini_ok, run_branch, three_references

    data = _frontend_payload()
    token = data["transitions"]["tokens"][event]
    origin = "https://vendor-a.example"
    assert api_credentials.save_key("139", data["secret"], origin)
    before = api_credentials.STORE_FILE.read_bytes()
    monkeypatch.setenv("APIYI_API_KEY", "test-env-key")
    transport = RecordingTransport(("", gemini_ok()))
    for branch in ("gemini", "runninghub"):
        with pytest.raises(ValueError, match="重新填写"):
            run_branch(transport, branch, hidden_node_id="139", api_key=[token], images=three_references())
    assert not transport.calls and api_credentials.STORE_FILE.read_bytes() == before
    assert data["secret"] not in token and data["newKey"] not in token
    saved = data["transitions"]["saved"]
    assert saved and "•" not in saved and data["secret"] not in saved


def test_fresh_edits_survive_old_callbacks_and_explicit_clear_still_works(monkeypatch):
    data = _frontend_payload()
    tokens = data["transitions"]["tokens"]
    for name in ("newValue", "afterConfigure"):
        assert resolve_api_key(tokens[name], "v1beta/models", BASE, "139") == data["newKey"]
    monkeypatch.setenv("APIYI_API_KEY", "test-env-key")
    assert resolve_api_key(tokens["cleared"], "v1beta/models", BASE, "139") == "test-env-key"
    assert api_credentials.lookup_saved_key("139") is None
