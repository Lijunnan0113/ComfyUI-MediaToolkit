"""E-09：PSD 分块上传路由（旧 HAIGC __init__.py 上传协议的收窄迁移）。

相比旧实现收紧（E-09 例外，docs/重构方案.md）：
- 全路径强制 .psd 后缀与文件名净化（旧分块路径无后缀检查）；
- 上传会话 TTL 过期清理（旧无清理，泄漏临时目录）；
- 错误响应不回显内部异常细节（旧 500 回显 str(e)）；
- print 改 logger。
路由由 extension.register_psd_upload_routes 在宿主 on_load 时机调用；
PromptServer 缺失（离线测试）时安全跳过。
"""

import logging
import os
import shutil
import tempfile
import time
import uuid

logger = logging.getLogger(__name__)

UPLOAD_ROUTE_PATHS = ("/mediatoolkit/psd/upload_psd",)
SESSION_TTL_SECONDS = 3600
DEFAULT_MAX_SIZE_BYTES = 100 * 1024 * 1024 * 1024  # 100GB（E-09 批准的 body 上限调整）
_CHUNK_COUNT_LIMIT = 100000
_MAX_NAME_LEN = 255

_UPLOAD_SESSIONS: dict[str, dict] = {}
_UPLOAD_CACHE = _UPLOAD_SESSIONS  # 兼容别名


def _prune_expired_sessions(now: float | None = None) -> None:
    """清理过期上传会话（TTL 过期即删临时目录与缓存条目）。"""
    current = time.time() if now is None else now
    expired = [key for key, info in _UPLOAD_SESSIONS.items() if current - info.get("created", current) > SESSION_TTL_SECONDS]
    for key in expired:
        info = _UPLOAD_SESSIONS.pop(key)
        shutil.rmtree(info.get("dir"), ignore_errors=True)


def _sanitize_psd_name(filename) -> str | None:
    """文件名净化 + .psd 后缀强制；非法返回 None。"""
    if not isinstance(filename, str) or not filename:
        return None
    name = os.path.basename(filename.replace("\\", "/")).strip()
    if not name or len(name) > _MAX_NAME_LEN:
        return None
    name = name.replace("/", "_").replace("\\", "_").replace("\x00", "")
    if not name.lower().endswith(".psd"):
        return None
    return name


def _unique_output_path(target_dir: str, name: str) -> str:
    stem, ext = os.path.splitext(name)
    counter = 1
    out_path = os.path.join(target_dir, name)
    while os.path.exists(out_path):
        out_path = os.path.join(target_dir, f"{stem}_{counter}{ext}")
        counter += 1
    return out_path


def _next_available_target_dir(folder_paths):
    target_dir = os.path.join(folder_paths.get_input_directory(), "input_psd")
    os.makedirs(target_dir, exist_ok=True)
    return target_dir


async def handle_psd_upload(request, folder_paths):
    """分块/单文件上传处理（协议与旧一致：init/chunk/finish/legacy 单文件）。"""
    try:
        _prune_expired_sessions()
        if request.method == "OPTIONS":
            from aiohttp import web

            return web.Response(status=204)
        if request.method != "POST":
            from aiohttp import web

            return web.Response(status=405, text="Method Not Allowed")

        from aiohttp import web

        post = await request.post()
        action = post.get("action", None)

        if action == "init":
            name = _sanitize_psd_name(post.get("filename"))
            if name is None:
                return web.Response(status=400, text="仅支持 .psd 文件")
            try:
                total_chunks = int(post.get("total_chunks", 1))
            except (TypeError, ValueError):
                return web.Response(status=400, text="total_chunks 无效")
            if total_chunks < 1 or total_chunks > _CHUNK_COUNT_LIMIT:
                return web.Response(status=400, text="total_chunks 超出允许范围")
            upload_id = uuid.uuid4().hex
            temp_dir = tempfile.mkdtemp(prefix="mediatoolkit_psd_upload_")
            _UPLOAD_SESSIONS[upload_id] = {
                "dir": temp_dir,
                "filename": name,
                "total": total_chunks,
                "count": 0,
                "created": time.time(),
            }
            return web.json_response({"upload_id": upload_id})

        if action == "chunk":
            upload_id = post.get("upload_id")
            info = _UPLOAD_SESSIONS.get(upload_id) if isinstance(upload_id, str) else None
            if info is None:
                return web.Response(status=400, text="无效的上传会话")
            try:
                chunk_index = int(post.get("chunk_index"))
            except (TypeError, ValueError):
                return web.Response(status=400, text="chunk_index 无效")
            if chunk_index < 0 or chunk_index >= info["total"]:
                return web.Response(status=400, text="chunk_index 超出范围")
            chunk_file = post.get("file")
            if chunk_file is None or not hasattr(chunk_file, "file"):
                return web.Response(status=400, text="缺少分块数据")
            chunk_path = os.path.join(info["dir"], f"chunk_{chunk_index}")
            with open(chunk_path, "wb") as f:
                shutil.copyfileobj(chunk_file.file, f)
            info["count"] += 1
            return web.json_response({"status": "ok"})

        if action == "finish":
            upload_id = post.get("upload_id")
            info = _UPLOAD_SESSIONS.get(upload_id) if isinstance(upload_id, str) else None
            if info is None:
                return web.Response(status=400, text="无效的上传会话")
            target_dir = _next_available_target_dir(folder_paths)
            out_path = _unique_output_path(target_dir, info["filename"])
            try:
                with open(out_path, "wb") as outfile:
                    for i in range(info["total"]):
                        chunk_path = os.path.join(info["dir"], f"chunk_{i}")
                        if not os.path.exists(chunk_path):
                            raise ValueError(f"缺少分块 {i}")
                        with open(chunk_path, "rb") as infile:
                            shutil.copyfileobj(infile, outfile)
            except ValueError as error:
                logger.warning("PSD 分块重组失败：%s", error)
                return web.Response(status=400, text="分块不完整，请重新上传")
            shutil.rmtree(info["dir"], ignore_errors=True)
            del _UPLOAD_SESSIONS[upload_id]
            return web.json_response({"path": os.path.abspath(out_path), "filename": os.path.basename(out_path), "subfolder": "input_psd"})

        # Legacy 单文件路径
        upload = post.get("file", None)
        if upload is None or not getattr(upload, "filename", None):
            return web.Response(status=400, text="缺少文件")
        name = _sanitize_psd_name(upload.filename)
        if name is None:
            return web.Response(status=400, text="仅支持 .psd 文件")
        target_dir = _next_available_target_dir(folder_paths)
        out_path = _unique_output_path(target_dir, name)
        with open(out_path, "wb") as f:
            shutil.copyfileobj(upload.file, f)
        return web.json_response({"path": os.path.abspath(out_path), "filename": os.path.basename(out_path), "subfolder": "input_psd"})
    except Exception:
        logger.exception("PSD 上传处理失败")
        from aiohttp import web

        # E-09 收窄：不回显内部异常细节
        return web.Response(status=500, text="上传处理失败，请查看服务器日志")


def register_psd_upload_routes(server_app):
    """向 PromptServer 的 aiohttp app 注册路由并调整 body 上限（E-09）。

    server_app 为 PromptServer.instance.app；缺失属性时按能力降级，不抛异常阻断加载。
    返回实际注册的路由路径列表。
    """
    registered = []
    try:

        async def handler(request):
            import folder_paths

            return await handle_psd_upload(request, folder_paths)

        for path in UPLOAD_ROUTE_PATHS:
            server_app.router.add_route("*", path, handler)
            registered.append(path)

        if hasattr(server_app, "_client_max_size"):
            server_app._client_max_size = DEFAULT_MAX_SIZE_BYTES
            logger.info("PSD 上传 body 上限调整为 100GB")
    except Exception:
        logger.warning("PSD 上传路由注册失败（功能不可用，节点注册不受影响）", exc_info=True)
    return registered


def reset_upload_sessions() -> None:
    """测试辅助：清空会话缓存。"""
    for info in list(_UPLOAD_SESSIONS.values()):
        shutil.rmtree(info.get("dir"), ignore_errors=True)
    _UPLOAD_SESSIONS.clear()
