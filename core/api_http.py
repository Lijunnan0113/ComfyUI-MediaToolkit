"""API 图像生成的传输接缝与连接校验（MediaToolkit 独立实现）。

协议逻辑复用自相邻仓库 ComfyUI-relayapi@aa5173f（MIT License,
Copyright (c) 2026 ComfyUI-RelayAPI），按 add-api-image-generation
设计 §2.5/§3 改写：不导入相邻仓库、不依赖其配置节点，
传输层（POST/下载/时钟/取消）作为接缝注入以便离线模拟。
"""

import http.client
import ipaddress
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from .api_credentials import forget_key, resolve_submitted_key
from .api_diagnostics import HttpTrace, network_failure

DEFAULT_BASE_URL = "https://api.apiyi.com"
DEFAULT_MODEL = "gemini-nano-banana-2.1"
ENV_API_KEY = "APIYI_API_KEY"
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


# 各协议允许出现在 Base URL 末尾的版本段；其他版本段视为错配（IMG-09）。
_VERSION_SEGMENTS = {
    "v1beta/models": ("/v1beta",),
    "v1/images": ("/v1",),
    "v1/chat/completions": ("/v1",),
    "runninghub-/openapi/v2": (),
}
_FULL_ENDPOINT = re.compile(
    r"/(?:v1beta/models/[^/]+:(?:streamGenerateContent|generateContent)|v1/images/(?:generations|edits)|"
    r"v1/chat/completions|openapi/v2(?:/query|/media/upload/binary|/[^/]+/(?:text|image)-to-image)?)$"
)
ERROR_BODY_LIMIT = 8192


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
    if _FULL_ENDPOINT.search(parsed.path.rstrip("/")):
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


def _is_global_address(addr):
    return bool(addr.is_global) and not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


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
        lines.extend((header, data, b"\r\n"))
    lines.append(f"--{boundary}--\r\n".encode())
    return b"".join(lines), f"multipart/form-data; boundary={boundary}"


class TransportError(RuntimeError):
    """传输层异常的受控转译：只公开阶段与异常类型，不回显 URL、正文或异常原文（IMG-15）。"""


# 费用提示由批次按实际发送记录生成。
_POST_STAGE_LABELS = {
    "generation": ("生成请求", ""),
    "upload": ("参考图上传", "；未创建任何生成任务"),
    "query": ("任务查询", "；任务可能仍在远端执行"),
}


def _read_error_body(stream):
    """错误详情只作辅助，读取失败或超限仍按原 HTTP 状态处理。"""
    try:
        data = stream.read(ERROR_BODY_LIMIT + 1)
        return data if len(data) <= ERROR_BODY_LIMIT else b""
    except Exception:
        return b""


def _receive(transport, request, timeout, kind):
    """共享 POST 和有上限的成图读取。保留原有 read 方式与异常类型。"""
    trace = HttpTrace(kind, request_bytes=len(request.data or b""))
    item = getattr(transport, "current_trace", None)
    if item is not None:
        item.requests[kind] = trace
    private = transport.log.private if item is not None else ()
    try:
        response = transport.opener(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        trace.headers_received(error.code, error, private)
        if kind == "download" or not 400 <= error.code < 600:
            raise
        with error:
            return error.code, _read_error_body(error)
    except Exception:
        trace.headers_missing()
        raise
    with response as stream:
        trace.headers_received(stream.status, stream, private)
        if kind != "download" and stream.status >= 400:
            return stream.status, _read_error_body(stream)
        try:
            if kind == "download":
                # HTTPResponse.read(size) 遇 EOF 不抛短读，且会递减 length，须在读取前保留它。
                expected = getattr(stream, "length", None)
                data = stream.read(DOWNLOAD_MAX_BYTES + 1)
                if len(data) <= DOWNLOAD_MAX_BYTES and isinstance(expected, int) and len(data) < expected:
                    raise http.client.IncompleteRead(data, expected - len(data))
            else:
                data = stream.read()
            trace.size = len(data)
        except http.client.IncompleteRead as error:
            # 分块传输的 partial 可能只含完整块，expected 为 None 时不能推算缺口。
            trace.truncated = True
            trace.size = len(error.partial)
            trace.missing = error.expected
            raise
        finally:
            trace.read_finished()
    return trace.status, data


@dataclass(frozen=True)
class PostBody:
    """同一次执行内可共享的最终正文。不保存鉴权头、请求对象或流。"""

    url: str = field(repr=False)
    data: bytes = field(repr=False)
    content_type: str

    @classmethod
    def json(cls, url, payload):
        return cls(url, json.dumps(payload).encode("utf-8"), "application/json")

    @classmethod
    def multipart(cls, url, fields, files):
        data, content_type = _multipart_body(fields, files)
        return cls(url, data, content_type)


def send_post(transport, body: PostBody, api_key, timeout, kind="generation"):
    request = urllib.request.Request(
        body.url, data=body.data, method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": body.content_type},
    )
    label, hint = _POST_STAGE_LABELS[kind]
    transport.cancel_check()
    try:
        result = _receive(transport, request, timeout, kind)
    except urllib.error.HTTPError as error:
        transport.cancel_check()
        raise TransportError(f"{label}传输失败（HTTP {error.code}）{hint}") from None
    except OSError as error:
        # 超时与断线都不推断远端已撤销；异常链不保留原始异常文本。
        raise TransportError(f"{label}失败，{network_failure(error)}{hint}") from None
    except Exception as error:
        # opener/响应读取抛出的任意异常（含 ValueError 等）：只公开类型名，不拼接原文（IMG-15）。
        raise TransportError(f"{label}传输失败（{type(error).__name__}）{hint}") from None
    transport.cancel_check()
    return result


def download_image_bytes(transport, url, timeout=DOWNLOAD_TIMEOUT_SECONDS):
    """隔离下载（IMG-06）：不发送 API 鉴权头、不跟随重定向、限制响应体大小。"""
    safe_url = validate_download_url(url)
    request = urllib.request.Request(safe_url, method="GET")
    transport.cancel_check()
    try:
        status, data = _receive(transport, request, timeout, "download")
    except urllib.error.HTTPError as error:
        # 重定向与 HTTP 错误均不回显 Location 或正文。
        raise TransportError(f"下载成图失败（HTTP {error.code}）；节点不跟随重定向，请核对服务商结果链接。") from None
    except http.client.IncompleteRead as error:
        missing = f"缺 {error.expected:,} B" if error.expected is not None else "缺口未知"
        raise TransportError(f"下载成图响应体未收全（至少收到 {len(error.partial):,} B，{missing}）") from None
    except OSError as error:
        raise TransportError(f"下载成图失败，{network_failure(error)}") from None
    except Exception as error:
        # 读取响应的任意异常：只公开类型名（IMG-15）。
        raise TransportError(f"下载成图失败（{type(error).__name__}）") from None
    transport.cancel_check()
    if status != 200:
        raise TransportError(f"下载成图失败（HTTP {status}）；请稍后重试或核对服务商结果链接。")
    if len(data) > DOWNLOAD_MAX_BYTES:
        raise TransportError("下载成图超过本地大小上限，已放弃；请降低分辨率后重试。")
    return data
