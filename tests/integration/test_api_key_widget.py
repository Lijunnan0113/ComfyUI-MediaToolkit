"""真实 Web Crypto 与 Python 密钥往返，离线模拟 ComfyUI 前端和宿主路由。"""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from comfy_api.internal import make_locked_method_func
from mediatoolkit.core import api_credentials
from mediatoolkit.core.api_http import DEFAULT_BASE_URL, resolve_api_key
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI

ROOT = Path(__file__).resolve().parents[2]


def test_browser_key_round_trip(monkeypatch):
    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node.js 验证 Web Crypto")
    from mediatoolkit.extension import MediaToolkitExtension

    routes = web.RouteTableDef()
    server = SimpleNamespace(app=web.Application(), routes=routes)
    monkeypatch.setitem(sys.modules, "server", SimpleNamespace(PromptServer=SimpleNamespace(instance=server)))
    asyncio.run(MediaToolkitExtension().on_load())
    (route,) = routes
    assert route.method == "GET"

    async def get_keys():
        return await asyncio.gather(route.handler(None), route.handler(None))

    first, response = asyncio.run(get_keys())
    assert first.text == response.text
    assert response.headers["Cache-Control"] == "no-store"
    result = subprocess.run(
        [node, "tests/verify_api_key_js.js"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        input=json.dumps({"path": route.path, "publicKey": response.text}),
    )
    assert "test-secret" not in result.stdout
    payload = json.loads(result.stdout)
    token = payload["token"]
    assert [resolve_api_key(value, "v1beta/models", DEFAULT_BASE_URL) for value in payload["pasted"]] == [
        "test-canvas-restored", "test-canvas-replacement", "test-vue-restored", "test-vue-replacement",
    ]
    assert resolve_api_key(token, "v1beta/models", DEFAULT_BASE_URL) == "test-secret"
    assert resolve_api_key(payload["rebound"], "v1beta/models", "https://relay.example") == "test-secret"
    monkeypatch.setenv("APIYI_API_KEY", "do-not-fallback")
    for value, endpoint in [
        (token, "https://relay.example"),
        (token[:-6], DEFAULT_BASE_URL),
        ("••••••••", DEFAULT_BASE_URL),
    ]:
        with pytest.raises(ValueError, match="重新填写"):
            resolve_api_key(value, "v1beta/models", endpoint)
    monkeypatch.setattr(api_credentials, "_private_key", None)
    with pytest.raises(ValueError, match="重新填写"):
        resolve_api_key(token, "v1beta/models", DEFAULT_BASE_URL)


def test_mask_fails_during_prompt_validation_before_upstream_execution(monkeypatch):
    monkeypatch.setenv("APIYI_API_KEY", "do-not-fallback")
    node = GenerateImageByAPI
    validate = make_locked_method_func(node, "validate_inputs", node.PREPARE_CLASS_CLONE({"hidden_inputs": {}}))
    for masked in ("••••••••", "test-secret••••", "••••test-secret"):
        error = validate(api_key=[masked])
        assert "重新填写" in error and "test-secret" not in error
    for valid in ([""], ["direct"], (None,)):  # 未求值的连线由宿主传 (None,)
        assert validate(api_key=valid) is True
