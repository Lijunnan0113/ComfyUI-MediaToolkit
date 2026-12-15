"""API 图像生成节点（MediaToolkit_GenerateImageByAPI）。

并发编排与输出组批按 add-api-image-generation 设计 §2.2/§3.3 实现：
生成张数 N 即并发请求数，素材一组供 N 个请求复用；成功图按原请求编号
升序组批，以编号最小的成功图为尺寸基准等比缩放居中补黑边。
D1 未决（设计 §2.2）：保留宿主普通缓存，不设 fingerprint_inputs、
不设 not_idempotent。
"""

import contextlib
import logging
import threading

import torch
from comfy_api.latest import io

from ...core import api_protocols as protocols
from ...core.api_http import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    TransportError,
    resolve_api_key,
    validate_base_url,
    validate_model_id,
)
from ...core.api_protocols import TIMEOUT_DEFAULT, TIMEOUT_MAX, TIMEOUT_MIN
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


def _reject(reason):
    raise ValueError(reason)


def _validate_config(
    selection,
    api_key,
    base_url,
    model,
    prompt,
    image_count,
    aspect_ratio,
    resolution,
    google_search,
    timeout_seconds,
):
    """控件级预检（IMG-01）：全部在网络调用前完成，错误指向具体控件。"""
    api_format = selection["api_format"]
    if not isinstance(prompt, str) or not prompt.strip():
        _reject("提示词必填：去除首尾空白后不能为空")
    if isinstance(image_count, bool) or not isinstance(image_count, int):
        _reject("生成张数必须是整数")
    if not protocols.IMAGE_COUNT_MIN <= image_count <= protocols.IMAGE_COUNT_MAX:
        _reject(f"生成张数必须在 {protocols.IMAGE_COUNT_MIN}～{protocols.IMAGE_COUNT_MAX} 之间")
    if not isinstance(google_search, bool):
        _reject("Google 搜索必须是布尔值")
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int):
        _reject("单次超时必须是整数")
    if not TIMEOUT_MIN <= timeout_seconds <= TIMEOUT_MAX:
        _reject(f"单次超时必须在 {TIMEOUT_MIN}～{TIMEOUT_MAX} 秒之间")
    if resolution not in protocols.RESOLUTIONS:
        _reject("分辨率必须从已声明选项中选择")
    if aspect_ratio not in protocols.ratios_for(api_format, selection.get("request_format", "通用")):
        _reject("画面比例必须从当前协议支持的选项中选择；请重新选择画面比例")
    clean_base_url = validate_base_url(base_url, api_format)
    clean_model = validate_model_id(model)
    clean_key = resolve_api_key(api_key, api_format, base_url)
    return {
        **selection,
        "api_key": clean_key,
        "base_url": clean_base_url,
        "model": clean_model,
        "prompt": prompt.strip(),
        "image_count": image_count,
        "aspect_ratio": aspect_ratio,
        "resolution": resolution,
        "google_search": google_search,
        "timeout_seconds": timeout_seconds,
    }


class BatchControl:
    """批次协调者（IMG-11/12）：包装传输，统一检查宿主中断并向全部工作单元广播停止。

    - 宿主中断 `comfy.model_management.InterruptProcessingException` 直接继承 BaseException，
      且宿主检查函数抛出后清除中断标志（只抛一次）。任一线程首次捕获即保存原异常并置位停止
      信号；之后所有工作单元只依据停止信号退出，不再重复调用宿主检查函数。
    - 已发记录是结构化的：只有生成创建请求真正进入传输（opener 被调用）时登记
      `(编号, "generation")`；上传、查询、下载、公钥获取不计入。汇总由记录计算，不由文本反推。
    - 协议层通过本对象的同名方法访问传输（opener/clock/sleeper/cancel_check），因此
      protocols 无需感知中断类型。
    """

    def __init__(self, transport):
        self._transport = transport
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._interrupt = None  # (exception, slot|None)
        self._sent = {}  # slot -> 阶段标记（目前只有 "generation"）
        self._slot_local = threading.local()

    # ── 协议层使用的传输接口 ──────────────────────────────────────

    @property
    def opener(self):
        """包装后的传输 opener：生成创建请求进入系统网络栈的那一刻登记"已发"。

        协议层用 `generation_request()` 包住创建 POST；未进入该上下文的调用（上传、查询、
        下载、公钥获取）不登记。
        """
        transport_opener = self._transport.opener

        def recording_opener(request, **kwargs):
            if getattr(self._slot_local, "generation", False):
                with self._lock:
                    self._sent[self._slot_local.slot] = "generation"
            return transport_opener(request, **kwargs)

        return recording_opener

    @property
    def clock(self):
        return self._transport.clock

    @property
    def sleeper(self):
        return self._transport.sleeper

    def cancel_check(self):
        self.check_cancel()

    def check_cancel(self):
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
            self._record_interrupt(error)
            raise BatchStopped("批次已停止") from None

    def _record_interrupt(self, error):
        """任一线程首次捕获宿主中断：保存原异常（含归因编号）并置位停止信号。"""
        with self._lock:
            if self._interrupt is None:
                self._interrupt = (error, getattr(self._slot_local, "slot", None))
        self._stop.set()

    # ── 工作单元生命周期 ─────────────────────────────────────────

    def enter_slot(self, slot):
        """绑定线程槽位（用于中断归因与已发登记）；不在此处登记已发。"""
        self.check_cancel()
        self._slot_local.slot = slot

    def record_interrupt(self, error):
        """停止信号来源之二：工作线程直接捕获到宿主中断类（非 Exception 的 BaseException）。

        与 check_cancel 的捕获同路径：保存原异常（首次捕获生效）并广播停止信号。
        """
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

    def sent(self, slot):
        with self._lock:
            return slot in self._sent

    def sent_slots(self):
        with self._lock:
            return dict(self._sent)

    @property
    def interrupted(self):
        return self._interrupt is not None

    def interrupt_error(self):
        return self._interrupt[0] if self._interrupt else None

    def re_raise_interrupt(self):
        """中断优先于部分成功：向宿主重新抛出原中断（一次性）。"""
        if self._interrupt is not None:
            error, slot = self._interrupt
            logger.info("API 图像生成被宿主中断（编号 %s 之后停止新请求）。", (slot + 1) if slot is not None else "准备阶段")
            raise error


class BatchStopped(RuntimeError):
    """停止信号触发后的受控退出；由协调者统一转换为中断传播，不计为单图失败。"""


def align_images_to_base(tensors):
    """以编号最小的成功图为尺寸基准，等比缩放并居中补黑边（设计 §3.3）。

    返回 (组批张量, 尺寸被调整的编号列表，1 起)。
    """
    if not tensors:
        return torch.zeros(0), []
    base = tensors[0]
    _, base_h, base_w, _ = base.shape
    aligned = [base]
    adjusted = []
    for position, tensor in enumerate(tensors[1:], start=2):
        _, h, w, _ = tensor.shape
        if h == base_h and w == base_w:
            aligned.append(tensor)
            continue
        scale = min(base_w / w, base_h / h)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        resized = torch.nn.functional.interpolate(
            tensor.permute(0, 3, 1, 2), size=(new_h, new_w), mode="bilinear", align_corners=False
        ).permute(0, 2, 3, 1)
        canvas = torch.zeros((1, base_h, base_w, 3), dtype=tensor.dtype)
        top = (base_h - new_h) // 2
        left = (base_w - new_w) // 2
        canvas[:, top : top + new_h, left : left + new_w, :] = resized
        aligned.append(canvas)
        adjusted.append(position)
    return torch.cat(aligned, dim=0), adjusted


class GenerateImageByAPI(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_GenerateImageByAPI",
            display_name="API 图像生成",
            category="MediaToolkit/图像",
            description=(
                "在一个节点中直填中转地址、密钥与模型，用一组参考图并发生成多张候选图。"
                "生成张数同时决定并发请求数量（1～16），每个请求都携带完整的参考图组与相同提示词。"
                "参考图按端口编号与批内次序展开（上限 14 张），不同尺寸直接连接，不裁切不拼接。"
                "四种接口协议：Gemini 原生（默认，API易预设）、OpenAI Images（通用/GPT Image 2）、"
                "Chat Completions、RunningHub。部分成功时保留成图，状态口报告目标、已发、成功、失败与费用风险。"
                "前端扩展会遮罩并加密直填密钥。上游连线、外部 API 明文输入和旧文件可能保留原文。"
                "分享前移除密钥并检查图片元数据，密文在同一宿主进程内仍可使用。"
                "节点不跟随 HTTP 重定向，下载成图不发送鉴权头。失败的请求可能已计费；"
                "断线时远端可能已计费。线上效果与真实服务行为待用户手动验收。"
            ),
            search_aliases=["Relay Image Generator", "APIYi"],
            is_input_list=True,
            inputs=[
                io.Autogrow.Input(
                    "images",
                    io.Autogrow.TemplateNames(
                        io.Image.Input("image", tooltip="参考图端口；可接单图或批次，逐帧参与每次生成。"),
                        [f"image_{i}" for i in range(1, protocols.REFERENCE_MAX + 1)],
                        min=0,
                    ),
                    display_name="参考图",
                    optional=True,
                    tooltip=(
                        "可选参考图组：按端口编号与批内次序展开，共同用于每一次生成；"
                        "合计上限 14 张，保留重复引用与各自比例。留空即为文生图。"
                    ),
                ),
                io.String.Input(
                    "prompt",
                    display_name="提示词",
                    default="",
                    multiline=True,
                    tooltip="多行文本，可直填或连接单个 STRING。保留内部换行，去除首尾空白后不能为空。图 1、图 2 按参考图展开次序理解。",
                ),
                io.DynamicCombo.Input(
                    "api_format",
                    options=[
                        io.DynamicCombo.Option(
                            "v1beta/models",
                            [
                                io.Combo.Input(
                                    "response_modalities",
                                    options=list(protocols.RESPONSE_MODALITIES),
                                    default="IMAGE",
                                    display_name="返回内容",
                                    tooltip="IMAGE 只取成图；IMAGE+TEXT 额外取模型回复，两种模式均要求有成图。",
                                ),
                                io.Combo.Input(
                                    "thinking_level",
                                    options=list(protocols.THINKING_LEVELS),
                                    default="medium",
                                    display_name="思考强度",
                                    tooltip="Gemini 2.1 思考档位：minimal/medium/high 对应低、中、高。",
                                ),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "v1/images",
                            [
                                io.DynamicCombo.Input(
                                    "request_format",
                                    options=[
                                        io.DynamicCombo.Option("通用", []),
                                        io.DynamicCombo.Option(
                                            "GPT Image 2",
                                            [
                                                io.Combo.Input(
                                                    "quality",
                                                    options=list(protocols.GPT_IMAGE2_QUALITIES),
                                                    default="medium",
                                                    display_name="质量",
                                                    tooltip="GPT Image 2 质量：low/medium/high/auto，默认 medium。",
                                                ),
                                                io.Combo.Input(
                                                    "moderation",
                                                    options=list(protocols.GPT_IMAGE2_MODERATIONS),
                                                    default="auto",
                                                    display_name="审核",
                                                    tooltip="GPT Image 2 审核：auto/low，默认 auto。",
                                                ),
                                            ],
                                        ),
                                    ],
                                    display_name="请求格式",
                                    tooltip="通用格式或 GPT Image 2 专用格式；决定尺寸、质量与审核字段。",
                                ),
                            ],
                        ),
                        io.DynamicCombo.Option("v1/chat/completions", []),
                        io.DynamicCombo.Option(
                            "runninghub-/openapi/v2",
                            [
                                io.Combo.Input(
                                    "quality",
                                    options=list(protocols.RUNNINGHUB_QUALITIES),
                                    default="medium",
                                    display_name="画质",
                                    tooltip="RunningHub 生成画质：medium/high。",
                                ),
                            ],
                        ),
                    ],
                    display_name="接口协议",
                    tooltip=(
                        "按所选协议构造请求与解析响应：Gemini 原生（默认 API易路径）、"
                        "OpenAI Images（generations/edits）、Chat Completions、RunningHub（先上传后异步任务）。"
                        "切换协议只显示适用字段，不自动发送请求。"
                    ),
                    extra_dict={
                        # 前端联动元数据（IMG-08）：由同一份能力表生成，JS 不维护第二套表。
                        # 结构：{协议: {request_format: {ratios, active_fields}}}；非 Images 协议只有 "" 键。
                        "mediatoolkit": {
                            "aspect_ratios_key": "aspect_ratio",
                            "branches": protocols.frontend_branches(),
                        },
                    },
                ),
                io.String.Input(
                    "api_key",
                    display_name="API Key",
                    default="",
                    multiline=False,
                    tooltip=(
                        "默认 API易 Gemini 可留空使用环境变量 APIYI_API_KEY，自定义地址不继承。"
                        "直填原始密钥（无需 Bearer 前缀，最多 318 字节），请先核对 Base URL。"
                        "在 localhost 或 HTTPS 下启用本包前端扩展后，普通工作流只保存遮罩，执行时密文绑定首次提交的地址。"
                        "重新打开工作流、重启宿主或更换地址后请重新填写。未启用扩展时明文可能随工作流或图片元数据保存。"
                    ),
                ),
                io.String.Input(
                    "base_url",
                    display_name="Base URL",
                    default=DEFAULT_BASE_URL,
                    multiline=False,
                    tooltip=(
                        "服务根地址，仅 HTTPS，允许末尾斜杠；Gemini 另接受以 /v1beta 结尾的地址。"
                        "拒绝查询串、片段、凭据与完整请求地址。默认 API易：https://api.apiyi.com"
                    ),
                ),
                io.String.Input(
                    "model",
                    display_name="模型名",
                    default=DEFAULT_MODEL,
                    multiline=False,
                    tooltip=(
                        "服务商模型 ID，可自由输入；不回退默认模型。默认预设 gemini-nano-banana-2.1"
                        "（API易 Gemini 2.1）。作为 URL 路径段时拒绝路径分隔符。"
                    ),
                ),
                io.Int.Input(
                    "image_count",
                    display_name="生成张数",
                    default=1,
                    min=protocols.IMAGE_COUNT_MIN,
                    max=protocols.IMAGE_COUNT_MAX,
                    step=1,
                    tooltip=(
                        "本次希望得到的成图总数（1～16），同时决定并发请求数量：选 N 张即同时发起"
                        " N 个生成请求，每个请求都带齐全部参考图。默认预设每张单独请求，"
                        "大批量 4K 会显著增加内存与费用。"
                    ),
                ),
                io.Combo.Input(
                    "aspect_ratio",
                    options=list(protocols.ALL_RATIOS),
                    default="1:1",
                    display_name="画面比例",
                    tooltip=(
                        "成图比例；auto 让模型选择。可选项是五种请求分支比例的并集：Gemini 含 1:4、1:8 等极端比例，"
                        "GPT Image 2 含 1:3、3:1，其余分支为通用比例；切换协议后若当前值不适用会提示重新选择。"
                        "仅约束成图，不裁切或缩放参考图。"
                    ),
                ),
                io.Combo.Input(
                    "resolution",
                    options=list(protocols.RESOLUTIONS),
                    default="2K",
                    display_name="分辨率",
                    tooltip="成图分辨率档位（1K/2K/4K）；其他协议按实际尺寸能力发送。",
                ),
                io.Int.Input(
                    "timeout_seconds",
                    display_name="单次超时",
                    default=TIMEOUT_DEFAULT,
                    min=TIMEOUT_MIN,
                    max=TIMEOUT_MAX,
                    step=1,
                    tooltip="每个请求从实际发出时起单独计时（60～1200 秒）；超时记为该项失败，不重试。",
                ),
                io.Boolean.Input(
                    "google_search",
                    display_name="Google 搜索",
                    default=False,
                    label_on="开启",
                    label_off="关闭",
                    tooltip="开启后 Gemini 请求携带 googleSearch 工具；可能单独计费。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    "images",
                    display_name="图像批次",
                    tooltip="成功图按原请求编号升序组成的 CPU float32 RGB 张量 [B,H,W,3]，值域 0–1；B 为成功数。",
                ),
                io.String.Output(
                    "response",
                    display_name="模型回复",
                    tooltip="成功请求的模型正文：单张直接输出，多张按编号标注；纯图或无正文为空串。",
                ),
                io.String.Output(
                    "status",
                    display_name="执行状态",
                    tooltip="目标、已发、成功、失败数量与失败编号原因、尺寸调整与费用风险；全部失败时抛中文错误。",
                ),
            ],
        )

    @classmethod
    def execute(
        cls,
        prompt,
        api_format,
        api_key,
        base_url,
        model,
        image_count,
        aspect_ratio,
        resolution,
        timeout_seconds,
        google_search,
        images=None,
    ):
        """宿主整批调用一次。动态控件按字典嵌套，仅叶子值带列表包装。"""
        prompt = cls._unwrap_scalar(prompt, "提示词", str)
        protocol_field = next(field for field in cls.define_schema().inputs if field.id == "api_format")
        selection = cls._protocol_options(protocol_field, api_format)
        api_key = cls._unwrap_scalar(api_key, "API Key", str)
        base_url = cls._unwrap_scalar(base_url, "Base URL", str)
        model = cls._unwrap_scalar(model, "模型名", str)
        image_count = cls._unwrap_scalar(image_count, "生成张数", int)
        aspect_ratio = cls._unwrap_scalar(aspect_ratio, "画面比例", str)
        resolution = cls._unwrap_scalar(resolution, "分辨率", str)
        timeout_seconds = cls._unwrap_scalar(timeout_seconds, "单次超时", int)
        google_search = cls._unwrap_scalar(google_search, "Google 搜索", bool)

        config = _validate_config(
            selection, api_key, base_url, model, prompt, image_count, aspect_ratio,
            resolution, google_search, timeout_seconds,
        )
        validate_parameters(cls, locals())
        transport = cls._transport()
        control = BatchControl(transport)
        references = protocols.collect_reference_images(images)
        # IMG-10：整批先校验和备料（编码一次 / RunningHub 逐位置上传一次），成功后才并发创建。
        # 准备阶段任何失败都是"已发 0、整批未提交"，不降级、不重传。
        try:
            control.check_cancel()
            prepared = protocols.prepare_batch_media(control, config, references)
            control.check_cancel()
        except protocols.PreparationError as error:
            raise ValueError(f"参考图准备失败，已发 0，整批未提交：{error}") from error
        except BatchStopped:
            control.re_raise_interrupt()
            raise
        image_tensors, response_texts, item_statuses, sent_records = cls._run_concurrent(control, config, prepared)
        return cls._assemble_outputs(config, image_count, image_tensors, response_texts, item_statuses, sent_records)

    # ── 接缝（测试可覆盖） ────────────────────────────────────────────

    @classmethod
    def _transport(cls):
        from ...core.api_http import default_transport

        return default_transport()

    @staticmethod
    def _executing_node_id():
        """当前执行上下文的节点 ID；工作线程不继承 contextvars，须在协调线程取得后传入。"""
        try:
            from comfy_execution.utils import get_executing_context

            context = get_executing_context()
            return context.node_id if context is not None else None
        except (ImportError, RuntimeError):
            return None

    @classmethod
    def _progress(cls, done, total, node_id=None):
        """逐项进度（IMG-12）：经固定 SDK 的进度注册表更新一次；节点 ID 为执行上下文的当前节点。

        宿主无执行上下文（离线直调）时回退到节点类 ID。进度不可用只是可观察性损失，
        不影响生成结果。中断后不再更新（worker 侧已判断）。
        """
        try:
            from comfy_execution.progress import get_progress_state

            get_progress_state().update_progress(node_id or cls._executing_node_id() or "MediaToolkit_GenerateImageByAPI", done, total)
        except Exception:  # noqa: BLE001 - 进度只是可观察性，不能影响生成结果
            logger.debug("进度更新不可用。", exc_info=True)

    # ── is_input_list 解包 ────────────────────────────────────────────

    @classmethod
    def _protocol_options(cls, field, values):
        """DynamicCombo 的同名键保存选择值，其余键仅解析当前分支；非活动分支的残留键忽略。"""
        if not isinstance(values, dict):
            _reject(f"{field.display_name}缺少动态选项，请重新选择")
        selected = cls._unwrap_scalar(values.get(field.id), field.display_name, str)
        option = next((item for item in field.options if item.key == selected), None)
        if option is None:
            _reject(f"{field.display_name}必须从已声明选项中选择")
        result = {field.id: selected}
        for child in option.inputs:
            value = values.get(child.id)
            if isinstance(child, io.DynamicCombo.Input):
                result.update(cls._protocol_options(child, value))
            else:
                choice = cls._unwrap_scalar(value, child.display_name, str)
                if choice not in child.options:
                    _reject(f"{child.display_name}必须从已声明选项中选择")
                result[child.id] = choice
        return result

    @staticmethod
    def _unwrap_scalar(value, label, expected_type):
        """解包宿主 list 包装；多值标量报错（不得静默取首项）。"""
        if isinstance(value, list):
            if len(value) == 1:
                value = value[0]
            elif len(value) == 0:
                _reject(f"{label}收到空列表，请提供一个值")
            else:
                _reject(f"{label}收到多个值（{len(value)} 个）；标量参数只能有一个值，请检查连线是否误接列表")
        if expected_type is int:
            if isinstance(value, bool) or not isinstance(value, int):
                _reject(f"{label}必须是整数")
            return value
        if expected_type is bool:
            if not isinstance(value, bool):
                _reject(f"{label}必须是布尔值")
            return value
        if not isinstance(value, expected_type):
            _reject(f"{label}必须是文本")
        return value

    # ── 并发执行（IMG-04：一次启动 N 个请求，不补发） ───────────────────

    @classmethod
    def _run_concurrent(cls, control, config, prepared):
        """并发 N 个生成请求，收集 (tensor, text, status) 结果（IMG-04/11/12）。

        线程同时启动全部请求；传输屏障放行前可观察到全部 N 个提交。每项失败独立记录，
        不补发、不重试。宿主中断只抛一次：由 BatchControl 记录第一个中断并向全部工作单元
        广播停止信号，最后向宿主重新抛出原中断，不返回部分结果。
        """
        count = config["image_count"]
        results = [None] * count
        errors = [None] * count
        threads = []
        lock = threading.Lock()
        completed = 0
        node_id = cls._executing_node_id()

        def worker(slot):
            nonlocal completed
            try:
                control.enter_slot(slot)
                results[slot] = protocols.execute_generation(control, config, prepared)
            except BaseException as error:  # noqa: BLE001 - 每项失败独立记录；中断由 control 统一保存
                # 宿主中断直接继承 BaseException：任一线程首次捕获即广播停止，其余编号不再提交。
                # 普通 Exception（单项失败）不停止其他编号（IMG-11）。
                errors[slot] = error
                if not isinstance(error, Exception):
                    control.record_interrupt(error)
            finally:
                with lock:
                    completed += 1
                    done = completed
                if not control.interrupted:
                    cls._progress(done, count, node_id)

        for slot in range(count):
            thread = threading.Thread(target=worker, args=(slot,), daemon=True)
            threads.append(thread)
        for thread in threads:
            thread.start()
        for thread in threads:
            while thread.is_alive():
                # 协调者轮询宿主中断：工作线程可能阻塞在远端响应上，无法自行检查。
                # 任一线程触发停止后全部等待立即结束（中断后整批退出有界，不逐线程累加）。
                thread.join(timeout=0.05)
                try:
                    control.check_cancel()
                except BatchStopped:
                    pass
                if control.interrupted:
                    break
            if control.interrupted:
                break
        control.re_raise_interrupt()
        # 中断后不等待在途线程：迟到结果只写入本地槽位，不再触发新操作。

        item_statuses = []
        image_tensors = []
        response_texts = []
        sent_records = control.sent_slots()
        for slot in range(count):
            number = slot + 1
            if errors[slot] is not None:
                item_statuses.append((number, False, _describe_failure(errors[slot], slot in sent_records)))
                continue
            if results[slot] is None:
                item_statuses.append((number, False, "未发出：批次已停止"))
                continue
            tensor, text = results[slot]
            image_tensors.append(tensor)
            response_texts.append(text)
            item_statuses.append((number, True, ""))
        return image_tensors, response_texts, item_statuses, sent_records

    # ── 输出组批（IMG-05） ────────────────────────────────────────────

    @classmethod
    def _assemble_outputs(cls, config, target_count, image_tensors, response_texts, item_statuses, sent_records=None):
        succeeded = [n for n, ok, _ in item_statuses if ok]
        failed = [(n, reason) for n, ok, reason in item_statuses if not ok]
        # 已发由传输边界的结构化记录计算（IMG-12）：文本前缀只用于展示，不参与计数。
        sent = sum(1 for n in (number for number, _, _ in item_statuses) if (n - 1) in (sent_records or {}))
        if sent_records is None:
            sent = sum(1 for _, ok, reason in item_statuses if ok or not reason.startswith("未发出"))
        if not succeeded:
            summary = "；".join(f"第 {n} 张：{reason}" for n, reason in failed)
            billing = "已发的请求可能已计费；" if sent else ""
            raise RuntimeError(
                f"API 图像生成全部失败：目标 {target_count}，已发 {sent}，成功 0。{billing}{summary}"
            )
        batch, adjusted_positions = align_images_to_base(image_tensors)
        # 尺寸调整位置（成功列表内序号）映射回原始编号。
        adjusted = [succeeded[position - 1] for position in adjusted_positions]
        status_text = _format_status(config, target_count, item_statuses, succeeded, adjusted, sent_records)
        response_text = _format_responses(response_texts, succeeded)
        return io.NodeOutput(batch, response_text, status_text)


def _format_responses(texts, numbers):
    """多张时按编号标注成功项正文；单张直接输出；纯图或无正文返回空串。"""
    if len(numbers) == 1:
        return texts[0] or ""
    parts = []
    for text, number in zip(texts, numbers):
        if text:
            parts.append(f"[{number}] {text}")
    return "\n".join(parts)


def _describe_failure(error, sent):
    """按阶段与是否已发转译单项失败（IMG-12/15）：不回显异常原文，只给受控原因。

    只有协议层与传输层明确构造的受控文本（ProtocolError/TransportError）和本节点预检的
    ValueError 允许原文进入状态；其余异常（包括第三方库与 opener 抛出的任意异常）只公开
    类型名。已发项的失败一律附"远端结果未知，可能已计费"；未发项以"请求未发出"开头
    供状态统计识别。
    """
    if isinstance(error, (KeyboardInterrupt, InterruptedError)):
        raise error  # 宿主中断继续向上传播
    if isinstance(error, BatchStopped):
        return "未发出：批次已停止"
    if isinstance(error, (protocols.ProtocolError, TransportError, ValueError)):
        reason = str(error)
    else:
        reason = type(error).__name__
    if not sent:
        return f"请求未发出：{reason}"
    hint = "远端结果未知，可能已计费"
    if hint in reason:
        return reason
    if isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower():
        return f"请求超时，{hint}（{reason}）"
    return f"{reason.rstrip('。；')}；{hint}"


def _format_status(config, target_count, item_statuses, succeeded, adjusted, sent_records=None):
    failed = [(n, reason) for n, ok, reason in item_statuses if not ok]
    sent = sum(1 for n in (number for number, _, _ in item_statuses) if (n - 1) in (sent_records or {}))
    if sent_records is None:
        sent = sum(1 for _, ok, reason in item_statuses if ok or not reason.startswith("未发出"))
    lines = [
        f"目标 {target_count}，已发 {sent}，成功 {len(succeeded)}，失败 {len(failed)}。",
        f"成功编号：{'、'.join(str(n) for n in succeeded)}。",
    ]
    for number, reason in failed:
        lines.append(f"第 {number} 张失败：{reason}")
    if adjusted:
        lines.append(
            f"尺寸基准为编号 {succeeded[0]}（成功组中最小编号）；第 {'、'.join(str(n) for n in adjusted)} 张"
            "尺寸不同，已等比缩放并居中补黑边。"
        )
    if any(not reason.startswith("未发出") for _, reason in failed):
        lines.append("已发的请求可能已计费；节点不会自动补发或重试。")
    if config["api_format"] == "v1beta/models" and config["google_search"]:
        lines.append("本次开启 Google 搜索工具，可能产生额外费用。")
    return "\n".join(lines)
