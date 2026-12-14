"""E-09 PSD 分块上传路由的单元测试（mock aiohttp request/folder_paths，离线）。"""

import asyncio
import io
import sys
import types
from pathlib import Path

import pytest
from mediatoolkit.core import psd_upload
from mediatoolkit.core.psd_upload import (
    _UPLOAD_SESSIONS,
    SESSION_TTL_SECONDS,
    _prune_expired_sessions,
    _sanitize_psd_name,
    handle_psd_upload,
    reset_upload_sessions,
)


class FakeFolderPaths(types.ModuleType):
    def __init__(self, root: Path):
        super().__init__("folder_paths")
        self._root = root

    def get_input_directory(self):
        return str(self._root)


class FakeUpload:
    def __init__(self, filename: str, payload: bytes = b"data"):
        self.filename = filename
        self.file = io.BytesIO(payload)


class FakePost(dict):
    pass


class FakeRequest:
    def __init__(self, post: dict, method="POST"):
        self._post = FakePost(post)
        self.method = method

    async def post(self):
        return self._post


def _response_json(response):
    """解析 aiohttp web.Response 的 json_response 载荷（离线无事件循环）。"""
    import json

    payload = response.body
    if isinstance(payload, bytes):
        return json.loads(payload.decode("utf-8"))
    return payload


@pytest.fixture(autouse=True)
def clean_sessions(monkeypatch, tmp_path):
    reset_upload_sessions()
    # folder_paths 模块替换为临时根
    fake = FakeFolderPaths(tmp_path / "input")
    (tmp_path / "input").mkdir(parents=True, exist_ok=True)
    real = sys.modules.get("folder_paths")
    monkeypatch.setitem(sys.modules, "folder_paths", fake)
    yield
    reset_upload_sessions()
    if real is not None:
        sys.modules["folder_paths"] = real


def test_sanitize_psd_name_rejects_non_psd_and_traversal():
    assert _sanitize_psd_name("model.psd") == "model.psd"
    assert _sanitize_psd_name("Model.PSD") == "Model.PSD"
    assert _sanitize_psd_name("../evil.png") is None  # 后缀拒绝
    assert _sanitize_psd_name("archive.zip") is None
    assert _sanitize_psd_name("") is None
    assert _sanitize_psd_name(None) is None


def test_prune_expired_sessions_removes_stale(tmp_path):
    import time

    old_dir = tmp_path / "stale_session"
    old_dir.mkdir()
    _UPLOAD_SESSIONS["stale"] = {"dir": str(old_dir), "filename": "a.psd", "total": 1, "count": 0, "created": time.time() - SESSION_TTL_SECONDS - 10}
    _UPLOAD_SESSIONS["fresh"] = {"dir": str(tmp_path / "fresh"), "filename": "b.psd", "total": 1, "count": 0, "created": time.time()}
    _prune_expired_sessions()
    assert "stale" not in _UPLOAD_SESSIONS
    assert "fresh" in _UPLOAD_SESSIONS
    assert not old_dir.exists()  # 临时目录被清理


def test_init_rejects_non_psd_filename(tmp_path):
    request = FakeRequest({"action": "init", "filename": "evil.png", "total_chunks": "1"})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    assert response.status == 400


def test_full_chunked_upload_roundtrip(tmp_path, monkeypatch):
    # init
    request = FakeRequest({"action": "init", "filename": "设计.psd", "total_chunks": "2"})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    assert response.status == 200
    upload_id = _response_json(response)["upload_id"]
    assert upload_id in _UPLOAD_SESSIONS

    # chunk ×2（mock aiohttp multipart file 对象）
    import io as _io

    class ChunkFile:
        def __init__(self, data):
            self.file = _io.BytesIO(data)

    for index, payload in enumerate((b"AAA", b"BBB")):
        request = FakeRequest(
            {"action": "chunk", "upload_id": upload_id, "chunk_index": str(index), "file": ChunkFile(payload)}
        )
        response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
        assert response.status == 200

    # finish
    request = FakeRequest({"action": "finish", "upload_id": upload_id})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    assert response.status == 200
    assert _response_json(response)["filename"] == "设计.psd"
    target = Path(_response_json(response)["path"])
    assert target.read_bytes() == b"AAABBB"
    assert target.parent.name == "input_psd"
    assert upload_id not in _UPLOAD_SESSIONS  # 会话清理


def test_finish_with_missing_chunk_returns_400(tmp_path):
    request = FakeRequest({"action": "init", "filename": "ok.psd", "total_chunks": "3"})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    upload_id = _response_json(response)["upload_id"]
    request = FakeRequest({"action": "finish", "upload_id": upload_id})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    assert response.status == 400
    assert "分块" in response.text


def test_chunk_invalid_session_rejected():
    request = FakeRequest({"action": "chunk", "upload_id": "nope", "chunk_index": "0", "file": None})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    assert response.status == 400


def test_legacy_single_file_upload_rejects_non_psd(tmp_path):
    request = FakeRequest({"file": FakeUpload("photo.png")})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    assert response.status == 400


def test_error_response_stays_generic(monkeypatch, tmp_path):
    def explode(*args, **kwargs):
        raise RuntimeError("内部路径 /secret/server 与堆栈细节")

    monkeypatch.setattr(psd_upload, "_prune_expired_sessions", explode)
    request = FakeRequest({"action": "init", "filename": "ok.psd", "total_chunks": "1"})
    response = asyncio.run(handle_psd_upload(request, sys.modules["folder_paths"]))
    assert response.status == 500
    assert "secret" not in response.text  # E-09：不回显内部异常细节


def test_register_psd_upload_routes_registers_and_resizes(monkeypatch):
    registered_routes = []

    class FakeRouter:
        def add_route(self, method, path, handler):
            registered_routes.append((method, path))

    class FakeApp:
        router = FakeRouter()

    app = FakeApp()
    app._client_max_size = 1024
    paths = psd_upload.register_psd_upload_routes(app)
    assert paths == ["/mediatoolkit/psd/upload_psd"]
    assert registered_routes == [("*", "/mediatoolkit/psd/upload_psd")]
    assert app._client_max_size == psd_upload.DEFAULT_MAX_SIZE_BYTES


def test_get_node_list_has_58_nodes():
    import asyncio

    from mediatoolkit import comfy_entrypoint

    nodes = asyncio.run(comfy_entrypoint()).get_node_list()
    assert len(asyncio.run(nodes)) == 58
