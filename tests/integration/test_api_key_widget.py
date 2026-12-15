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
from mediatoolkit.core import api_credentials
from mediatoolkit.core.api_http import DEFAULT_BASE_URL, resolve_api_key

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
    token = result.stdout.strip()
    assert "test-secret" not in token
    assert resolve_api_key(token, "v1beta/models", DEFAULT_BASE_URL) == "test-secret"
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
