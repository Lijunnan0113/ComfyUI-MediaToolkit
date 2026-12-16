"""API 图像生成的本地观测。每个编号由一个线程填写，完成事件交给协调线程打印。"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

logger = logging.getLogger(__name__)
_STAGES = {"generation": "生成", "upload": "上传", "query": "查询", "download": "下载"}
_ID_HEADERS = ("X-Request-ID", "Request-ID", "X-Oneapi-Request-Id", "X-Goog-Request-Id")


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
    status: int | None = None
    wait: float = 0
    read_started: float = field(init=False, repr=False)
    read: float | None = None
    size: int | None = None
    missing: int | None = None
    truncated: bool = False
    request_id: str = ""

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
            return f"{stage} · 未收到响应头"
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

    def start(self, config, node_id, references, active):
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
        if "resolution" in active:
            shape += " " + config["resolution"]
        logger.info(
            "%s 节点 %s | %s | %s · %s · %s | %s · 参考图 %d 张 · 并发 %d 张 · 超时 %ds",
            self.prefix, node, datetime.now().astimezone().isoformat(timespec="seconds"),
            host, config["api_format"], model, shape, references, config["image_count"], config["timeout_seconds"],
        )

    def result(self, slot, tensor, reason):
        item = self.items[slot]
        if reason:
            result = "失败"
        else:
            _, height, width, _ = tensor.shape
            result = f"成功 {width}×{height}"
        parts = [f"{self.prefix} #{slot + 1} {result} | {_duration(item.elapsed)}"]
        parts.extend(http.describe() for http in item.requests.values())
        if reason:
            parts.append(reason)
        logger.log(logging.WARNING if reason else logging.INFO, " | ".join(parts))

    def finish(self, target, sent, failed, adjusted=()):
        outcome = "完成" if not failed else ("全部失败" if len(failed) == target else "部分成功")
        summary = f"目标 {target} · 已发 {sent} · 成功 {target - len(failed)} · 失败 {len(failed)}"
        if failed:
            summary += "（" + "、".join(f"#{n}" for n, _ in failed) + "）"
        if adjusted:
            summary += " | 尺寸已对齐 " + "、".join(f"#{n}" for n in adjusted)
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "%s %s | %s | %s", self.prefix, outcome, _duration(monotonic() - self.started), summary,
        )
