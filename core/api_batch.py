"""单批图像生成的准备、中断、并发补位、记账与按原编号交付。"""

import contextlib
import logging
import threading
import urllib.error
from dataclasses import dataclass
from queue import Empty, SimpleQueue

from torch import Tensor

from . import api_media
from . import api_protocols as protocols
from .api_diagnostics import BatchLog, ImageTrace, PreparationError, ProtocolError
from .api_http import DEFAULT_MODEL, PostBody, TransportError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, repr=False)
class SlotResult:
    """已启动编号的完成事件。异常仅保留受控说明，不保留原始异常或响应。"""

    number: int
    image: Tensor | None = None
    text: str = ""
    reason: str = ""
    billing_uncertain: bool = False


@dataclass(frozen=True, repr=False)
class BatchResult:
    images: list[Tensor]
    response: str
    status: str


class BatchControl:
    """批次协调者（IMG-11/12）：包装传输，统一检查宿主中断并向全部工作单元广播停止。

    - 宿主中断 `comfy.model_management.InterruptProcessingException` 直接继承 BaseException，
      且宿主检查函数抛出后清除中断标志（只抛一次）。任一线程首次捕获即保存原异常并置位停止
      信号；之后所有工作单元只依据停止信号退出，不再重复调用宿主检查函数。
    - 已发记录是结构化的：只有生成创建请求真正进入传输（opener 被调用）时登记
      `(编号, "generation")`；上传、查询、下载不计入。汇总由记录计算，不由文本反推。
    - 协议层通过本对象的同名方法访问传输（opener/clock/sleeper/cancel_check），因此
      protocols 无需感知中断类型。
    """

    def __init__(self, transport):
        self._transport = transport
        self.log = BatchLog()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._dispatch_closed = False
        self._interrupt = None  # (exception, slot|None)
        self._sent = {}  # slot -> 阶段标记（目前只有 "generation"）
        self._slot_local = threading.local()

    def run_stoppable(self, function, *args, poll_seconds=0.05):
        """在工作线程执行阻塞调用，协调者在等待期间轮询停止信号（IMG-11：本地等待可停止）。

        已交给系统网络栈的请求本身无法中断（文档化边界）；但取消后不再等待它返回：停止信号触发
        即退出并传播中断，迟到结果丢弃。
        """
        outcome = {}

        def target():
            try:
                outcome["value"] = function(*args)
            except BaseException as error:  # noqa: BLE001 - 原样交给调用线程分类
                outcome["error"] = error

        worker = threading.Thread(target=target, daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(timeout=poll_seconds)
            if worker.is_alive():
                self.cancel_check()  # 停止信号已置位时抛 BatchStopped，由调用方传播中断
        if "error" in outcome:
            raise outcome["error"]
        return outcome["value"]

    def opener(self, request, **kwargs):
        """与停止信号串行判定是否准入，实际网络 I/O 不持锁。"""
        generation = getattr(self._slot_local, "generation", False)
        with self._lock:
            if self._stop.is_set():
                raise BatchStopped("批次已停止")
            if generation:
                self._sent[self._slot_local.slot] = "generation"
        # 响应头已能判定创建被拒。不要等错误正文读完才停止补位。
        try:
            response = self._transport.opener(request, **kwargs)
        except urllib.error.HTTPError as error:
            if generation and error.code in protocols.CREATION_REJECTIONS:
                self.close_dispatch()
            raise
        if generation and response.status in protocols.CREATION_REJECTIONS:
            self.close_dispatch()
        return response

    @property
    def clock(self):
        return self._transport.clock

    @property
    def sleeper(self):
        return self._transport.sleeper

    def cancel_check(self):
        """先看停止信号，再把宿主检查抛出的异常记为中断并广播停止。

        官方 InterruptProcessingException 继承 BaseException（不是 Exception 子类），因此这里
        捕获 BaseException；KeyboardInterrupt/SystemExit 不是宿主中断，原样传播。
        """
        if self._stop.is_set():
            raise BatchStopped("批次已停止")
        try:
            self._transport.cancel_check()
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as error:  # noqa: BLE001 - 官方中断类直接继承 BaseException
            self.record_interrupt(error)
            raise BatchStopped("批次已停止") from None

    def start_slot(self, worker, slot):
        """创建拒绝与下一编号的启动互斥，已启动项仍可正常查询和下载。"""
        with self._lock:
            if self._stop.is_set():
                raise BatchStopped("批次已停止")
            if self._dispatch_closed:
                return False
            threading.Thread(target=worker, args=(slot,), daemon=True).start()
            return True

    def close_dispatch(self):
        with self._lock:
            self._dispatch_closed = True

    def enter_slot(self, slot):
        """绑定线程槽位（用于中断归因与已发登记）；不在此处登记已发。"""
        self._slot_local.slot = slot
        self.log.items[slot] = ImageTrace()
        self.cancel_check()

    @property
    def current_trace(self):
        slot = getattr(self._slot_local, "slot", None)
        return self.log.preparation if slot is None else self.log.items[slot]

    @property
    def log_prefix(self):
        return f"{self.log.prefix} #{self._slot_local.slot + 1}"

    def record_interrupt(self, error):
        with self._lock:
            if self._interrupt is None:
                self._interrupt = (error, getattr(self._slot_local, "slot", None))
                self._stop.set()

    @contextlib.contextmanager
    def generation_request(self):
        """标记线程即将进入生成创建传输；opener 被调用时才登记已发。"""
        self._slot_local.generation = True
        try:
            yield
        finally:
            self._slot_local.generation = False

    def sent_slots(self):
        with self._lock:
            return dict(self._sent)

    def re_raise_interrupt(self):
        """中断优先于部分成功：向宿主重新抛出原中断（一次性）。"""
        if self._interrupt is not None:
            error, slot = self._interrupt
            prefix = self.log.prefix if slot is None else f"{self.log.prefix} #{slot + 1}"
            sent = len(self.sent_slots())
            logger.warning(
                "%s 宿主中断 | 已发 %d | 已停止新请求%s", prefix, sent, "，远端状态未知" if sent else ""
            )
            raise error


class BatchStopped(RuntimeError):
    """停止信号触发后的受控退出；由协调者统一转换为中断传播，不计为单图失败。"""


def generate_batch(transport, config, images, node_id, capability, progress) -> BatchResult:
    """每批单独准备素材与请求体。宿主中断优先于部分结果。"""
    control = BatchControl(transport)
    try:
        control.cancel_check()
        limit = None
        if config["api_format"] == "v1beta/models" and config["model"] == DEFAULT_MODEL:
            limit = 14
        elif config.get("request_format") == "GPT Image 2":
            limit = 16
        references = api_media.collect_reference_images(images, limit=limit, cancel_check=control.cancel_check)
        control.log.start(config, node_id, len(references), capability)
        media = protocols.prepare_batch_media(control, config, references)
        del references
        control.cancel_check()
        try:
            prepared = control.run_stoppable(protocols.build_generation_request, config, media)
        except BatchStopped:
            raise
        except Exception:
            logger.warning("%s 构造生成请求失败 | 已发 0，整批未提交", control.log.prefix)
            raise RuntimeError("构造生成请求失败，已发 0，整批未提交，请检查输入。") from None
        del media
        control.cancel_check()
        results = _dispatch(control, config, prepared, progress)
        return _assemble(control, config, results)
    except PreparationError as error:
        upload = control.log.preparation.requests.get("upload")
        logger.warning(
            "%s 准备失败 | 已发 0，整批未提交 | %s%s",
            control.log.prefix, upload.describe() + " | " if upload else "", error,
        )
        raise ValueError(f"参考图准备失败，已发 0，整批未提交：{error}") from None
    except BatchStopped:
        control.re_raise_interrupt()
        raise


def _dispatch(control, config, prepared: PostBody, progress) -> list[SlotResult]:
    """仅协调线程消费完成事件、补位、记录结果并推进宿主进度。"""
    count = config["image_count"]
    limit = config["max_concurrency"]
    finished = SimpleQueue()
    results = []

    def worker(slot):
        try:
            control.enter_slot(slot)
            image, text = protocols.execute_generation(control, config, prepared)
            result = SlotResult(slot + 1, image, text)
        except BatchStopped:
            return
        except Exception as error:
            rejected = isinstance(error, protocols.CreationRejected)
            sent = slot in control.sent_slots()
            reason = _describe_failure(error, sent)
            generation = control.current_trace.requests.get("generation")
            if generation and generation.retry_after:
                reason += f"（Retry-After {generation.retry_after}）"
            result = SlotResult(slot + 1, reason=reason, billing_uncertain=sent and not rejected)
        except BaseException as error:
            control.record_interrupt(error)
            return
        control.current_trace.complete()
        finished.put(result)

    started = 0
    while True:
        while started < count and started - len(results) < limit:
            control.cancel_check()
            if not control.start_slot(worker, started):
                break
            started += 1
        control.cancel_check()
        if len(results) == started:
            break
        try:
            result = finished.get(timeout=0.05)
        except Empty:
            continue
        control.cancel_check()
        control.log.result(result.number - 1, result.image, result.reason)
        results.append(result)
        progress(len(results), count)

    for processed in range(started + 1, count + 1):
        control.cancel_check()
        progress(processed, count)
    return sorted(results, key=lambda item: item.number)


def _describe_failure(error, sent):
    if isinstance(error, (ProtocolError, TransportError)):
        reason = str(error)
    else:
        reason = "响应处理失败" if sent else "构造生成请求失败"
    if not sent:
        return f"请求未发出：{reason}"
    return reason.rstrip("。；")


def _assemble(control, config, results: list[SlotResult]) -> BatchResult:
    target = config["image_count"]
    sent = control.sent_slots()
    succeeded = [r for r in results if not r.reason]
    failed = [r for r in results if r.reason]
    skipped = range(len(results) + 1, target + 1)
    control.log.finish(target, len(sent), [r.number for r in failed], skipped)

    counts = f"目标 {target}，已发 {len(sent)}，成功 {len(succeeded)}，失败 {len(failed)}"
    if skipped:
        counts += f"，未提交 {len(skipped)}（编号：{'、'.join(map(str, skipped))}，创建被拒绝后停止补位）"
    billing = "已发且结果未确认的请求可能已计费，节点不会自动重试。" if any(r.billing_uncertain for r in failed) else ""
    if not succeeded:
        summary = "；".join(f"第 {r.number} 张：{r.reason}" for r in failed)
        raise RuntimeError(f"API 图像生成全部失败：{counts}。{billing}{summary}")

    status = [counts + "。", f"成功编号：{'、'.join(str(r.number) for r in succeeded)}。"]
    status.extend(f"第 {r.number} 张失败：{r.reason}" for r in failed)
    if billing:
        status.append(billing)
    if config["api_format"] == "v1beta/models" and config["google_search"]:
        status.append("本次开启 Google 搜索工具，可能产生额外费用。")
    if len(succeeded) == 1:
        response = succeeded[0].text or ""
    else:
        response = "\n".join(f"[{r.number}] {r.text}" for r in succeeded if r.text)
    return BatchResult([r.image for r in succeeded], response, "\n".join(status))
