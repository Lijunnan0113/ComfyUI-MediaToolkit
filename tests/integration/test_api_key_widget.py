"""API Key 遮罩与进程内存记录：离线验证前端控件、宿主解析和节点执行。"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from comfy_api.internal import make_locked_method_func
from comfy_api.latest import io
from mediatoolkit.core import api_credentials
from mediatoolkit.core import api_protocols as protocols
from mediatoolkit.core.api_http import DEFAULT_BASE_URL, resolve_api_key
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI

from .api_pipeline_support import RecordingTransport
from .test_api_pipeline_a import run_node, tensor_from_color

ROOT = Path(__file__).resolve().parents[2]
BASE = DEFAULT_BASE_URL


def test_browser_widget_masks_without_webcrypto():
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node.js 验证前端控件")
    result = subprocess.run(
        [node, "tests/verify_api_key_js.js"], cwd=ROOT, check=True, capture_output=True, text=True
    )
    payload = json.loads(result.stdout)
    assert payload["mask"] == "•" * len("test-secret")
    assert "•" in payload["maskedWorkflow"] and payload["secret"] not in payload["maskedWorkflow"]
    assert payload["pastedCount"] == 4 and len(payload["pastedMasks"]) == 4
    assert all("•" in value for value in payload["pastedMasks"])


def test_frontend_mask_resolves_after_plain_key_saved():
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node.js 验证前端控件")
    result = subprocess.run(
        [node, "tests/verify_api_key_js.js"], cwd=ROOT, check=True, capture_output=True, text=True
    )
    payload = json.loads(result.stdout)
    assert resolve_api_key(payload["secret"], "v1beta/models", BASE, node_id="139") == payload["secret"]
    assert resolve_api_key(payload["maskedWorkflow"], "v1beta/models", BASE, node_id="139") == payload["secret"]


def test_masked_submission_restores_memory_key_by_node_and_base(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-secret")
    secret = "test-secret-key-1234567890"
    mask = "••••••••••••••••••"
    assert resolve_api_key(secret, "v1beta/models", BASE, node_id="139") == secret
    assert resolve_api_key(mask, "v1beta/models", BASE, node_id="139") == secret
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", BASE, node_id="140")
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", "https://relay.example", node_id="139")
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", BASE)
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key("mtk-rsa1:bad", "v1beta/models", BASE, node_id="139")
    with pytest.raises(ValueError, match="无效字符"):
        resolve_api_key("bad\nkey", "v1beta/models", BASE, node_id="141")
    assert api_credentials.lookup_saved_key("141") is None
    # 清空删除该节点记录，随后恢复环境变量回退规则。
    assert resolve_api_key("", "v1beta/models", BASE, node_id="139") == "env-secret"
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(mask, "v1beta/models", BASE, node_id="139")
    # 新直填值替换旧记录。
    replacement = "another-key-0987654321"
    assert resolve_api_key(replacement, "v1beta/models", BASE, node_id="139") == replacement
    assert resolve_api_key(mask, "v1beta/models", BASE, node_id="139") == replacement


def test_process_restart_clears_saved_key(monkeypatch):
    monkeypatch.delenv("APIYI_API_KEY", raising=False)
    resolve_api_key("before-restart-123456", "v1beta/models", BASE, node_id="139")
    assert api_credentials.lookup_saved_key("139", BASE) == "before-restart-123456"
    # 模拟宿主重启：进程内存清空，仅剩遮罩必须重填。
    api_credentials._saved_keys.clear()
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key("••••••••", "v1beta/models", BASE, node_id="139")
    assert resolve_api_key("fresh-key-123456", "v1beta/models", BASE, node_id="139") == "fresh-key-123456"


def test_prompt_validation_uses_saved_key_for_masked_literal(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "env-secret")
    node = GenerateImageByAPI
    validate = make_locked_method_func(
        node, "validate_inputs", node.PREPARE_CLASS_CLONE({"hidden_inputs": {io.Hidden.unique_id: "139"}})
    )
    for masked in ("••••••••", "test-secret••••", "••••test-secret"):
        error = validate(api_key=[masked])
        assert "重新填写" in error and "test-secret" not in error
    assert validate(api_key=[""]) is True
    assert validate(api_key=["direct-secret-value"]) is True
    assert validate(api_key=(None,)) is True
    resolve_api_key("saved-secret-value", "v1beta/models", BASE, node_id="139")
    assert validate(api_key=["••••••••"]) is True
    # 没有宿主上下文时不提前拒绝，交给执行阶段按同一规则校验。
    unknown = make_locked_method_func(
        node, "validate_inputs", node.PREPARE_CLASS_CLONE({"hidden_inputs": {}})
    )
    assert unknown(api_key=["••••••••"]) is True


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
    # 重载工作流只提交遮罩，执行前从进程内存记录恢复同一密钥。
    run_node(RecordingTransport(), hidden_node_id="139", api_key=["••••••••"])
    assert seen[-1] == secret
    with pytest.raises(ValueError, match="重新填写"):
        run_node(
            RecordingTransport(), hidden_node_id="139", api_key=["••••••••"],
            base_url=["https://relay.example"],
        )
    with pytest.raises(ValueError, match="API Key 未提供"):
        run_node(RecordingTransport(), hidden_node_id="139", api_key=[""])
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key("••••••••", "v1beta/models", BASE, node_id="139")
