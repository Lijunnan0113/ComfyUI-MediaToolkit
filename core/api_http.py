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
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .api_credentials import forget_key, resolve_submitted_key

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


class _GuardedHTTPSHandler(urllib.request.HTTPSHandler):
    """连接前复核域名解析地址均为全局公网地址，防止解析到内网或回环。"""

    def https_open(self, req):
        _ensure_connection_destination(req.full_url)
        return super().https_open(req)


def build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect(), _GuardedHTTPSHandler())


def _reject(reason: str):
    raise ValueError(reason)


# 各协议允许出现在 Base URL 末尾的版本段；其他版本段视为错配（IMG-09）。
_VERSION_SEGMENTS = {
    "v1beta/models": ("/v1beta",),
    "v1/images": ("/v1",),
    "v1/chat/completions": ("/v1",),
    "runninghub-/openapi/v2": (),
}
_FULL_ENDPOINT_MARKERS = (
    "/v1beta/models/",
    "/v1/images/generations",
    "/v1/images/edits",
    "/v1/chat/completions",
    "/openapi/",
)


def _split_url(raw, label):
    try:
        parsed = urllib.parse.urlsplit(raw)
        # urlsplit 延迟到访问 port 时才验证端口。
        _ = parsed.port
        return parsed
    except ValueError:
        raise ValueError(f"{label}格式或端口无效") from None


def validate_base_url(base_url, protocol):
    """校验服务根地址（IMG-09）：仅 HTTPS，拒绝用户名/密码/查询串/片段/完整请求地址。

    按完整末尾路径段识别并去掉一次版本：Images/Chat 可带 /v1，Gemini 可带 /v1beta；
    保留 HTTPS、主机、端口与代理前缀（`/proxy/v1/` → `/proxy`）。路径中间的 v1 字样不是版本。
    末尾版本与协议错配、重复版本、完整请求端点在本地拒绝。返回不带尾斜杠的根地址。
    """
    if not isinstance(base_url, str):
        _reject("Base URL 必须是文本")
    raw = base_url.strip()
    if not raw:
        _reject("Base URL 不能为空，请填写服务根地址")
    parsed = _split_url(raw, "Base URL")
    if parsed.scheme != "https":
        _reject("Base URL 必须使用 HTTPS；请填写 https:// 开头的服务根地址")
    if not parsed.hostname:
        _reject("Base URL 缺少主机名")
    if parsed.username or parsed.password:
        _reject("Base URL 不允许携带用户名或密码")
    if parsed.query or parsed.fragment:
        _reject("Base URL 不允许携带查询串或片段；请填写服务根地址而非完整请求地址")
    segments = [segment for segment in parsed.path.split("/") if segment]
    if any(marker in parsed.path for marker in _FULL_ENDPOINT_MARKERS):
        _reject("Base URL 应为服务根地址，不要填写完整请求地址")
    allowed_versions = _VERSION_SEGMENTS.get(protocol, ())
    known_versions = {version for versions in _VERSION_SEGMENTS.values() for version in versions}
    popped = []
    while segments and "/" + segments[-1] in known_versions:
        popped.append("/" + segments.pop())
    if len(popped) > 1:
        _reject("Base URL 重复包含版本段；请只填写服务根地址或带一个版本的地址")
    if popped and popped[0] not in allowed_versions:
        _reject(f"Base URL 末尾版本与所选协议不匹配（该协议接受 {'、'.join(allowed_versions) or '仅根地址'}）")
    host = parsed.hostname
    _check_public_host(host, "Base URL")
    path = "/" + "/".join(segments) if segments else ""
    return f"https://{parsed.netloc}{path}"


_PATH_MODEL_PROTOCOLS = frozenset(("v1beta/models", "runninghub-/openapi/v2"))


def validate_model_id(model, protocol=None):
    """校验模型名（设计 §2.1）：URL 路径段协议拒绝分隔符，JSON 协议允许厂商前缀斜杠。"""
    if not isinstance(model, str):
        _reject("模型名必须是文本")
    value = model.strip()
    if not value:
        _reject("模型名不能为空，请填写服务商模型 ID")
    if "://" in value or value.startswith("//"):
        _reject("模型名不允许是完整 URL，请仅填写模型 ID")
    if "?" in value or "&" in value or "=" in value:
        _reject("模型名不允许包含查询参数")
    path_segment = protocol is None or protocol in _PATH_MODEL_PROTOCOLS
    if path_segment and ("/" in value or "\\" in value or ".." in value):
        _reject("模型名不允许包含路径分隔符或目录跳转")
    if "\\" in value or ".." in value:
        _reject("模型名不允许包含路径分隔符或目录跳转")
    if any(character.isspace() or not character.isprintable() for character in value):
        _reject("模型名不允许包含空白或控制字符")
    return value


def validate_download_url(url):
    """校验远程成图地址（设计 §3.1）：仅可验证的公开 HTTPS 图片地址，拒绝内网与凭据。"""
    if not isinstance(url, str):
        _reject("结果图地址必须是文本")
    raw = url.strip()
    parsed = _split_url(raw, "结果图地址")
    if parsed.scheme != "https":
        _reject("结果图地址必须为 HTTPS")
    if parsed.username or parsed.password:
        _reject("结果图地址不允许携带凭据")
    if not parsed.hostname:
        _reject("结果图地址缺少主机名")
    _check_public_host(parsed.hostname, "结果图")
    return raw


def _parse_ip_literal(host):
    """识别标准与历史简写 IPv4（127.1、十进制、十六进制、八进制）及 IPv6 字面量。"""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    parts = host.split(".")
    if not 1 <= len(parts) <= 4 or any(part == "" for part in parts):
        return None
    values = []
    for part in parts:
        try:
            if part.lower().startswith("0x"):
                values.append(int(part, 16))
            elif len(part) > 1 and part.startswith("0"):
                values.append(int(part, 8))
            else:
                values.append(int(part, 10))
        except ValueError:
            return None
    if any(value < 0 or value > 0xFFFFFFFF for value in values):
        return None
    last = values.pop()
    if any(value > 255 for value in values):
        return None
    if last >= 256 ** (4 - len(values)):
        return None
    number = 0
    for value in values:
        number = (number << 8) | value
    number = (number << (8 * (4 - len(values)))) | last
    try:
        return ipaddress.IPv4Address(number)
    except ValueError:
        return None


# 本机 TUN/代理 fake-ip 占位段：DNS 劫持返回的占位地址由本机代理按原域名转发，
# 不属于局域网或本机服务；拒绝会使 Clash/Mihomo 等 fake-ip 环境全部请求失败。
_LOCAL_PROXY_PLACEHOLDER_NETWORKS = (
    ipaddress.ip_network("198.18.0.0/15"),  # RFC 2544 基准段（Clash/sing-box 等默认 fake-ip 池）
    ipaddress.ip_network("fc00::/18"),  # Mihomo 默认 IPv6 fake-ip 段
)


def _is_global_address(addr):
    return bool(addr.is_global) and not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _is_connectable_resolved_address(addr):
    """解析结果是否允许连接：全局公网地址或本机代理 fake-ip 占位地址（字面 IP 不豁免）。"""
    if _is_global_address(addr):
        return True
    return any(addr.version == network.version and addr in network for network in _LOCAL_PROXY_PLACEHOLDER_NETWORKS)


def _check_public_host(host, label):
    if not isinstance(host, str) or not host.strip():
        _reject(f"{label}缺少主机名")
    if host != host.rstrip("."):
        _reject(f"{label}地址不允许使用尾部点形式")
    normalized = host.lower()
    if (
        normalized == "localhost"
        or normalized.endswith(".localhost")
        or normalized.endswith(".local")
        or normalized.endswith(".internal")
    ):
        _reject(f"{label}地址不允许指向本机或本地域")
    addr = _parse_ip_literal(normalized)
    if addr is None:
        if "." not in normalized:
            _reject(f"{label}地址不允许使用本机或内网单标签主机名")
        return
    if not _is_global_address(addr):
        _reject(f"{label}地址不允许指向内网或本机")


def _ensure_connection_destination(url):
    """默认传输连接前复核：域名解析后的全部地址须为全局公网或本机代理 fake-ip 占位地址。

    受控拒绝文本以 TransportError 上抛，由传输层原样进入诊断。
    """
    try:
        parsed = _split_url(url, "请求地址")
        host = parsed.hostname or ""
        _check_public_host(host, "请求目标")
        normalized = host.lower()
        if _parse_ip_literal(normalized) is not None:
            return
        try:
            infos = socket.getaddrinfo(normalized, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError:
            _reject("请求地址域名解析失败，已拒绝连接")
        if not infos:
            _reject("请求地址域名解析失败，已拒绝连接")
        for info in infos:
            address = str(info[4][0]).split("%", 1)[0]
            try:
                addr = ipaddress.ip_address(address)
            except ValueError:
                _reject("请求地址解析结果无效，已拒绝连接")
            if not _is_connectable_resolved_address(addr):
                _reject(
                    "请求地址解析到内网或本机，已拒绝连接（如本机使用 TUN/fake-ip 代理，请改用默认 fake-ip 网段或系统代理）"
                )
    except ValueError as error:
        raise TransportError(str(error)) from None


def resolve_api_key(api_key, protocol, base_url, node_id=None):
    """IMG-06：直填优先；仅 Gemini 协议 + 精确默认地址（不带版本段）+ 空 Key 时回退 APIYI_API_KEY。"""
    filled = api_key.strip() if isinstance(api_key, str) else ""
    normalized_base = base_url.strip().rstrip("/")
    if filled:
        key = resolve_submitted_key(filled, normalized_base, node_id)
    else:
        forget_key(node_id)
        if protocol == "v1beta/models" and normalized_base == DEFAULT_BASE_URL:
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


class TransportError(RuntimeError):
    """传输层异常的受控转译：只公开阶段与异常类型，不回显 URL、正文或异常原文（IMG-15）。"""


# 阶段标签与费用提示：只有生成创建请求可能已计费；上传/查询失败不附带计费提示（IMG-12）。
_POST_STAGE_LABELS = {
    "generation": ("生成请求", "；远端结果未知，可能已计费"),
    "upload": ("参考图上传", "；未创建任何生成任务"),
    "query": ("任务查询", "；任务可能仍在远端执行"),
}


def _post(transport, request, timeout, kind="generation"):
    label, hint = _POST_STAGE_LABELS[kind]
    transport.cancel_check()
    try:
        with transport.opener(request, timeout=timeout) as response:
            result = response.status, response.read()
    except urllib.error.HTTPError as error:
        if 400 <= error.code < 600:
            # 保留状态码供协议分支转译；不回显服务端正文（脱敏边界）。
            return error.code, b""
        raise TransportError(f"{label}传输失败（HTTP {error.code}）{hint}") from None
    except TransportError:
        # 连接前校验等传输层自造的受控文本原样保留，不改写为异常类型名。
        raise
    except OSError as error:
        # 超时与断线都不推断远端已撤销；异常链不保留原始异常文本。
        raise TransportError(f"{label}超时或断线（{type(error).__name__}）{hint}") from None
    except Exception as error:
        # opener/响应读取抛出的任意异常（含 ValueError 等）：只公开类型名，不拼接原文（IMG-15）。
        raise TransportError(f"{label}传输失败（{type(error).__name__}）{hint}") from None
    transport.cancel_check()
    return result


def post_json(transport, url, api_key, payload, timeout, kind="generation"):
    """带 Bearer 的 JSON POST；重定向按 HTTPError 上抛（不向新地址发送密钥）。

    kind 标记请求阶段（generation/upload/query），只影响失败诊断的阶段与费用提示。
    """
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    return _post(transport, request, timeout, kind)


def post_multipart(transport, url, api_key, fields, files, timeout, kind="generation"):
    body, content_type = _multipart_body(fields, files)
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": content_type},
    )
    return _post(transport, request, timeout, kind)


def download_image_bytes(transport, url, timeout=DOWNLOAD_TIMEOUT_SECONDS):
    """隔离下载（IMG-06）：不发送 API 鉴权头、不跟随重定向、限制响应体大小。"""
    safe_url = validate_download_url(url)
    request = urllib.request.Request(safe_url, method="GET")
    transport.cancel_check()
    try:
        with transport.opener(request, timeout=timeout) as response:
            status = response.status
            data = response.read(DOWNLOAD_MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        # 重定向与 HTTP 错误均不回显 Location 或正文。
        raise TransportError(f"下载成图失败（HTTP {error.code}）；节点不跟随重定向，请核对服务商结果链接。") from None
    except TransportError:
        # 连接前校验等传输层自造的受控文本原样保留。
        raise
    except Exception as error:
        # 读取响应的任意异常：只公开类型名（IMG-15）。
        raise TransportError(f"下载成图失败（{type(error).__name__}）") from None
    transport.cancel_check()
    if status != 200:
        raise TransportError(f"下载成图失败（HTTP {status}）；请稍后重试或核对服务商结果链接。")
    if len(data) > DOWNLOAD_MAX_BYTES:
        raise TransportError("下载成图超过本地大小上限，已放弃；请降低分辨率后重试。")
    if data[:6] not in (b"\x89PNG\r\n", b"GIF89a", b"GIF87a") and not (
        data[:2] == b"\xff\xd8" or data[:4] == b"RIFF" or data[:2] == b"BM"
    ):
        raise TransportError("下载内容不是可识别的图片格式；已放弃（不回显内容）。")
    logger.info("成图下载完成：%s 字节。", len(data))
    return data
