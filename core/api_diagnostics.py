"""API 图像生成的本地观测。每个编号由一个线程填写，完成事件交给协调线程打印。"""

import logging
import re
import ssl
from dataclasses import dataclass, field
from datetime import datetime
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
    """一个 HTTP 往返。只存时间、计数与已筛选的 ID，不持有请求、响应或异常。"""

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

    def headers_missing(self):
        self.wait = monotonic() - self.started

    def headers_received(self, status, response, private):
        self.wait = monotonic() - self.started
        self.status = status
        self.request_id = _request_id(response, private)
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
