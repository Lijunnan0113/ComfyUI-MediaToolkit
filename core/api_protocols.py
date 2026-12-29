"""API 图像生成的协议映射、响应解析与 RunningHub 编排（MediaToolkit 独立实现）。

协议请求/响应构造逻辑按 add-api-image-generation 设计 §2.5/§3 复用并改写自
相邻仓库 ComfyUI-relayapi@aa5173f（MIT License, Copyright (c) 2026
ComfyUI-RelayAPI）。与本仓库差异：
- 参考图逐帧展开（旧 tensor2pil(...)[0] 只留首帧的缺陷不复现）；
- 每个生成请求只取一张终稿（旧实现取第一张图即返回）；
- 传输层经 core.api_http.Transport 注入，离线模拟，不访问网络。
"""

import base64
import binascii
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from urllib.parse import urlsplit

from . import api_http, api_media
from .api_diagnostics import PreparationError, ProtocolError, provider_reason, query_warning
from .api_http import PostBody, TransportError, download_image_bytes, send_post

GEMINI_PRO_RATIOS = (
    "auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
    "9:16", "16:9", "21:9",
)
GEMINI_RATIOS = GEMINI_PRO_RATIOS + ("1:4", "4:1", "1:8", "8:1")
GEMINI_FIXED_RATIOS = tuple(label for label in GEMINI_RATIOS if label != "auto")
# 通用 Images 分支：原仓库基础比例表加 4:5（IMG-02 三图换装用例要求）。
IMAGES_GENERIC_RATIOS = ("auto", "1:1", "2:3", "3:2", "4:3", "3:4", "4:5", "9:16", "16:9", "9:21", "21:9")
GPT_IMAGE2_RATIOS = IMAGES_GENERIC_RATIOS + ("1:3", "3:1")
RESOLUTIONS = ("1K", "2K", "4K")
# 默认 2.1 与未识别的中转 ID 沿用 Gemini 通用选项。别名只匹配能力，不改写请求路径。
FLASH_RESOLUTIONS = ("512", *RESOLUTIONS)
BANANA_3_RESOLUTIONS = (*RESOLUTIONS, "8K")
ALL_RESOLUTIONS = tuple(dict.fromkeys(FLASH_RESOLUTIONS + BANANA_3_RESOLUTIONS))
_PRO_OPTIONS = {"ratios": GEMINI_PRO_RATIOS}
_FLASH_OPTIONS = {"resolutions": FLASH_RESOLUTIONS}
GEMINI_MODEL_OPTIONS = {
    "gemini_3_pro": _PRO_OPTIONS,
    "gemini-3-pro-image": _PRO_OPTIONS,
    "gemini-3-pro-image-preview": _PRO_OPTIONS,
    "gemini_3.1_flash": _FLASH_OPTIONS,
    "gemini-3.1-flash-image": _FLASH_OPTIONS,
    "gemini-3.1-flash-image-preview": _FLASH_OPTIONS,
    "gemini-nano-banana-3": {"resolutions": BANANA_3_RESOLUTIONS},
}
THINKING_LEVELS = ("minimal", "medium", "high", "auto")
RESPONSE_MODALITIES = ("IMAGE", "IMAGE+TEXT")
GPT_IMAGE2_QUALITIES = ("low", "medium", "high", "auto")
GPT_IMAGE2_MODERATIONS = ("auto", "low")
RUNNINGHUB_QUALITIES = ("medium", "high")
IMAGE_COUNT_MIN = 1
IMAGE_COUNT_MAX = 16
TIMEOUT_MIN = 60
TIMEOUT_MAX = 1200
TIMEOUT_DEFAULT = 360

# GPT Image 2 尺寸换算（复用原仓库规则：最大边 ≤ 3840、16 倍数、总像素 ≤ 8294400）。
GPT_IMAGE2_RATIO_VALUES = {
    "1:1": 1 / 1, "3:2": 3 / 2, "2:3": 2 / 3, "4:3": 4 / 3, "3:4": 3 / 4,
    "16:9": 16 / 9, "9:16": 9 / 16, "21:9": 21 / 9, "9:21": 9 / 21,
    "1:3": 1 / 3, "3:1": 3 / 1, "4:5": 4 / 5,
}
GPT_IMAGE2_1K_RATIO_SIZES = {
    "1:1": "1248x1248", "3:2": "1536x1024", "2:3": "1024x1536",
    "4:3": "1440x1072", "3:4": "1072x1440", "16:9": "1744x896",
    "9:16": "896x1744", "21:9": "1904x816", "9:21": "816x1904",
    "1:3": "720x2160", "3:1": "2160x720", "4:5": "896x1120",
}
GPT_IMAGE2_SIZE_TARGET_PIXELS = {"2K": 4194304, "4K": 8294400}
GPT_IMAGE2_MAX_EDGE = 3840
GPT_IMAGE2_MAX_PIXELS = 8294400
# RunningHub 轮询预算（沿用源实现：2 秒起、逐次加 1 秒、最多间隔 6 秒、总计 600 秒）。
RH_POLL_START_INTERVAL = 2
RH_POLL_MAX_INTERVAL = 6
RH_POLL_TOTAL_SECONDS = 600
RH_UPLOAD_TIMEOUT_SECONDS = 60
RH_QUERY_TIMEOUT_SECONDS = 30

# IMG-08：Schema 选项、前端联动和服务端预检共用各分支的画面比例与有效控件。
PROTOCOL_CAPABILITIES = {
    "gemini": {
        "auto_hint": "不发送比例",
        "protocol": "v1beta/models",
        "ratios": GEMINI_RATIOS,
        "models": GEMINI_MODEL_OPTIONS,
        "active_fields": ("aspect_ratio", "resolution", "google_search", "response_modalities", "thinking_level"),
    },
    "images": {
        "auto_hint": "不发送比例",
        "protocol": "v1/images",
        "ratios": IMAGES_GENERIC_RATIOS,
        "active_fields": ("aspect_ratio", "resolution", "request_format"),
    },
    "gpt": {
        "auto_hint": "size=auto，分辨率档位不生效",
        "protocol": "v1/images",
        "ratios": GPT_IMAGE2_RATIOS,
        "active_fields": ("aspect_ratio", "resolution", "request_format", "quality", "moderation"),
    },
    "chat": {
        "auto_hint": "不追加比例约束",
        "protocol": "v1/chat/completions",
        "ratios": IMAGES_GENERIC_RATIOS,
        "active_fields": ("aspect_ratio",),
    },
    "runninghub": {
        "auto_hint": "不发送比例",
        "protocol": "runninghub-/openapi/v2",
        "ratios": IMAGES_GENERIC_RATIOS,
        "active_fields": ("aspect_ratio", "resolution", "quality"),
    },
}
ALL_RATIOS = tuple(dict.fromkeys(ratio for capability in PROTOCOL_CAPABILITIES.values() for ratio in capability["ratios"]))


def match_gemini_aspect_ratio(width: int, height: int) -> str:
    """按宽高比的对数距离匹配，并列时保留协议表顺序。"""

    def distance(label: str) -> Fraction:
        a, b = map(int, label.split(":"))
        x, y = width * b, height * a
        # ln 单调递增，直接比较宽高比相差的倍数可避免浮点误差打破并列。
        return Fraction(max(x, y), min(x, y))

    return min(GEMINI_FIXED_RATIOS, key=distance)


def branch_key(api_format, request_format="通用"):
    """五条请求分支的稳定键：Images 按 request_format 区分通用与 GPT Image 2。"""
    if api_format == "v1/images":
        return "gpt" if request_format == "GPT Image 2" else "images"
    for key, capability in PROTOCOL_CAPABILITIES.items():
        if capability["protocol"] == api_format:
            return key
    raise ValueError(f"不支持的接口协议：{api_format}")


def frontend_branches():
    """前端联动元数据（IMG-08），含协议选项与 Gemini 模型选项。

    Images 协议按 request_format 区分通用 / GPT Image 2；其余协议的分支键为空串。
    """
    branches = {}
    for key, capability in PROTOCOL_CAPABILITIES.items():
        request_format = {"gpt": "GPT Image 2", "images": "通用"}.get(key, "")
        entry = {name: list(capability[name]) for name in ("ratios", "active_fields")}
        entry["auto_hint"] = capability["auto_hint"]
        entry["resolutions"] = list(RESOLUTIONS)
        if "models" in capability:
            entry["models"] = {
                model: {name: list(values) for name, values in options.items()}
                for model, options in capability["models"].items()
            }
        branches.setdefault(capability["protocol"], {})[request_format] = entry
    return branches


@dataclass(frozen=True, repr=False)
class PreparedMedia:
    """构造最终请求体前的临时素材。RunningHub 只需要上传地址，其他协议只需要 PNG。"""

    prompt: str
    encoded: tuple[bytes, ...] = ()
    remote_urls: tuple[str, ...] = ()


class CreationRejected(ProtocolError):
    """同配置创建被明确拒绝，协调线程停止补位，保留在途结果。"""


def prepare_batch_media(control, config, references):
    """IMG-10：按原始次序准备构造正文所需的素材。

    - Gemini / Images / Chat：每张参考图按原尺寸编码为 PNG；
    - RunningHub：每个位置上传一次，按位置保存远端地址；任一失败抛 PreparationError，
      此时还没有任何创建请求发出。
    """
    if config["api_format"] == "runninghub-/openapi/v2":
        uploaded = []
        for reference in references:
            control.cancel_check()
            try:
                uploaded.append(control.run_stoppable(runninghub_upload, control, config, reference))
            except (ProtocolError, TransportError) as error:
                # 受控文本已并入 PreparationError；可见异常链不携带原始异常（IMG-15）。
                raise PreparationError(str(error)) from None
        return PreparedMedia(config["prompt"], remote_urls=tuple(uploaded))

    encoded = []
    for reference in references:
        control.cancel_check()
        encoded.append(api_media.encode_reference(reference))
    return PreparedMedia(config["prompt"], encoded=tuple(encoded))


# ── GPT Image 2 尺寸换算（复用原仓库规则） ─────────────────────────────


def _multiple_of_16_nearest(value):
    return max(16, int(round(value / 16)) * 16)


def gpt_image2_size_from_ratio(ratio_key, size):
    ratio_value = GPT_IMAGE2_RATIO_VALUES.get(ratio_key)
    if not ratio_value:
        return "auto"
    if size == "1K":
        return GPT_IMAGE2_1K_RATIO_SIZES.get(ratio_key, "auto")
    target_pixels = min(
        GPT_IMAGE2_SIZE_TARGET_PIXELS.get(size, GPT_IMAGE2_SIZE_TARGET_PIXELS["2K"]),
        GPT_IMAGE2_MAX_PIXELS,
    )
    width = (target_pixels * ratio_value) ** 0.5
    height = (target_pixels / ratio_value) ** 0.5
    scale = min(GPT_IMAGE2_MAX_EDGE / max(width, height), 1.0)
    if scale < 1.0:
        width *= scale
        height *= scale
    base_w = _multiple_of_16_nearest(width)
    base_h = _multiple_of_16_nearest(height)
    # 当前支持的比例下，向下取整的 16 倍数一定在相邻候选中且不超过预算。
    candidates = []
    for dw in range(-16, 17, 16):
        for dh in range(-16, 17, 16):
            w = base_w + dw
            h = base_h + dh
            if w < 16 or h < 16 or w > GPT_IMAGE2_MAX_EDGE or h > GPT_IMAGE2_MAX_EDGE:
                continue
            area = w * h
            if area > target_pixels:
                continue
            area_gap = (target_pixels - area) / target_pixels
            ratio_gap = abs((w / h) - ratio_value) / ratio_value
            candidates.append((area_gap + ratio_gap, w, h))
    _, w, h = min(candidates)
    return f"{w}x{h}"


# ── 四协议请求构造 ────────────────────────────────────────────────────


def build_gemini_request(config, prepared):
    """Gemini 原生：单 contents 元素，先文本后按序 M 个独立 inlineData 图片段。"""
    parts = [{"text": prepared.prompt}]
    for png in prepared.encoded:
        data = base64.b64encode(png).decode("ascii")
        parts.append({"inlineData": {"mimeType": "image/png", "data": data}})
    generation_config = {
        "responseModalities": (
            ["TEXT", "IMAGE"] if config["response_modalities"] == "IMAGE+TEXT" else ["IMAGE"]
        )
    }
    image_config = {}
    if config["aspect_ratio"] != "auto":
        image_config["aspectRatio"] = config["aspect_ratio"]
    image_config["imageSize"] = config["resolution"]
    generation_config["imageConfig"] = image_config
    if config["thinking_level"] != "auto":
        generation_config["thinkingConfig"] = {"thinkingLevel": config["thinking_level"]}
    payload = {"contents": [{"role": "user", "parts": parts}], "generationConfig": generation_config}
    if config["google_search"]:
        payload["tools"] = [{"googleSearch": {}}]
    return PostBody.json(config["base_url"] + f"/v1beta/models/{config['model']}:generateContent", payload)


def build_images_request(config, prepared):
    """OpenAI Images：无图 generations JSON；有图 edits multipart（image / image[]）。"""
    if prepared.encoded:
        fields = [
            ("model", config["model"]),
            ("prompt", prepared.prompt),
            ("n", "1"),
        ]
        files = []
        if config["request_format"] == "GPT Image 2":
            fields.append(("size", gpt_image2_size_from_ratio(config["aspect_ratio"], config["resolution"])))
            fields.append(("quality", config["quality"]))
            fields.append(("moderation", config["moderation"]))
        else:
            fields.append(("response_format", "url"))
            fields.append(("image_size", config["resolution"]))
            if config["aspect_ratio"] != "auto":
                fields.append(("aspect_ratio", config["aspect_ratio"]))
        field = "image[]" if config["request_format"] == "GPT Image 2" else "image"
        for index, png in enumerate(prepared.encoded, start=1):
            files.append((field, f"image_{index}.png", png, "image/png"))
        return PostBody.multipart(config["base_url"] + "/v1/images/edits", fields, files)
    payload = {"model": config["model"], "prompt": prepared.prompt, "n": 1}
    if config["request_format"] == "GPT Image 2":
        payload["size"] = gpt_image2_size_from_ratio(config["aspect_ratio"], config["resolution"])
        payload["quality"] = config["quality"]
        payload["moderation"] = config["moderation"]
    else:
        payload["response_format"] = "url"
        payload["image_size"] = config["resolution"]
        if config["aspect_ratio"] != "auto":
            payload["aspect_ratio"] = config["aspect_ratio"]
    return PostBody.json(config["base_url"] + "/v1/images/generations", payload)


def build_chat_request(config, prepared):
    """Chat Completions：一条用户消息内先文本后 M 个有序 image_url（比例作为文本约束）。"""
    content = [{"type": "text", "text": prepared.prompt}]
    if config["aspect_ratio"] != "auto":
        content.append({"type": "text", "text": "Aspect ratio: " + config["aspect_ratio"]})
    for png in prepared.encoded:
        data = base64.b64encode(png).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}})
    payload = {
        "model": config["model"],
        "messages": [{"role": "user", "content": content}],
        "modalities": ["text", "image"],
        "stream": False,
        "n": 1,
    }
    return PostBody.json(config["base_url"] + "/v1/chat/completions", payload)


def build_runninghub_submit(config, prepared):
    """RunningHub：带图走 image-to-image 且携带完整 imageUrls；无图走 text-to-image。"""
    payload = {
        "prompt": prepared.prompt,
        "resolution": config["resolution"].lower(),
        "quality": config["quality"],
    }
    if config["aspect_ratio"] != "auto":
        payload["aspectRatio"] = config["aspect_ratio"]
    if prepared.remote_urls:
        payload["imageUrls"] = list(prepared.remote_urls)
        endpoint = f"/openapi/v2/{config['model']}/image-to-image"
    else:
        endpoint = f"/openapi/v2/{config['model']}/text-to-image"
    return PostBody.json(config["base_url"] + endpoint, payload)


def build_generation_request(config, prepared: PreparedMedia) -> PostBody:
    """按批构造一次生成正文，上传和查询另行构造。"""
    fmt = config["api_format"]
    if fmt == "v1beta/models":
        return build_gemini_request(config, prepared)
    if fmt == "v1/images":
        return build_images_request(config, prepared)
    if fmt == "v1/chat/completions":
        return build_chat_request(config, prepared)
    if fmt == "runninghub-/openapi/v2":
        return build_runninghub_submit(config, prepared)
    raise ValueError(f"不支持的接口协议：{fmt}")


# ── RunningHub 上传与轮询 ─────────────────────────────────────────────


def _parse_json(body, label):
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ProtocolError(f"{label}响应不是有效 JSON，未回显正文。") from None
    if not isinstance(parsed, dict):
        # 顶层非对象（数组、标量等）不能再用对象访问并泄漏 AttributeError 原文（IMG-15）。
        raise ProtocolError(f"{label}响应形态不符合预期；已转译为本地错误（不回显正文）。")
    return parsed


def runninghub_upload(control, config, reference):
    """上传单个位置取远端地址；失败抛受控错误（IMG-10：此时不得创建任何生成任务）。"""
    label = f"参考图 {reference.index}"
    data = api_media.encode_reference(reference)
    url = config["base_url"] + "/openapi/v2/media/upload/binary"
    upload = PostBody.multipart(url, [], [("file", "image.png", data, "image/png")])
    status, body = send_post(control, upload, config["api_key"], RH_UPLOAD_TIMEOUT_SECONDS, kind="upload")
    if status != 200:
        reason = provider_reason(body) or "请核对上传配置"
        raise ProtocolError(f"{label}上传失败（HTTP {status}，{reason}）；未创建任何生成任务。")
    parsed = _parse_json(body, f"{label}上传")
    code = parsed.get("code")
    if code not in (0, "0"):
        reason = provider_reason(parsed) or "服务拒绝上传"
        raise ProtocolError(f"{label}上传被拒绝（{reason}）；未创建任何生成任务。")
    data_section = parsed.get("data")
    if not isinstance(data_section, dict):
        raise ProtocolError(f"{label}上传响应形态不符合预期，未创建任何生成任务")
    download_url = data_section.get("download_url") or data_section.get("downloadUrl") or data_section.get("url")
    if not isinstance(download_url, str) or not download_url.strip():
        raise ProtocolError(f"{label}上传响应缺少有效结果地址；未创建任何生成任务。")
    try:
        return api_http.validate_download_url(download_url)
    except ValueError:
        raise ProtocolError(f"{label}上传返回的结果地址不合法；未创建任何生成任务。") from None


def runninghub_poll(control, config, task_id):
    """按源实现预算轮询单 taskId（IMG-11）：等待 2、3、4、5、6、6… 秒，总预算 600 秒。

    休眠前、唤醒后和查询前都检查取消与剩余时间；查询超时取 30 秒与剩余预算的较小值，
    预算不足时不再发起请求。FAILED 终止且不回显 errorMessage；超时不重建任务。
    """
    url = config["base_url"] + "/openapi/v2/query"
    last_failure = ""

    def transient_failure(reason):
        # 网络调用和解析都可能迟于宿主中断返回。仅活动批次保留失败原因并报告等待。
        nonlocal last_failure
        control.cancel_check()
        last_failure = reason
        query_warning(control, reason)

    start = control.clock()
    interval = RH_POLL_START_INTERVAL
    while True:
        control.cancel_check()
        elapsed = control.clock() - start
        remaining = RH_POLL_TOTAL_SECONDS - elapsed
        if remaining <= 0:
            break
        control.sleeper(min(interval, remaining))
        interval = min(interval + 1, RH_POLL_MAX_INTERVAL)
        control.cancel_check()
        remaining = RH_POLL_TOTAL_SECONDS - (control.clock() - start)
        if remaining < 1:
            break
        try:
            status, body = send_post(
                control, PostBody.json(url, {"taskId": task_id}), config["api_key"],
                timeout=min(RH_QUERY_TIMEOUT_SECONDS, int(remaining)), kind="query",
            )
        except TransportError as error:
            transient_failure(str(error))
            continue
        if status in (401, 403):
            reason = provider_reason(body) or ("鉴权失败" if status == 401 else "请核对权限和配额")
            raise ProtocolError(f"RunningHub 查询 HTTP {status}，{reason}。")
        if status != 200:
            transient_failure(f"查询返回 HTTP {status}")
            continue
        try:
            parsed = _parse_json(body, "RunningHub 查询")
        except ProtocolError:
            transient_failure("查询响应无法解析")
            continue
        data_section = parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
        state = str(parsed.get("status") or data_section.get("status") or "").upper()
        if state == "FAILED":
            reason = provider_reason(parsed) or provider_reason(data_section) or "请核对服务商任务记录"
            raise ProtocolError(f"RunningHub 任务失败（服务端报告 FAILED），{reason}。")
        if state in ("SUCCESS", "COMPLETED", "DONE"):
            return parsed
        if state not in ("", "QUEUED", "RUNNING", "PENDING", "PROCESSING", "WAITING", "IN_PROGRESS", "NOT_START", "INIT"):
            raise ProtocolError("RunningHub 返回无法识别的任务状态；任务可能仍在远端执行，请勿重复提交。")
    detail = f"最近一次查询错误：{last_failure}；" if last_failure else ""
    raise ProtocolError(f"RunningHub 查询超时；{detail}任务可能仍在远端执行，请勿重复提交。")


def _image_urls(item, keys):
    for key in keys:
        value = item.get(key)
        if isinstance(value, dict):
            value = value.get("url") or value.get("download_url")
        if isinstance(value, str) and value.strip():
            yield value.strip()


def _runninghub_urls(poll_data):
    keys = ("image_url", "output_url", "download_url", "file_url", "url")
    for container in (poll_data, poll_data.get("data")):
        if not isinstance(container, dict):
            continue
        yield from _image_urls(container, keys)
        output = container.get("output")
        if isinstance(output, dict):
            yield from _image_urls(output, keys)
        for key in ("results", "images"):
            items = container.get(key)
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, str):
                    yield item
                elif isinstance(item, dict):
                    yield from _image_urls(item, keys)


# ── 响应解析：每个生成请求只取一张终稿 ────────────────────────────────


def _clean_base64(value):
    text = value.strip()
    if text[:5].lower() == "data:":
        comma = text.find(",")
        if comma != -1:
            text = text[comma + 1 :]
    text = "".join(text.split())
    return text + "=" * (-len(text) % 4) if "=" not in text else text


def _is_declared_image(inline):
    """inlineData 是否声明为图片：有 mimeType 时按前缀；无 mimeType 时留待内容验证。"""
    mime = inline.get("mimeType") or inline.get("mime_type")
    if isinstance(mime, str) and mime.strip():
        return mime.strip().lower().startswith("image/")
    return True


@dataclass(frozen=True, repr=False)
class ImageSource:
    label: str
    value: str
    text: str = ""
    inline: bool = False


def _gemini_sources(candidates):
    """每个独立候选只取终稿。忽略空元数据，不把思考图或草稿交给下游。"""
    for candidate in candidates:
        content = candidate.get("content") if isinstance(candidate, dict) else None
        if not isinstance(content, dict) or not isinstance(content.get("parts"), list):
            continue
        text = []
        final = []
        for part in content["parts"]:
            if not isinstance(part, dict) or part.get("thought"):
                continue
            if isinstance(part.get("text"), str):
                text.append(part["text"])
            inline = part.get("inlineData") or part.get("inline_data")
            file = part.get("fileData") or part.get("file_data")
            sources = []
            if isinstance(inline, dict) and _is_declared_image(inline):
                data = inline.get("data")
                if inline.get("mimeType") or inline.get("mime_type") or (isinstance(data, str) and data.strip()):
                    sources.append((data if isinstance(data, str) else "", True))
                sources.extend((url, False) for url in _image_urls(inline, ("url",)))
            if isinstance(file, dict) and _is_declared_image(file):
                sources.extend((url, False) for url in _image_urls(file, ("fileUri", "file_uri")))
            if sources:
                final = sources
        for value, inline in final:
            yield ImageSource("Gemini 终稿", value, "\n".join(text).strip(), inline)


def _images_sources(items):
    for item in items:
        if not isinstance(item, dict):
            continue
        data = item.get("b64_json")
        if isinstance(data, str) and data.strip():
            yield ImageSource("Images 图片", data, inline=True)
        for url in _image_urls(item, ("url", "image_url", "output_url", "download_url")):
            yield ImageSource("Images 响应的结果图片", url)


# 同一遍扫描保留出现顺序。优先消费完整 Markdown，防止留下空的图片标记。
_CHAT_IMAGE = re.compile(
    r"!\[[^\]\n]*\]\(\s*((?:https?://|data:image/)[^\s)]+)\s*\)"
    r"|(data:image/[a-z0-9.+-]+;base64,[^\s)]*)"
    r"|^[ \t]*(https?://\S+)[ \t\r]*$",
    re.IGNORECASE | re.MULTILINE,
)
_BARE_URL_PATH_IMAGE = re.compile(r"\.(?:png|jpe?g|webp|gif|avif|tiff?|bmp)$", re.IGNORECASE)


def _scan_chat_text(text):
    """提取明确的图片，保留同一行的其他正文和普通链接。"""
    sources = []

    def extract(match):
        markdown, inline, bare = match.groups()
        if bare:
            try:
                path = urlsplit(bare).path
            except ValueError:
                return ""
            if not _BARE_URL_PATH_IMAGE.search(path):
                return match.group(0)
        sources.append(markdown or inline or bare)
        return ""

    return _CHAT_IMAGE.sub(extract, text), sources


def _chat_sources(choices):
    for choice in choices:
        message = choice.get("message") if isinstance(choice, dict) else None
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        items = list(content) if isinstance(content, list) else [{"text": content}]
        if isinstance(message.get("images"), list):
            items.extend(message["images"])
        text, sources = [], []
        for item in items:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("text"), str):
                body, found = _scan_chat_text(item["text"])
                text.append(body)
                sources.extend(found)
            sources.extend(_image_urls(item, ("image_url",)))
        for source in sources:
            yield ImageSource("Chat 图片", source, "\n".join(text).strip())


def _first_image(sources, control, missing):
    """只消费本次响应声明的结果，逐项尝试，成功即停，不重复下载或创建。"""
    visited = set()
    failure = None
    for source in sources:
        control.cancel_check()
        value, label = source.value, source.label
        try:
            if source.inline or value[:5].lower() == "data:":
                try:
                    data = base64.b64decode(_clean_base64(value), validate=True)
                except (binascii.Error, ValueError):
                    raise ProtocolError(f"{label}不是有效 Base64。") from None
            else:
                url = value.strip()
                if url in visited:
                    continue
                visited.add(url)
                try:
                    data = download_image_bytes(control, url)
                except ValueError:
                    raise ProtocolError(f"{label}地址不合法，已拒绝下载。") from None
                label = "下载成图"
            return api_media.decode_image_bytes(data, label), source.text
        except (ProtocolError, TransportError) as error:
            failure = str(error)
    raise ProtocolError(failure or missing)


CREATION_REJECTIONS = {
    401: "请核对 API Key",
    403: "服务拒绝访问，请核对权限和配额",
    404: "请核对 Base URL 和模型名",
    413: "服务端报告请求体过大",
    429: "请求受限，请核对限流和配额",
}


def _check_creation(status, body, label="生成请求"):
    if 200 <= status < 300:
        return
    reason = provider_reason(body) or CREATION_REJECTIONS.get(status)
    detail = f"，{reason}" if reason else ""
    error = CreationRejected if status in CREATION_REJECTIONS else ProtocolError
    raise error(f"{label}失败（HTTP {status}{detail}）。")


def parse_generation_response(api_format, status, body, control):
    """协议优先，兼容中转返回的其他明确成图结构。"""
    _check_creation(status, body)
    result = _parse_json(body, "生成")
    parsers = {
        "v1beta/models": ("candidates", _gemini_sources),
        "v1/images": ("data", _images_sources),
        "v1/chat/completions": ("choices", _chat_sources),
    }
    if api_format not in parsers:
        raise ValueError(f"不支持的接口协议：{api_format}")

    def sources():
        selected = parsers.pop(api_format)
        for key, parser in (selected, *parsers.values()):
            items = result.get(key)
            if isinstance(items, list):
                yield from parser(items)

    missing = "响应中没有任何成图；纯文本回复不能作为成图输出。"
    if api_format == "v1/images":
        missing = "Images 响应没有 data 项。" if not result.get("data") else "Images 响应的 data 没有可用图片项。"
    if result.get("error"):
        missing = provider_reason(result) or missing
    return _first_image(sources(), control, missing)


def execute_generation(control, config, prepared: PostBody):
    """每个编号单独发送，解析并下载。不得重发创建请求。"""
    fmt = config["api_format"]
    control.cancel_check()
    with control.generation_request():
        status, raw = send_post(control, prepared, config["api_key"], config["timeout_seconds"])
    if fmt == "runninghub-/openapi/v2":
        return _finish_runninghub(control, config, status, raw)
    return parse_generation_response(fmt, status, raw, control)


def _finish_runninghub(control, config, status, raw):
    """解析创建结果，只轮询已取得的 taskId，不重建任务。"""
    _check_creation(status, raw, "RunningHub 任务创建")
    result = _parse_json(raw, "RunningHub 创建")
    task_id = result.get("taskId") or result.get("task_id") or result.get("id")
    if not isinstance(task_id, (str, int)) or isinstance(task_id, bool) or not str(task_id).strip():
        raise ProtocolError("RunningHub 创建响应缺少 taskId，请勿重复提交。")
    if str(result.get("status") or "").upper() == "FAILED":
        reason = provider_reason(result) or "请核对服务商任务记录"
        raise ProtocolError(f"RunningHub 任务创建即失败（服务端报告 FAILED），{reason}。")
    poll = runninghub_poll(control, config, str(task_id))
    sources = (ImageSource("RunningHub 成图", url) for url in _runninghub_urls(poll))
    return _first_image(sources, control, "RunningHub 终态响应中没有图片地址。")
