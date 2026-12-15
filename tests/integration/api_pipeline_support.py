"""fix-api-image-generation-pipeline 的共享模拟传输（离线，无真实网络）。

`RecordingTransport` 按 URL 记录每次 opener 调用（路径、序号、请求体），由脚本按路径
返回响应或抛异常；`FakeClock` 提供可控时钟与休眠记录。只保存测试标记，不写鉴权值。
"""

import json
import threading

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
SENSITIVE = "MOCK-SENSITIVE-MARKER"


class FakeResponse:
    def __init__(self, status, body, headers=None):
        self.status = status
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, amount=None):
        return self._body

    def get_header(self, name, default=None):
        return self.headers.get(name, default)


class FakeClock:
    def __init__(self, start=0.0):
        self.now = start
        self.slept = []

    def __call__(self):
        return self.now

    def sleeper(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class RecordingTransport:
    """按 URL 关键字路由的模拟传输；`plan` 为 (matcher, response_or_exception) 序列。

    matcher 为 URL 子串或 callable(url) -> bool；未命中时抛 AssertionError。
    `gate` 可设置为 threading.Event，opener 在返回前等待放行（IMG-11 屏障）。
    """

    def __init__(self, *plan, clock=None):
        self._lock = threading.Lock()
        self.calls = []  # (url, body, timeout) 按调用顺序
        self.plan = list(plan)
        self.clock = clock or FakeClock()
        self.sleeper = self.clock.sleeper
        self.cancel_hooks = []
        self.gate = None
        self.before_return = None  # callable(url) -> None，在响应返回前执行

    def cancel_check(self):
        for hook in self.cancel_hooks:
            hook()

    def count(self, keyword):
        with self._lock:
            return sum(1 for url, _, _ in self.calls if keyword in url)

    def bodies(self, keyword):
        with self._lock:
            return [body for url, body, _ in self.calls if keyword in url]

    def opener(self, request, timeout=None):
        url = request.full_url
        with self._lock:
            self.calls.append((url, request.data, timeout))
        if self.before_return is not None:
            self.before_return(url)  # 已进入传输（请求交给传输层，响应尚未返回）
        if self.gate is not None:
            self.gate.wait(timeout=10)
        for index, (matcher, items) in enumerate(self.plan):
            hit = matcher(url) if callable(matcher) else matcher in url
            if not hit:
                continue
            # 条目为序列时按调用次序逐个消耗（用尽后重复最后一项）；单个条目可重复匹配。
            item = items.pop(0) if isinstance(items, list) and len(items) > 1 else (items[0] if isinstance(items, list) else items)
            if isinstance(item, Exception):
                raise item
            return item() if callable(item) else item
        raise AssertionError(f"模拟传输未定义的请求：{url}")
