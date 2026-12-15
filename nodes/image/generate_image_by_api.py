"""API 图像生成节点（MediaToolkit_GenerateImageByAPI）。

并发编排与输出组批按 add-api-image-generation 设计 §2.2/§3.3 实现：
生成张数 N 即并发请求数，素材一组供 N 个请求复用；成功图按原请求编号
升序组批，以编号最小的成功图为尺寸基准等比缩放居中补黑边。
D1 未决（设计 §2.2）：保留宿主普通缓存，不设 fingerprint_inputs、
不设 not_idempotent。
"""

import logging
import threading

import torch
from comfy_api.latest import io

from ...core import api_protocols as protocols
from ...core.api_http import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    GEMINI_REQUEST_MAX_BYTES,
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
    api_format,
    api_key,
    base_url,
    model,
    prompt,
    image_count,
    aspect_ratio,
    resolution,
    thinking_level,
    response_modalities,
    google_search,
    timeout_seconds,
    request_format,
    quality,
    moderation,
):
    """控件级预检（IMG-01）：全部在网络调用前完成，错误指向具体控件。"""
    if api_format not in protocols.API_FORMATS:
        _reject("接口协议必须从已声明选项中选择")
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
    if response_modalities not in protocols.RESPONSE_MODALITIES:
        _reject("返回内容必须从已声明选项中选择")
    if thinking_level not in protocols.THINKING_LEVELS:
        _reject("思考强度必须从已声明选项中选择")
    if resolution not in protocols.RESOLUTIONS:
        _reject("分辨率必须从已声明选项中选择")
    if request_format not in ("通用", "GPT Image 2"):
        _reject("请求格式必须从已声明选项中选择")
    if quality not in protocols.GPT_IMAGE2_QUALITIES:
        _reject("质量必须从已声明选项中选择")
    if moderation not in protocols.GPT_IMAGE2_MODERATIONS:
        _reject("审核必须从已声明选项中选择")
    protocol_ratios = {
        "v1beta/models": protocols.GEMINI_RATIOS,
        "v1/images": (
            protocols.GPT_IMAGE2_RATIOS if request_format == "GPT Image 2" else protocols.IMAGES_GENERIC_RATIOS
        ),
        "v1/chat/completions": protocols.IMAGES_GENERIC_RATIOS,
        "runninghub-/openapi/v2": protocols.IMAGES_GENERIC_RATIOS,
    }[api_format]
    if aspect_ratio not in protocol_ratios:
        _reject("画面比例必须从当前协议支持的选项中选择")
    clean_base_url = validate_base_url(base_url, api_format)
    clean_model = validate_model_id(model)
    clean_key = resolve_api_key(api_key, api_format, clean_base_url)
    return {
        "api_format": api_format,
        "api_key": clean_key,
        "base_url": clean_base_url,
        "model": clean_model,
        "prompt": prompt.strip(),
        "image_count": image_count,
        "aspect_ratio": aspect_ratio,
        "resolution": resolution,
        "thinking_level": thinking_level,
        "response_modalities": response_modalities,
        "google_search": google_search,
        "timeout_seconds": timeout_seconds,
        "request_format": request_format,
        "quality": quality,
        "moderation": moderation,
    }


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
                "直接填入的 Key 会随工作流或图片元数据保存：分享前请移除密钥并检查图片元数据。"
                "默认 API易 Gemini 配置留空 Key 时可使用环境变量 APIYI_API_KEY。"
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
                    tooltip="必填；图 1、图 2 按展开后的次序理解。去除首尾空白后不能为空。",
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
                ),
                io.String.Input(
                    "api_key",
                    display_name="API Key",
                    default="",
                    multiline=False,
                    tooltip=(
                        "直填原始密钥（无需 Bearer 前缀）；直填值可能随工作流或图片元数据保存，"
                        "分享前移除密钥并检查图片元数据。仅默认 API易地址 + Gemini 协议 + 本栏留空时"
                        "回退环境变量 APIYI_API_KEY；自定义地址不继承环境密钥。"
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
                    options=list(protocols.GEMINI_RATIOS),
                    default="1:1",
                    display_name="画面比例",
                    tooltip="成图比例；auto 让模型选择。仅约束成图，不裁切或缩放参考图。",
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
        response_modalities="IMAGE",
        thinking_level="medium",
        request_format="通用",
        quality="medium",
        moderation="auto",
    ):
        """is_input_list 节点：widget 标量以 [值] 包装到达，先解包再校验（node-package 规格）。

        宿主对 is_input_list 节点整批单次执行；本方法一次调度完成全部 N 个并发生成。
        """
        prompt = cls._unwrap_scalar(prompt, "提示词", str)
        api_format = cls._unwrap_scalar(api_format, "接口协议", str)
        api_key = cls._unwrap_scalar(api_key, "API Key", str)
        base_url = cls._unwrap_scalar(base_url, "Base URL", str)
        model = cls._unwrap_scalar(model, "模型名", str)
        image_count = cls._unwrap_scalar(image_count, "生成张数", int)
        aspect_ratio = cls._unwrap_scalar(aspect_ratio, "画面比例", str)
        resolution = cls._unwrap_scalar(resolution, "分辨率", str)
        timeout_seconds = cls._unwrap_scalar(timeout_seconds, "单次超时", int)
        google_search = cls._unwrap_scalar(google_search, "Google 搜索", bool)
        response_modalities = cls._unwrap_scalar(response_modalities, "返回内容", str)
        thinking_level = cls._unwrap_scalar(thinking_level, "思考强度", str)
        request_format = cls._unwrap_scalar(request_format, "请求格式", str)
        quality = cls._unwrap_scalar(quality, "画质", str)
        moderation = cls._unwrap_scalar(moderation, "审核", str)

        config = _validate_config(
            api_format, api_key, base_url, model, prompt, image_count, aspect_ratio,
            resolution, thinking_level, response_modalities, google_search,
            timeout_seconds, request_format, quality, moderation,
        )
        validate_parameters(cls, locals())
        references = protocols.collect_reference_images(images)
        # Gemini 图片预算（设计 §3.2）：压缩后合计超 6 MB 停止提交。
        if config["api_format"] == "v1beta/models" and references:
            encoded = []
            total = 0
            for reference in references:
                data = protocols.compress_png(reference.pixels, f"参考图 {reference.index}")
                total += len(data)
                encoded.append(data)
            if total > GEMINI_REQUEST_MAX_BYTES:
                _reject(
                    f"参考图压缩后合计 {total} 字节，超过 Gemini 单请求 6 MB 预算；"
                    "请减少参考图或降低素材分辨率"
                )
            references = tuple(
                protocols.ReferenceImage(r.index, r.pixels, encoded=data)
                for r, data in zip(references, encoded)
            )
        prepared = protocols.PreparedRequest(config["prompt"], references, config["image_count"])

        transport = cls._transport()
        image_tensors, response_texts, item_statuses = cls._run_concurrent(transport, config, prepared)
        return cls._assemble_outputs(config, image_count, image_tensors, response_texts, item_statuses)

    # ── 接缝（测试可覆盖） ────────────────────────────────────────────

    @classmethod
    def _transport(cls):
        from ...core.api_http import default_transport

        return default_transport()

    # ── is_input_list 解包 ────────────────────────────────────────────

    @staticmethod
    def _unwrap_scalar(value, label, expected_type):
        """解包宿主 list 包装；多值标量报错（不得静默取首项）。"""
        if isinstance(value, list):
            if len(value) == 1:
                value = value[0]
            elif len(value) == 0:
                return None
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
    def _run_concurrent(cls, transport, config, prepared):
        """并发 N 个生成请求，收集 (tensor, text, status) 结果。

        线程同时启动全部请求；传输屏障放行前可观察到全部 N 个提交（IMG-04 场景）。
        每项失败独立记录，不补发、不重试；宿主中断经 cancel_check 传播。
        """
        count = config["image_count"]
        results = [None] * count
        errors = [None] * count
        threads = []

        def worker(slot):
            try:
                results[slot] = protocols.execute_generation(transport, config, prepared)
            except BaseException as error:  # noqa: BLE001 - 每项失败独立记录，最后统一汇总
                errors[slot] = error

        for slot in range(count):
            thread = threading.Thread(target=worker, args=(slot,), daemon=True)
            threads.append(thread)
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        transport.cancel_check()

        item_statuses = []
        image_tensors = []
        response_texts = []
        for slot in range(count):
            number = slot + 1
            if errors[slot] is not None:
                item_statuses.append((number, False, _describe_failure(errors[slot])))
                continue
            tensor, text = results[slot]
            image_tensors.append(tensor)
            response_texts.append(text)
            item_statuses.append((number, True, ""))
        return image_tensors, response_texts, item_statuses

    # ── 输出组批（IMG-05） ────────────────────────────────────────────

    @classmethod
    def _assemble_outputs(cls, config, target_count, image_tensors, response_texts, item_statuses):
        succeeded = [n for n, ok, _ in item_statuses if ok]
        failed = [(n, reason) for n, ok, reason in item_statuses if not ok]
        if not succeeded:
            summary = "；".join(f"第 {n} 张：{reason}" for n, reason in failed)
            raise RuntimeError(
                f"API 图像生成全部失败：目标 {target_count}，已发 {target_count}，成功 0。{summary}"
            )
        batch, adjusted = align_images_to_base(image_tensors)
        status_text = _format_status(config, target_count, item_statuses, succeeded, adjusted)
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


def _describe_failure(error):
    name = type(error).__name__
    if isinstance(error, protocols.ProtocolError):
        return str(error)
    if isinstance(error, ValueError):
        return f"请求未发出：{error}"
    if isinstance(error, TimeoutError) or "timeout" in name.lower():
        return "请求超时，可能已计费"
    if isinstance(error, (KeyboardInterrupt, InterruptedError)):
        raise error  # 宿主中断继续向上传播
    return f"{name}：请求失败，可能已计费"


def _format_status(config, target_count, item_statuses, succeeded, adjusted):
    failed = [(n, reason) for n, ok, reason in item_statuses if not ok]
    lines = [
        f"目标 {target_count}，已发 {target_count}，成功 {len(succeeded)}，失败 {len(failed)}。",
        f"成功编号：{'、'.join(str(n) for n in succeeded)}。",
    ]
    for number, reason in failed:
        lines.append(f"第 {number} 张失败：{reason}")
    if adjusted:
        lines.append(
            f"第 {'、'.join(str(n) for n in adjusted)} 张尺寸与基准（编号 1 为成功组中最小编号）不同，"
            "已等比缩放并居中补黑边。"
        )
    if failed:
        lines.append("失败的请求可能已计费；节点不会自动补发或重试。")
    if config["google_search"]:
        lines.append("本次开启 Google 搜索工具，可能产生额外费用。")
    return "\n".join(lines)
