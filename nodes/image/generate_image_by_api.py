"""API 图像生成节点（MediaToolkit_GenerateImageByAPI）。

每张图独立请求，按最大并发数动态补位，整批共享同一组参考图。
成功图按原编号升序逐张输出，保留各自解码后的分辨率与像素。
D1 未决（设计 §2.2）：保留宿主普通缓存，不设 fingerprint_inputs、
不设 not_idempotent。
"""

import logging

from comfy_api.latest import io

from ...core import api_protocols as protocols
from ...core.api_batch import generate_batch
from ...core.api_http import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    resolve_api_key,
    validate_base_url,
    validate_model_id,
)
from ...core.api_media import REFERENCE_PORTS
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
    if not prompt.strip():
        _reject("提示词必填：去除首尾空白后不能为空")
    if not protocols.IMAGE_COUNT_MIN <= image_count <= protocols.IMAGE_COUNT_MAX:
        _reject(f"生成张数必须在 {protocols.IMAGE_COUNT_MIN}～{protocols.IMAGE_COUNT_MAX} 之间")
    if not protocols.IMAGE_COUNT_MIN <= max_concurrency <= protocols.IMAGE_COUNT_MAX:
        _reject(f"最大并发数必须在 {protocols.IMAGE_COUNT_MIN}～{protocols.IMAGE_COUNT_MAX} 之间")
    if not TIMEOUT_MIN <= timeout_seconds <= TIMEOUT_MAX:
        _reject(f"单次超时必须在 {TIMEOUT_MIN}～{TIMEOUT_MAX} 秒之间")
    clean_base_url = validate_base_url(base_url, api_format)
    clean_model = validate_model_id(model, api_format)
    options = capability.get("models", {}).get(clean_model, {})
    ratios = options.get("ratios", capability["ratios"])
    sizes = options.get("resolutions", protocols.RESOLUTIONS)
    if resolution not in sizes:
        _reject(f"当前协议或模型不支持该分辨率，请重新选择（{'、'.join(sizes)}）")
    if aspect_ratio not in ratios:
        _reject(f"当前协议或模型不支持该画面比例，请重新选择（{'、'.join(ratios)}）")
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
                "参考图按端口编号与批内次序展开，不同尺寸直接连接，不裁切不拼接。"
                "四种接口协议：Gemini 原生（默认，API易预设）、OpenAI Images（通用/GPT Image 2）、"
                "Chat Completions、RunningHub。部分成功时保留成图，状态口报告目标、已发、成功、失败与费用风险。"
                "启用前端扩展后，确认的直填密钥只缓存在 ComfyUI 后端进程内存中。普通工作流保留遮罩，API 格式导出为空串。"
                "重启宿主后重新填写。上游连线、未启用扩展的工作流和旧文件可能保留原文，分享前请检查。"
                "节点不跟随 HTTP 重定向，下载成图不发送鉴权头。创建被拒绝时不自动重发。"
                "发送后断线或解析失败可能已计费。线上效果与真实服务行为待用户手动验收。"
            ),
            search_aliases=["Relay Image Generator", "APIYi"],
            is_input_list=True,
            inputs=[
                io.Autogrow.Input(
                    "images",
                    io.Autogrow.TemplateNames(
                        io.Image.Input("image", tooltip="参考图端口；可接单图或批次，逐帧参与每次生成。"),
                        [f"image_{i}" for i in range(1, REFERENCE_PORTS + 1)],
                        min=0,
                    ),
                    display_name="参考图",
                    optional=True,
                    tooltip=(
                        "可选参考图组：按端口编号与批内次序展开，共同用于每一次生成；"
                        "16 个端口。gemini-nano-banana-2.1 最多 14 张，GPT Image 2 最多 16 张，其他模型的列表和批次按服务商限制。"
                        "原尺寸 PNG 保留有效透明度和重复图。未接图可文生图，已接图但全部为空时停止提交。"
                    ),
                ),
                io.String.Input(
                    "prompt",
                    display_name="提示词",
                    default="",
                    multiline=True,
                    tooltip="多行文本，可直填或连接单个 STRING。保留原文和首尾空白，不能全为空白。图 1、图 2 按参考图展开次序理解。",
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
                                    default="auto",
                                    display_name="思考强度",
                                    tooltip="auto 跟随模型默认，不发送思考参数。minimal/medium/high 对应低、中、高。",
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
                        "只填原始密钥，无需 Bearer 前缀或网址。粘贴完整密钥可替换旧值，经典弹窗按回车确认。"
                        "启用扩展后，确认时将密钥提交给宿主并显示全遮罩。远程访问请使用可信 HTTPS 连接。"
                        "同一标签页刷新可复用，重启 ComfyUI 或更换服务地址后需重填。主动清空按空值处理。"
                        "导出 API 格式时直填栏为空串，外部调用只需填写 api_key，沿用独立的 base_url。"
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
                        "填写服务商模型 ID，默认 gemini-nano-banana-2.1。Gemini 原生按模型调整比例和分辨率。"
                        "旗舰版 gemini_3_pro 和快速版 gemini_3.1_flash 分别沿用 gemini-3-pro-image 和 "
                        "gemini-3.1-flash-image 的选项，支持正式名和 -preview 版本。请求保留所填 ID，"
                        "不回退默认模型。作为 URL 路径段时拒绝路径分隔符。"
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
                        "大批量 4K 或 8K 会显著增加内存与费用。"
                    ),
                ),
                io.Combo.Input(
                    "aspect_ratio",
                    options=list(protocols.ALL_RATIOS),
                    default="1:1",
                    display_name="画面比例",
                    tooltip=(
                        "成图比例。auto 在 Gemini 与 Images 通用中省略比例，Chat 不追加比例约束，"
                        "RunningHub 省略比例，Chat 固定比例以独立文本段发送，GPT Image 2 的 auto 发送 size=auto。"
                        "Gemini Pro 支持 10 种固定比例，Flash、2.1、3 和未识别的 Gemini 模型另有 1:4、4:1、1:8、8:1。"
                        "GPT Image 2 含 1:3、3:1。切换模型或协议后若当前值不适用会提示重新选择。"
                        "仅约束成图，不裁切或缩放参考图。"
                    ),
                ),
                io.Combo.Input(
                    "resolution",
                    options=list(protocols.ALL_RESOLUTIONS),
                    default="2K",
                    display_name="分辨率",
                    tooltip=(
                        "成图档位为 1K、2K、4K。Gemini 原生仅快速版 Flash 另有 512，"
                        "仅至尊版 gemini-nano-banana-3 另有 8K。优享版 gemini-nano-banana-2.1 最高 4K。"
                        "模型连线时展示全部档位，执行时按实际模型校验。Chat 不使用。"
                        "GPT Image 2 仅固定比例时按档位计算尺寸，auto 各档均发送 size=auto。"
                    ),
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
                        "确认创建返回 HTTP 401、403、404、413 或 429 后立即停止补位，保留在途结果。"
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
        progress_id = cls._executing_node_id()
        result = generate_batch(
            cls._transport(), config, images, node_id, capability,
            progress=lambda done, total: cls._progress(done, total, progress_id),
        )
        return io.NodeOutput(result.images, result.response, result.status)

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
