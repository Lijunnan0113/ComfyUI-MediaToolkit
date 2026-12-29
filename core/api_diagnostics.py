"""API 图像生成的本地观测。每个编号由一个线程填写，完成事件交给协调线程打印。"""

import json
import logging
import re
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic
from urllib.error import URLError
from urllib.parse import urlsplit
from uuid import uuid4

logger = logging.getLogger(__name__)
_STAGES = {"generation": "生成", "upload": "上传", "query": "查询", "download": "下载"}
_ID_HEADERS = ("X-Request-ID", "Request-ID", "X-Oneapi-Request-Id", "X-Goog-Request-Id")


# SSL 异常可含主机、证书和第三方原文。只映射已知的结构化原因。
_SSL_REASONS = {
    "CERTIFICATE_VERIFY_FAILED": "证书验证失败",
    "UNEXPECTED_EOF_WHILE_READING": "TLS 连接提前结束",
    "WRONG_VERSION_NUMBER": "TLS 协议版本不匹配",
    "UNSUPPORTED_PROTOCOL": "TLS 协议不受支持",
    "TLSV1_ALERT_PROTOCOL_VERSION": "TLS 协议版本告警",
    "SSLV3_ALERT_HANDSHAKE_FAILURE": "TLS 握手失败",
    "TLSV1_ALERT_INTERNAL_ERROR": "TLS 内部错误告警",
    "TLSV1_ALERT_DECODE_ERROR": "TLS 解码错误告警",
    "DECRYPTION_FAILED_OR_BAD_RECORD_MAC": "TLS 记录解密或校验失败",
    "BAD_LENGTH": "TLS 记录长度异常",
    "RECORD_LAYER_FAILURE": "TLS 记录层错误",
    "SSLV3_ALERT_BAD_RECORD_MAC": "TLS 记录校验失败",
    "SSLV3_ALERT_BAD_CERTIFICATE": "TLS 证书告警",
    "TLSV1_ALERT_UNKNOWN_CA": "TLS 证书颁发机构未知",
}


ERROR_BODY_LIMIT = 8192
# 错误的含义和措辞由服务端决定。这里只限制可展示的数据，不维护服务商错误词表。
_REDACTED = "[已隐藏]"
_UNDISPLAYABLE = "正文未展示"
_ERROR_FIELDS = {
    "error", "errors", "errormessage", "error_message", "errorcode", "error_code", "code",
    "type", "message", "msg", "localized_message", "detail", "details", "reason", "param", "title",
}
_PRIVATE_FIELD = re.compile(
    r"key$|token$|secret|password|authorization|credential|cookie|signature|prompt|headers?|base64|b64json|"
    r"^(auth|user|uid|userid|username|account|accountid|email|taskid|request|requestbody|payload|body|input|"
    r"messages|contents?|candidates|choices|results?|images?|inlinedata|dataurl|raw|originalrequest|"
    r"url|uri|stack|traceback|debug)$", re.I,
)
_PRIVATE_TEXT = re.compile(
    r"""https?://[^\s"'<>]+|data:[^\s,]*;base64,[^\s"']*|(?:bearer|basic)\s+\S+|"""
    r"""(?<![a-z0-9])(?:sk-|AIza|nap_)[\w.-]+|[a-z0-9+/_=-]{80,}|"""
    r"""(?:用户(?:编号|ID)?|user(?:[_ -]?id)?|uid)\s*[:：=#\[]?\s*\d+\]?|"""
    r"""[\w.+-]{1,128}@[\w.-]{1,128}\.\w+""", re.I,
)
_PRIVATE_ASSIGNMENT = re.compile(
    r"""(?:api[_ -]?key|authorization|token|secret|password|cookie|signature|prompt|提示词|密钥)["']?\s*[:=：]""",
    re.I,
)


def _error_detail(payload, private):
    """生成单行、限长的控制台详情。过滤先于截断，避免留下部分凭据。"""
    secrets = sorted({value.strip() for value in private if value.strip()}, key=len, reverse=True)

    def clean_text(text):
        if text.lstrip().startswith("<"):
            return _REDACTED
        for value in secrets:
            # 短提示词或任务编号不应破坏 message 等字段名和普通单词。
            if len(value) < 4 and value != private[0]:
                text = re.sub(rf"(?<![a-zA-Z0-9]){re.escape(value)}(?![a-zA-Z0-9])", _REDACTED, text)
            else:
                text = text.replace(value, _REDACTED)
        assignment = _PRIVATE_ASSIGNMENT.search(text)
        if assignment:
            text = text[:assignment.start()] + _REDACTED
        if '{"' in text:
            text = text.partition('{"')[0] + _REDACTED
        text = _PRIVATE_TEXT.sub(_REDACTED, text)
        return "".join(c if c.isprintable() else " " for c in text)

    def clean(value, depth=0):
        if depth > 6:
            return "…"
        if isinstance(value, dict):
            fields = {}
            for key, item in value.items():
                name = re.sub(r"[\W_]", "", key).lower()
                if _PRIVATE_FIELD.search(name) or (name == "data" and not isinstance(item, dict)):
                    continue
                label = clean_text(key)
                if _REDACTED not in label:
                    fields[label] = clean(item, depth + 1)
            return fields
        if isinstance(value, list):
            return [clean(item, depth + 1) for item in value]
        if isinstance(value, str):
            # 部分中转把上游错误对象再次编码在 message 中。
            if value.lstrip().startswith("{"):
                try:
                    return clean(json.loads(value), depth + 1)
                except (ValueError, RecursionError):
                    return _REDACTED
            return clean_text(value)
        return _REDACTED if str(value) in private else value

    if isinstance(payload, str):
        result = clean_text(payload)
    elif isinstance(payload, dict):
        result = json.dumps(clean(payload), ensure_ascii=False)
    else:
        return _UNDISPLAYABLE
    return result if len(result) <= 4096 else result[:4096] + "…（已截断）"


def record_business_error(control, kind, payload, private=()):
    """仅在协议确定失败时读取 2xx 中的错误，避免记录成图、正常回复和大体积数据。"""
    item = getattr(control, "current_trace", None)
    trace = item.requests.get(kind) if item else None
    if trace is None or not isinstance(payload, dict):
        return
    if trace.size is None or trace.size > ERROR_BODY_LIMIT:
        return
    # 2xx 也可能包含候选图片、模型回复或下载地址，只选取错误相关的顶层字段。
    error = {key: item for key, item in payload.items() if key.lower() in _ERROR_FIELDS}
    data = payload.get("data")
    if isinstance(data, dict):
        nested = {key: item for key, item in data.items() if key.lower() in _ERROR_FIELDS}
        if nested:
            error["data"] = nested
    if error:
        trace.provider_detail = _error_detail(error, control.log.private + private)


def _retry_after(headers):
    try:
        value = (headers.get("Retry-After") or headers.get("retry-after") or "").strip()
        if re.fullmatch(r"[0-9]{1,8}", value):
            return f"{int(value)} 秒"
        if value and len(value) <= 64:
            return parsedate_to_datetime(value).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (AttributeError, TypeError, ValueError, OverflowError, OSError):
        pass
    return ""


class ProtocolError(RuntimeError):
    """协议响应不符合预期（不含原始正文）。"""


class PreparationError(RuntimeError):
    """素材准备阶段失败（上传/编码）；消息只含受控原因，整批未提交。"""


def query_warning(transport, reason):
    """临时查询错误只关联当前查询的观测记录。"""
    prefix = getattr(transport, "log_prefix", "RunningHub")
    item = getattr(transport, "current_trace", None)
    trace = item.requests.get("query") if item is not None else None
    logger.warning("%s %s%s，继续等待。", prefix, trace.describe() + " | " if trace else "", reason)
    if trace:
        trace.provider_detail = ""  # 查询耗尽预算时不在最终失败行重复已打印的详情。


def network_failure(error):
    """urllib 可能包装连接阶段的 OSError。禁止输出 reason 原文或证书文本。"""
    if isinstance(error, URLError) and isinstance(error.reason, OSError):
        error = error.reason
    if isinstance(error, ssl.SSLError):
        reason = getattr(error, "reason", None)
        library = getattr(error, "library", None)
        if type(reason) is not str or reason not in _SSL_REASONS:
            reason = None
        if isinstance(error, ssl.SSLCertVerificationError):
            category = "证书验证失败"
        elif isinstance(error, ssl.SSLEOFError):
            category = "TLS 连接提前结束"
        elif isinstance(error, ssl.SSLZeroReturnError):
            category = "TLS 连接已关闭"
        elif isinstance(error, ssl.SSLSyscallError):
            category = "TLS 系统调用失败"
        else:
            category = _SSL_REASONS.get(reason, "TLS 错误，具体原因未知")
        fields = ["SSLError"]
        if type(library) is str and library in ("SSL", "X509", "PEM", "SYS"):
            fields.append(f"library={library}")
        if reason:
            fields.append(f"reason={reason}")
        for name in ("errno", "verify_code"):
            value = getattr(error, name, None)
            if type(value) is int and 0 <= value <= 2**31 - 1:
                fields.append(f"{name}={value}")
        return f"{category}（{' · '.join(fields)}）"
    if isinstance(error, TimeoutError):
        return "超时（TimeoutError）"
    if isinstance(error, ConnectionResetError):
        return "连接被重置（ConnectionResetError）"
    if isinstance(error, ConnectionRefusedError):
        return "连接被拒绝（ConnectionRefusedError）"
    return f"连接异常（{type(error).__name__}）"


def _duration(seconds):
    if seconds < 0.001:
        return "<1ms"
    return f"{seconds * 1000:.0f}ms" if seconds < 1 else f"{seconds:.2f}s"


def _request_id(response, private):
    """只接受有限长度的请求编号，忽略不规范的头和可疑的凭据回显。"""
    try:
        headers = response.headers
        for name in _ID_HEADERS:
            value = headers.get(name) or headers.get(name.lower())
            if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,96}", value):
                continue
            if not re.search(r"[0-9]", value) or value.lower().startswith(("sk-", "bearer", "aiza")):
                continue
            if not any(secret in value or value in secret for secret in private):
                return value
    except Exception:  # 响应头仅供辅助诊断，不能使读取失败。
        pass
    return ""


@dataclass
class HttpTrace:
    """一个 HTTP 往返。只存计时、计数和已过滤的诊断，不持有请求、原始响应或异常。"""

    kind: str
    started: float = field(default_factory=lambda: monotonic())
    request_bytes: int = 0
    status: int | None = None
    wait: float = 0
    read_started: float = field(init=False, repr=False)
    read: float | None = None
    size: int | None = None
    missing: int | None = None
    truncated: bool = False
    request_id: str = ""
    retry_after: str = ""
    provider_detail: str = ""

    def record_http_error(self, body, headers, private):
        """仅保留过滤后的错误详情，不让解析失败覆盖原 HTTP 状态。"""
        self.provider_detail = _UNDISPLAYABLE
        if body is None:
            return
        try:
            if self.size > ERROR_BODY_LIMIT:
                self.provider_detail = f"正文超过 {ERROR_BODY_LIMIT} B，未展示"
                return
            if not body:
                self.provider_detail = "正文为空"
                return
            text = body.decode("utf-8-sig").strip()
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                mime = headers.get("Content-Type", "").partition(";")[0].strip().lower()
                if mime != "text/plain" or text.startswith(("<", "{", "[", '"')) or "\x00" in text:
                    return
                payload = text
            else:
                if not isinstance(payload, dict):
                    return
            self.provider_detail = _error_detail(payload, private)
        except Exception:  # 诊断不能覆盖原始 HTTP 失败或导致重发。
            return

    def headers_missing(self):
        self.wait = monotonic() - self.started

    def headers_received(self, status, response, private):
        self.wait = monotonic() - self.started
        self.status = status
        self.request_id = _request_id(response, private)
        if status >= 400:
            self.retry_after = _retry_after(getattr(response, "headers", None))
        self.read_started = monotonic()

    def read_finished(self):
        self.read = monotonic() - self.read_started

    def describe(self):
        stage = _STAGES[self.kind]
        if self.status is None:
            return f"{stage} · 未收到响应头 · 等待 {_duration(self.wait)}"
        fields = [f"{stage} HTTP {self.status}", f"等响应头 {_duration(self.wait)}"]
        if self.read is not None:
            fields.append(f"读取 {_duration(self.read)}")
        if self.truncated:
            fields.append("响应体未收全")
            if self.missing is None:
                fields.append(f"至少收到 {self.size:,} B，缺口未知")
            else:
                fields.append(f"已收 {self.size:,} / {self.size + self.missing:,} B，缺 {self.missing:,} B")
        elif self.size is not None:
            fields.append(f"{self.size / (1 << 20):.2f} MiB" if self.size >= 1 << 20 else f"{self.size:,} B")
        elif self.read is not None:
            fields.append("读取中断")
        if self.request_id:
            fields.append(f"请求ID={self.request_id}")
        if self.provider_detail:
            fields.append(f"服务端错误 {self.provider_detail}")
        return " · ".join(fields)


@dataclass
class ImageTrace:
    started: float = field(default_factory=lambda: monotonic())
    elapsed: float = 0
    # 轮询只保留最近一次，下载不覆盖创建请求的 ID。
    requests: dict[str, HttpTrace] = field(default_factory=dict)

    def complete(self):
        self.elapsed = monotonic() - self.started


class BatchLog:
    def __init__(self):
        self.prefix = f"[API图像 {uuid4().hex[:8]}]"
        self.started = monotonic()
        self.private = ()
        self.preparation = ImageTrace()
        self.items = {}

    def start(self, config, node_id, references, capability):
        self.private = (config["api_key"], config["prompt"])
        host = urlsplit(config["base_url"]).hostname
        model = config["model"]
        if not re.fullmatch(r"[a-zA-Z0-9.:-]{1,253}", host) or any(s.lower() in host for s in self.private):
            host = "自定义主机"
        if len(model) > 120 or any(s in model for s in self.private):
            model = "自定义模型"
        node = str(node_id or "-")
        if not re.fullmatch(r"[a-zA-Z0-9_:-]{1,64}", node) or node in self.private:
            node = "-"
        shape = config["aspect_ratio"]
        if shape == "auto":
            shape += "（" + capability["auto_hint"] + "）"
        if "resolution" in capability["active_fields"] and not (
            config["aspect_ratio"] == "auto" and config.get("request_format") == "GPT Image 2"
        ):
            shape += " " + config["resolution"]
        logger.info(
            "%s 节点 %s | %s | %s · %s · %s | %s · 参考图 %d 张 · 目标 %d 张 · 最大并发 %d · 生成请求超时 %ds",
            self.prefix, node, datetime.now().astimezone().isoformat(timespec="seconds"),
            host, config["api_format"], model, shape, references,
            config["image_count"], config["max_concurrency"], config["timeout_seconds"],
        )

    def result(self, slot, tensor, reason):
        item = self.items[slot]
        if reason:
            result = "失败"
        else:
            _, height, width, _ = tensor.shape
            result = f"成功 {width}×{height}"
        parts = [f"{self.prefix} #{slot + 1} {result} | {_duration(item.elapsed)}"]
        generation = item.requests.get("generation")
        if generation is not None:
            offset = generation.started - self.started
            parts.append(f"批次 +{offset:.2f}s 发起 · 请求体 {generation.request_bytes:,} B")
        parts.extend(http.describe() for http in item.requests.values())
        if reason:
            parts.append(reason)
        logger.log(logging.WARNING if reason else logging.INFO, " | ".join(parts))

    def finish(self, target, sent, failed, skipped):
        success = target - len(failed) - len(skipped)
        outcome = "完成" if not failed else ("部分成功" if success else "全部失败")
        summary = f"目标 {target} · 已发 {sent} · 成功 {success} · 失败 {len(failed)}"
        if failed:
            summary += "（" + "、".join(f"#{n}" for n in failed) + "）"
        if skipped:
            summary += f" · 未提交 {len(skipped)}（" + "、".join(f"#{n}" for n in skipped) + "）"
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "%s %s | %s | %s", self.prefix, outcome, _duration(monotonic() - self.started), summary,
        )
