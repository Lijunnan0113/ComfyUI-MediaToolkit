"""API 图像生成节点（MediaToolkit_GenerateImageByAPI）。

每张图独立请求，按最大并发数动态补位，整批共享同一组参考图。
成功图按原编号升序逐张输出，保留各自解码后的分辨率与像素。
D1 未决（设计 §2.2）：保留宿主普通缓存，不设 fingerprint_inputs、
不设 not_idempotent。
"""

import contextlib
import logging
import threading
from queue import Empty, SimpleQueue

from comfy_api.latest import io

from ...core import api_protocols as protocols
from ...core.api_diagnostics import BatchLog, ImageTrace
from ...core.api_http import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    TransportError,
    resolve_api_key,
    validate_base_url,
    validate_model_id,
)
from ...core.api_protocols import TIMEOUT_DEFAULT, TIMEOUT_MAX, TIMEOUT_MIN

logger = logging.getLogger(__name__)
DEFAULT_MAX_CONCURRENCY = 2


def _reject(reason):
    raise ValueError(reason)


def _validate_config(
    selection,
    capability,
    api_key,
    base_url,
    model,
    prompt,
    image_count,
    aspect_ratio,
    resolution,
    google_search,
    timeout_seconds,
    max_concurrency,
    node_id=None,
):
    """标量类型已在解包时校验，这里检查取值范围、分支约束和连接配置。"""
    api_format = selection["api_format"]
    prompt = prompt.strip()
    if not prompt:
        _reject("提示词必填：去除首尾空白后不能为空")
    if not protocols.IMAGE_COUNT_MIN <= image_count <= protocols.IMAGE_COUNT_MAX:
        _reject(f"生成张数必须在 {protocols.IMAGE_COUNT_MIN}～{protocols.IMAGE_COUNT_MAX} 之间")
    if not protocols.IMAGE_COUNT_MIN <= max_concurrency <= protocols.IMAGE_COUNT_MAX:
        _reject(f"最大并发数必须在 {protocols.IMAGE_COUNT_MIN}～{protocols.IMAGE_COUNT_MAX} 之间")
    if not TIMEOUT_MIN <= timeout_seconds <= TIMEOUT_MAX:
        _reject(f"单次超时必须在 {TIMEOUT_MIN}～{TIMEOUT_MAX} 秒之间")
    if resolution not in protocols.RESOLUTIONS:
        _reject("分辨率必须从已声明选项中选择")
    if aspect_ratio not in capability["ratios"]:
        _reject("画面比例必须从当前协议支持的选项中选择；请重新选择画面比例")
    clean_base_url = validate_base_url(base_url, api_format)
    clean_model = validate_model_id(model, api_format)
    clean_key = resolve_api_key(api_key, api_format, base_url, node_id=node_id)
    return {
        **selection,
        "api_key": clean_key,
        "base_url": clean_base_url,
        "model": clean_model,
        "prompt": prompt,
        "image_count": image_count,
        "max_concurrency": max_concurrency,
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
        self.log = BatchLog()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._interrupt = None  # (exception, slot|None)
        self._sent = {}  # slot -> 阶段标记（目前只有 "generation"）
        self._slot_local = threading.local()

    # ── 协议层使用的传输接口 ──────────────────────────────────────

    def opener(self, request, **kwargs):
        """与停止信号串行判定是否准入，实际网络 I/O 不持锁。"""
        with self._lock:
            if self._stop.is_set():
                raise BatchStopped("批次已停止")
            if getattr(self._slot_local, "generation", False):
                self._sent[self._slot_local.slot] = "generation"
        return self._transport.opener(request, **kwargs)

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


class GenerateImageByAPI(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_GenerateImageByAPI",
            display_name="API 图像生成",
            category="MediaToolkit/图像",
            description=(
                "在一个节点中直填中转地址、密钥与模型，用一组参考图并发生成多张候选图。"
                "生成张数与最大并发数独立设置，每个请求都携带完整的参考图组与相同提示词。"
                "参考图按端口编号与批内次序展开（上限 14 张），不同尺寸直接连接，不裁切不拼接。"
                "四种接口协议：Gemini 原生（默认，API易预设）、OpenAI Images（通用/GPT Image 2）、"
                "Chat Completions、RunningHub。部分成功时保留成图，状态口报告目标、已发、成功、失败与费用风险。"
                "前端扩展以遮罩显示直填密钥，排队时提交完整密钥并按节点 ID 记录在本机 api_key_store.json；重启宿主或重新打开工作流后可恢复，不要求 HTTPS 或 localhost。"
                "上游连线、外部 API 明文输入与旧文件可能保留原文。分享工作流前移除密钥并检查图片元数据。"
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
                        "合计上限 14 张，保留重复引用，按原始宽高编码为 RGB PNG，不自动缩小。"
                        "大图会增加传输量和内存占用。留空或空批次/空列表端口视为无参考图。"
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
                        "直填原始密钥（无需 Bearer 前缀），请先核对 Base URL。"
                        "启用本包前端扩展后，界面与普通工作流只保存遮罩，排队时提交完整密钥并按节点 ID 与 Base URL 记录在节点目录 api_key_store.json（权限 0600，勿分享）；"
                        "重新打开工作流或重启宿主后可恢复；更换服务地址后需重新填写。直接粘贴完整密钥可替换旧值（经典画布弹窗内按回车确认）。"
                        "未启用扩展时明文可能随工作流或图片元数据保存。"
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
                        "本次生成的目标张数（1～16）。每张单独请求并携带全部参考图，失败不补发。"
                        "大批量 4K 会显著增加内存与费用。"
                    ),
                ),
                io.Combo.Input(
                    "aspect_ratio",
                    options=list(protocols.ALL_RATIOS),
                    default="1:1",
                    display_name="画面比例",
                    tooltip=(
                        "成图比例。auto 在 Gemini 与 Images 通用中省略比例，Chat 不追加比例约束，"
                        "RunningHub 实际发送 1:1，GPT Image 2 发送 size=auto。可选项是五种请求分支比例的并集：Gemini 含 1:4、1:8 等极端比例，"
                        "GPT Image 2 含 1:3、3:1，其余分支为通用比例；切换协议后若当前值不适用会提示重新选择。"
                        "仅约束成图，不裁切或缩放参考图。"
                    ),
                ),
                io.Combo.Input(
                    "resolution",
                    options=list(protocols.RESOLUTIONS),
                    default="2K",
                    display_name="分辨率",
                    tooltip="成图分辨率档位（1K/2K/4K）。Chat 不使用。GPT Image 2 仅固定比例时按档位计算尺寸，auto 各档均发送 size=auto。",
                ),
                io.Int.Input(
                    "timeout_seconds",
                    display_name="单次超时",
                    default=TIMEOUT_DEFAULT,
                    min=TIMEOUT_MIN,
                    max=TIMEOUT_MAX,
                    step=1,
                    tooltip=(
                        "生成请求的网络超时（60～1200 秒），不含排队，不是整批或端到端时限。"
                        "RunningHub 上传 60 秒，轮询总预算 600 秒，单次查询最多 30 秒且不超过剩余预算。"
                        "成图下载 120 秒。生成超时不重试。"
                    ),
                ),
                io.Boolean.Input(
                    "google_search",
                    display_name="Google 搜索",
                    default=False,
                    label_on="开启",
                    label_off="关闭",
                    tooltip="开启后 Gemini 请求携带 googleSearch 工具；可能单独计费。",
                ),
                io.Int.Input(
                    "max_concurrency",
                    display_name="最大并发数",
                    optional=True,
                    default=DEFAULT_MAX_CONCURRENCY,
                    min=protocols.IMAGE_COUNT_MIN,
                    max=protocols.IMAGE_COUNT_MAX,
                    step=1,
                    tooltip=(
                        "本节点单批同时处理的张数上限（1～16，默认 2）。设为 1 时逐张生成。"
                        "每张成功或普通失败后立即补位，查询和下载期间仍占用名额。"
                        "创建遇到 HTTP 401、403、404、413 或 429 时停止补位，保留在途结果。"
                    ),
                ),
            ],
            outputs=[
                io.Image.Output(
                    "images",
                    display_name="图像列表",
                    is_output_list=True,
                    tooltip=(
                        "成功图按原请求编号升序逐张组成的列表，每项为 CPU float32 RGB 张量 [1,H,W,3]，"
                        "值域 0–1。保留每张图解码后的原始分辨率和像素，不缩放、裁切或补边，可按索引取单张。"
                    ),
                ),
                io.String.Output(
                    "response",
                    display_name="模型回复",
                    tooltip="成功请求的模型正文：单张直接输出，多张按编号标注；纯图或无正文为空串。",
                ),
                io.String.Output(
                    "status",
                    display_name="执行状态",
                    tooltip="目标、已发、成功、失败与未提交统计，列出对应编号、原因及费用风险。无成功图时抛中文错误。",
                ),
            ],
            hidden=[io.Hidden.unique_id],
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
        max_concurrency=DEFAULT_MAX_CONCURRENCY,
    ):
        """宿主整批调用一次。动态控件按字典嵌套，仅叶子值带列表包装。"""
        prompt = cls._unwrap_scalar(prompt, "提示词", str)
        protocol_field = next(field for field in cls.define_schema().inputs if field.id == "api_format")
        selection = cls._protocol_options(protocol_field, api_format)
        api_key = cls._unwrap_scalar(api_key, "API Key", str)
        base_url = cls._unwrap_scalar(base_url, "Base URL", str)
        model = cls._unwrap_scalar(model, "模型名", str)
        image_count = cls._unwrap_scalar(image_count, "生成张数", int)
        max_concurrency = cls._unwrap_scalar(max_concurrency, "最大并发数", int)
        aspect_ratio = cls._unwrap_scalar(aspect_ratio, "画面比例", str)
        branch = protocols.branch_key(selection["api_format"], selection.get("request_format", "通用"))
        capability = protocols.PROTOCOL_CAPABILITIES[branch]
        active = capability["active_fields"]
        resolution = cls._unwrap_scalar(resolution, "分辨率", str) if "resolution" in active else "2K"
        timeout_seconds = cls._unwrap_scalar(timeout_seconds, "单次超时", int)
        google_search = cls._unwrap_scalar(google_search, "Google 搜索", bool) if "google_search" in active else False

        node_id = cls._hidden_node_id()
        config = _validate_config(
            selection, capability, api_key, base_url, model, prompt, image_count, aspect_ratio,
            resolution, google_search, timeout_seconds, max_concurrency, node_id=node_id,
        )
        control = BatchControl(cls._transport())
        # IMG-10：整批先校验和备料（编码一次 / RunningHub 逐位置上传一次），成功后才并发创建。
        # 准备阶段任何失败都是"已发 0、整批未提交"，不降级、不重传。
        try:
            control.cancel_check()
            references = protocols.collect_reference_images(images, cancel_check=control.cancel_check)
            control.log.start(config, node_id, len(references), capability)
            media = protocols.prepare_batch_media(control, config, references)
            del references
            control.cancel_check()
            try:
                prepared = protocols.run_stoppable(control, protocols.build_generation_request, config, media)
            except BatchStopped:
                raise
            except Exception:
                logger.warning("%s 构造生成请求失败 | 已发 0，整批未提交", control.log.prefix)
                raise RuntimeError("构造生成请求失败，已发 0，整批未提交，请检查输入。") from None
            del media
            control.cancel_check()
        except protocols.PreparationError as error:
            upload = control.log.preparation.requests.get("upload")
            logger.warning(
                "%s 准备失败 | 已发 0，整批未提交 | %s%s",
                control.log.prefix, upload.describe() + " | " if upload else "", error,
            )
            raise ValueError(f"参考图准备失败，已发 0，整批未提交：{error}") from None
        except BatchStopped:
            control.re_raise_interrupt()
            raise
        results = cls._run_concurrent(control, config, prepared)
        return cls._assemble_outputs(config, image_count, *results, control.log)

    # ── 接缝（测试可覆盖） ────────────────────────────────────────────

    @classmethod
    def _transport(cls):
        from ...core.api_http import default_transport

        return default_transport()

    @classmethod
    def _hidden_node_id(cls):
        hidden = getattr(cls, "hidden", None)
        value = getattr(hidden, "unique_id", None) if hidden is not None else None
        if isinstance(value, str) and value.strip():
            return value.strip()
        return cls._executing_node_id()

    @staticmethod
    def _executing_node_id():
        """在宿主执行上下文中取得当前节点 ID。"""
        try:
            from comfy_execution.utils import get_executing_context

            context = get_executing_context()
            return context.node_id if context is not None else None
        except (ImportError, RuntimeError):
            return None

    @classmethod
    def _progress(cls, done, total, node_id=None):
        """协调线程按完成顺序调用 SDK 进度注册表。"""
        try:
            from comfy_execution.progress import get_progress_state

            get_progress_state().update_progress(
                node_id=node_id or "MediaToolkit_GenerateImageByAPI", value=done, max_value=total
            )
        except Exception:  # noqa: BLE001 - 进度只是可观察性，不能影响生成结果
            logger.debug("进度更新不可用。")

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

    # ── 并发执行（IMG-04：完成一项后补位，不重试） ───────────────────

    @classmethod
    def _run_concurrent(cls, control, config, prepared):
        """协调线程按完成事件释放名额，整个生成、轮询和下载过程共用一个名额。"""
        count = config["image_count"]
        limit = config["max_concurrency"]
        results = [None] * count
        reasons = [""] * count
        finished = SimpleQueue()
        node_id = cls._executing_node_id()

        def worker(slot):
            rejected = False
            try:
                control.enter_slot(slot)
                results[slot] = protocols.execute_generation(control, config, prepared)
            except BaseException as error:
                rejected = isinstance(error, protocols.CreationRejected)
                if not isinstance(error, Exception):
                    control.record_interrupt(error)
                else:
                    reasons[slot] = _describe_failure(error, slot in control.sent_slots())
            finally:
                control.current_trace.complete()
                finished.put((slot, rejected))

        # 等待完成事件而非按编号 join。只有协调线程接触宿主进度注册表。
        try:
            started = done = 0
            dispatch = True
            while done < started or (dispatch and started < count):
                while dispatch and started < count and started - done < limit:
                    control.cancel_check()
                    threading.Thread(target=worker, args=(started,), daemon=True).start()
                    started += 1
                control.cancel_check()
                try:
                    slot, rejected = finished.get(timeout=0.05)
                except Empty:
                    continue
                control.cancel_check()
                if rejected:
                    dispatch = False
                control.log.result(slot, results[slot][0] if results[slot] else None, reasons[slot])
                done += 1
                cls._progress(done, count, node_id)
            for processed in range(started + 1, count + 1):
                control.cancel_check()
                cls._progress(processed, count, node_id)
        except BatchStopped:
            control.re_raise_interrupt()
            raise

        item_statuses = []
        image_tensors = []
        response_texts = []
        sent_records = control.sent_slots()
        for slot in range(started):
            number = slot + 1
            if reasons[slot]:
                item_statuses.append((number, False, reasons[slot]))
                continue
            tensor, text = results[slot]
            image_tensors.append(tensor)
            response_texts.append(text)
            item_statuses.append((number, True, ""))
        return image_tensors, response_texts, item_statuses, sent_records

    # ── 输出逐张列表（IMG-05） ────────────────────────────────────────

    @classmethod
    def _assemble_outputs(cls, config, target_count, image_tensors, response_texts, item_statuses, sent_records, log):
        succeeded = [n for n, ok, _ in item_statuses if ok]
        failed = [(n, reason) for n, ok, reason in item_statuses if not ok]
        skipped = range(len(item_statuses) + 1, target_count + 1)
        # 已发由传输边界的结构化记录计算（IMG-12）：文本前缀只用于展示，不参与计数。
        sent = len(sent_records)
        if not succeeded:
            summary = "；".join(f"第 {n} 张：{reason}" for n, reason in failed)
            billing = "已发的请求可能已计费；" if sent else ""
            log.finish(target_count, sent, failed, skipped)
            raise RuntimeError(
                f"API 图像生成全部失败：目标 {target_count}，已发 {sent}，成功 0，失败 {len(failed)}"
                f"{_skipped_summary(skipped)}。{billing}{summary}"
            )
        status_text = _format_status(config, target_count, failed, succeeded, sent_records, skipped)
        log.finish(target_count, sent, failed, skipped)
        response_text = _format_responses(response_texts, succeeded)
        return io.NodeOutput(image_tensors, response_text, status_text)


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
    """只有本地受控异常可以公开消息。普通异常按是否已送入传输区分。"""
    if isinstance(error, (protocols.ProtocolError, TransportError)):
        reason = str(error)
    else:
        reason = "响应处理失败" if sent else "构造生成请求失败"
    if not sent:
        return f"请求未发出：{reason}"
    hint = "远端结果未知，可能已计费"
    if hint in reason:
        return reason
    return f"{reason.rstrip('。；')}；{hint}"


def _skipped_summary(skipped):
    if not skipped:
        return ""
    return f"，未提交 {len(skipped)}（编号：{'、'.join(map(str, skipped))}，创建被拒绝后停止补位）"


def _format_status(config, target_count, failed, succeeded, sent_records, skipped):
    sent = len(sent_records)
    lines = [
        f"目标 {target_count}，已发 {sent}，成功 {len(succeeded)}，失败 {len(failed)}{_skipped_summary(skipped)}。",
        f"成功编号：{'、'.join(str(n) for n in succeeded)}。",
    ]
    for number, reason in failed:
        lines.append(f"第 {number} 张失败：{reason}")
    if any(number - 1 in sent_records for number, _ in failed):
        lines.append("已发的请求可能已计费；节点不会自动补发或重试。")
    if config["api_format"] == "v1beta/models" and config["google_search"]:
        lines.append("本次开启 Google 搜索工具，可能产生额外费用。")
    return "\n".join(lines)
