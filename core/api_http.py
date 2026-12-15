"""API 图像生成的传输接缝与连接校验（MediaToolkit 独立实现）。

协议逻辑复用自相邻仓库 ComfyUI-relayapi@aa5173f（MIT License,
Copyright (c) 2026 ComfyUI-RelayAPI），按 add-api-image-generation
设计 §2.5/§3 改写：不导入相邻仓库、不依赖其配置节点，
传输层（POST/下载/时钟/取消）作为接缝注入以便离线模拟。
"""

import ipaddress
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .api_credentials import decode_api_key

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.apiyi.com"
DEFAULT_MODEL = "gemini-nano-banana-2.1"
ENV_API_KEY = "APIYI_API_KEY"
# Gemini 首版本地预算（设计 §3.2，不宣称为接口硬限制）。
GEMINI_SINGLE_IMAGE_MAX_BYTES = 1_572_864  # 1.5 MB
GEMINI_REQUEST_MAX_BYTES = 6_291_456  # 6 MB
GEMINI_COMPRESS_LONG_EDGE = 2048
# 远程成图下载的本地预算（设计 §3.1 实现边界）。
DOWNLOAD_MAX_BYTES = 64 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class Transport:
    """传输接缝：生产默认走 urllib；测试注入模拟 opener/时钟/取消信号。"""

    opener: Callable  # (urllib.request.Request, timeout=...) -> 响应（.status/.read()/.headers）
    clock: Callable[[], float]
    sleeper: Callable[[float], None]
    cancel_check: Callable[[], None]


def _host_cancel_check():
    from comfy.model_management import throw_exception_if_processing_interrupted

    throw_exception_if_processing_interrupted()


def default_transport() -> Transport:
    return Transport(
        opener=build_opener().open,
        clock=time.monotonic,
        sleeper=time.sleep,
        cancel_check=_host_cancel_check,
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """IMG-06：不跟随 API 重定向，避免向新地址发送 Bearer。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, f"服务器返回重定向 {code}，节点不跟随重定向；请直接填写最终服务地址。", headers, fp
        )


def build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect())


def _reject(reason: str):
    raise ValueError(reason)


def validate_base_url(base_url, protocol):
    """校验服务根地址（设计 §2.1）：仅 HTTPS，拒绝用户名/密码/查询串/片段/完整请求地址。

    Gemini 另接受以 /v1beta 结尾的地址；返回去掉尾斜杠的规范根地址。
    """
    if not isinstance(base_url, str):
        _reject("Base URL 必须是文本")
    raw = base_url.strip()
    if not raw:
        _reject("Base URL 不能为空，请填写服务根地址")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme != "https":
        _reject("Base URL 必须使用 HTTPS；请填写 https:// 开头的服务根地址")
    if not parsed.hostname:
        _reject("Base URL 缺少主机名")
    if parsed.username or parsed.password:
        _reject("Base URL 不允许携带用户名或密码")
    if parsed.query or parsed.fragment:
        _reject("Base URL 不允许携带查询串或片段；请填写服务根地址而非完整请求地址")
    path = parsed.path.rstrip("/")
    full_endpoint_markers = (
        "/v1beta/models/",
        "/v1/images/generations",
        "/v1/images/edits",
        "/v1/chat/completions",
        "/openapi/",
    )
    if protocol == "v1beta/models" and path.endswith("/v1beta"):
        path = path[: -len("/v1beta")]
    if any(marker in path for marker in full_endpoint_markers):
        _reject("Base URL 应为服务根地址，不要填写完整请求地址")
    host = parsed.hostname
    _check_public_host(host, "Base URL")
    return f"https://{parsed.netloc}{path}"


def validate_model_id(model):
    """校验模型名（设计 §2.1）：非空、去首尾空白、拒绝 URL/查询参数/路径分隔符。"""
    if not isinstance(model, str):
        _reject("模型名必须是文本")
    value = model.strip()
    if not value:
        _reject("模型名不能为空，请填写服务商模型 ID")
    if "://" in value or value.startswith("//"):
        _reject("模型名不允许是完整 URL，请仅填写模型 ID")
    if "?" in value or "&" in value or "=" in value:
        _reject("模型名不允许包含查询参数")
    if "/" in value or "\\" in value or ".." in value:
        _reject("模型名不允许包含路径分隔符或目录跳转")
    return value


def validate_download_url(url):
    """校验远程成图地址（设计 §3.1）：仅可验证的公开 HTTPS 图片地址，拒绝内网与凭据。"""
    if not isinstance(url, str):
        _reject("结果图地址必须是文本")
    raw = url.strip()
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme != "https":
        _reject("结果图地址必须为 HTTPS")
    if parsed.username or parsed.password:
        _reject("结果图地址不允许携带凭据")
    if not parsed.hostname:
        _reject("结果图地址缺少主机名")
    _check_public_host(parsed.hostname, "结果图")
    return raw


def _check_public_host(host, label):
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
            _reject(f"{label}地址不允许指向本机或本地域")
        return
    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    ):
        _reject(f"{label}地址不允许指向内网或本机")


def resolve_api_key(api_key, protocol, base_url):
    """IMG-06：直填优先；仅 Gemini 协议 + 精确默认地址 + 空 Key 时回退 APIYI_API_KEY。"""
    filled = api_key.strip() if isinstance(api_key, str) else ""
    if filled:
        key = decode_api_key(filled, base_url.strip().rstrip("/"))
    elif protocol == "v1beta/models" and validate_base_url(base_url, protocol) == DEFAULT_BASE_URL:
        key = os.environ.get(ENV_API_KEY, "").strip()
        if not key:
            _reject(f"API Key 未提供：请直填 API Key，或设置环境变量 {ENV_API_KEY}（仅默认 API易地址可用）")
    else:
        _reject("API Key 未提供：请直填 API Key（自定义服务地址不继承环境密钥）")
    if not key or not key.isascii() or not key.isprintable():
        _reject("API Key 含无效字符，请重新填写")
    return key


def _multipart_body(fields, files):
    boundary = "MediaToolkitApiImageBoundary"
    lines = []
    for name, value in fields:
        lines.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    for field_name, filename, data, mime in files:
        header = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n"
        ).encode()
        lines.append(header + data + b"\r\n")
    lines.append(f"--{boundary}--\r\n".encode())
    return b"".join(lines), f"multipart/form-data; boundary={boundary}"


def _post(transport, request, timeout):
    transport.cancel_check()
    try:
        with transport.opener(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        if 400 <= error.code < 600:
            # 保留状态码供协议分支转译；不回显服务端正文（脱敏边界）。
            return error.code, b""
        raise


def post_json(transport, url, api_key, payload, timeout):
    """带 Bearer 的 JSON POST；重定向按 HTTPError 上抛（不向新地址发送密钥）。"""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    return _post(transport, request, timeout)


def post_multipart(transport, url, api_key, fields, files, timeout):
    body, content_type = _multipart_body(fields, files)
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": content_type},
    )
    return _post(transport, request, timeout)


def download_image_bytes(transport, url, timeout=DOWNLOAD_TIMEOUT_SECONDS):
    """隔离下载（IMG-06）：不发送 API 鉴权头、不跟随重定向、限制响应体大小。"""
    safe_url = validate_download_url(url)
    request = urllib.request.Request(safe_url, method="GET")
    transport.cancel_check()
    try:
        with transport.opener(request, timeout=timeout) as response:
            status = response.status
            content_type = response.headers.get("Content-Type", "")
            data = response.read(DOWNLOAD_MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"下载成图失败（HTTP {error.code}）；请稍后重试或核对服务商结果链接。") from error
    if status != 200:
        raise RuntimeError(f"下载成图失败（HTTP {status}）；请稍后重试或核对服务商结果链接。")
    if len(data) > DOWNLOAD_MAX_BYTES:
        raise RuntimeError("下载成图超过本地大小上限，已放弃；请降低分辨率后重试。")
    if data[:6] not in (b"\x89PNG\r\n", b"GIF89a", b"GIF87a") and not (
        data[:2] == b"\xff\xd8" or data[:4] == b"RIFF" or data[:2] == b"BM"
    ):
        raise RuntimeError("下载内容不是可识别的图片格式；已放弃（不回显内容）。")
    logger.info("成图下载完成：%s 字节（Content-Type=%s）。", len(data), content_type.split(";")[0])
    return data
