"""API 图像生成的素材组批与协议层（MediaToolkit 独立实现）。

协议请求/响应构造逻辑按 add-api-image-generation 设计 §2.5/§3 复用并改写自
相邻仓库 ComfyUI-relayapi@aa5173f（MIT License, Copyright (c) 2026
ComfyUI-RelayAPI）。与本仓库差异：
- 参考图逐帧展开（旧 tensor2pil(...)[0] 只留首帧的缺陷不复现）；
- 每个生成请求只取一张终稿（旧实现取第一张图即返回）；
- 传输层经 core.api_http.Transport 注入，离线模拟，不访问网络。
"""

import base64
import binascii
import io
import json
import logging
import re
from dataclasses import dataclass

import numpy as np
import torch
from PIL import Image

from . import api_http
from .api_http import download_image_bytes, post_json, post_multipart
from .tensors import require_normalized_tensor

logger = logging.getLogger(__name__)

API_FORMATS = ("v1beta/models", "v1/images", "v1/chat/completions", "runninghub-/openapi/v2")
GEMINI_RATIOS = (
    "auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
    "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1",
)
# 通用 Images 分支沿用原仓库基础比例表（不含 4:5/5:4 与极端比例）。
IMAGES_GENERIC_RATIOS = ("auto", "1:1", "2:3", "3:2", "4:3", "3:4", "9:16", "16:9", "9:21", "21:9")
GPT_IMAGE2_RATIOS = IMAGES_GENERIC_RATIOS + ("1:3", "3:1")
RESOLUTIONS = ("1K", "2K", "4K")
THINKING_LEVELS = ("minimal", "medium", "high")
RESPONSE_MODALITIES = ("IMAGE", "IMAGE+TEXT")
GPT_IMAGE2_QUALITIES = ("low", "medium", "high", "auto")
GPT_IMAGE2_MODERATIONS = ("auto", "low")
RUNNINGHUB_QUALITIES = ("medium", "high")
IMAGE_COUNT_MIN = 1
IMAGE_COUNT_MAX = 16
REFERENCE_MAX = 14
TIMEOUT_MIN = 60
TIMEOUT_MAX = 1200
TIMEOUT_DEFAULT = 360

# GPT Image 2 尺寸换算（复用原仓库规则：最大边 ≤ 3840、16 倍数、总像素 ≤ 8294400）。
GPT_IMAGE2_RATIO_VALUES = {
    "1:1": 1 / 1, "3:2": 3 / 2, "2:3": 2 / 3, "4:3": 4 / 3, "3:4": 3 / 4,
    "16:9": 16 / 9, "9:16": 9 / 16, "21:9": 21 / 9, "9:21": 9 / 21,
    "1:3": 1 / 3, "3:1": 3 / 1,
}
GPT_IMAGE2_1K_RATIO_SIZES = {
    "1:1": "1248x1248", "3:2": "1536x1024", "2:3": "1024x1536",
    "4:3": "1440x1072", "3:4": "1072x1440", "16:9": "1744x896",
    "9:16": "896x1744", "21:9": "1904x816", "9:21": "816x1904",
    "1:3": "720x2160", "3:1": "2160x720",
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
# 解码像素上限（设计 §3.1 实现边界：限制响应体和解码像素）。
DECODE_MAX_PIXELS = 100_000_000


@dataclass(frozen=True)
class ReferenceImage:
    """组内单张参考图：保序、保留重复引用。编码在请求构造时按需进行并缓存。"""

    index: int  # 1 起的展示编号
    pixels: np.ndarray  # uint8 RGB [H,W,3]
    encoded: bytes | None = None  # PNG 字节（组内编码一次复用）
    remote_url: str | None = None  # RunningHub 上传后的引用地址


@dataclass(frozen=True)
class PreparedRequest:
    """一次生成请求的完整描述；素材在预检后准备好，供 N 个请求复用。"""

    prompt: str
    references: tuple  # tuple[ReferenceImage, ...]
    image_count: int


def prepare_references(prepared, compress=False):
    """为请求组编码素材：每张图编码一次供全部 N 个请求复用（frozen dataclass 换新组）。"""
    if not prepared.references:
        return prepared
    references = tuple(
        ReferenceImage(
            reference.index,
            reference.pixels,
            encoded=compress_png(reference.pixels, f"参考图 {reference.index}") if compress else encode_png(reference.pixels),
            remote_url=reference.remote_url,
        )
        for reference in prepared.references
    )
    return PreparedRequest(prepared.prompt, references, prepared.image_count)


class ProtocolError(RuntimeError):
    """协议响应不符合预期（不含原始正文）。"""


def _reject(reason):
    raise ValueError(reason)


# ── 素材准备 ──────────────────────────────────────────────────────────


def frame_uint8_rgb(tensor, label):
    """单帧张量 → uint8 RGB；批次与列表由调用方展开，本函数只收 3 维。"""
    if isinstance(tensor, torch.Tensor) and tensor.dim() == 4:
        # 宿主批次可能以 [B,H,W,C] 整体到达（未逐帧展开的 IMAGE 批次）：
        # 多帧在这里是重复展开的职责错误，单帧 4D 降为 3 维。
        if tensor.shape[0] != 1:
            raise ValueError(f"{label}收到 {tensor.shape[0]} 帧批次；批次应由展开逻辑逐帧处理，不直接进入单帧编码")
        tensor = tensor[0]
    value = require_normalized_tensor(tensor, label, (3,))
    array = value.cpu().numpy()
    if array.shape[2] == 4:
        array = array[..., :3]
    elif array.shape[2] == 1:
        array = np.repeat(array, 3, axis=-1)
    return (np.clip(array, 0.0, 1.0) * 255).astype(np.uint8)


def collect_reference_images(images_nesting):
    """把 Autogrow 嵌套 dict 展开为有序 ReferenceImage 组。

    - 端口键必须形如 image_N（N 为 1 起整数），按 N 升序排列（到达序不保证数字序）；
    - 每端口值为宿主 list 包装（单张或多帧批次张量），逐帧展开、保留重复；
    - 未连接端口缺失即跳过（宿主 build_nested_inputs 已剔除）；空批次报错。
    """
    if images_nesting is None:
        images_nesting = {}
    if not isinstance(images_nesting, dict):
        _reject("参考图输入形态不符合预期，请检查连线（须为图像端口或批次）")
    rows = []
    for key, value in images_nesting.items():
        match = re.fullmatch(r"image_([0-9]+)", str(key))
        if not match:
            _reject(f"参考图端口名 {key!r} 不符合 image_N 形态；请连接参考图端口而不是其他输入")
        port = int(match.group(1))
        if not 1 <= port <= REFERENCE_MAX:
            _reject(f"参考图端口编号 {port} 超出本节点上限 1～{REFERENCE_MAX} 范围")
        if value is None:
            _reject(f"参考图 {port} 已连接但取值为空（上游可能输出空批次）；请检查上游")
        rows.append((port, value))
    rows.sort(key=lambda item: item[0])

    references = []

    def expand_frames(value):
        """宿主 list 包装 → 单帧张量序列；批次张量 [B,H,W,C] 逐帧展开。"""
        frames = value if isinstance(value, (list, tuple)) else [value]
        expanded = []
        for frame in frames:
            if isinstance(frame, (list, tuple)):
                expanded.extend(expand_frames(frame))
            elif isinstance(frame, torch.Tensor) and frame.dim() == 4:
                for position in range(frame.shape[0]):
                    expanded.append(frame[position])
            elif frame is None:
                expanded.append(None)
            else:
                expanded.append(frame)
        return expanded

    for port, value in rows:
        expanded = expand_frames(value)
        if not expanded or all(frame is None for frame in expanded):
            _reject(f"参考图端口 {port} 为空批次：不能跳过已连接端口，请检查上游输出")
        for position, frame in enumerate(expanded, start=1):
            if frame is None:
                _reject(f"参考图端口 {port} 第 {position} 帧为空；请检查上游输出")
            try:
                pixels = frame_uint8_rgb(frame, f"参考图 {port} 第 {position} 张")
            except ValueError as error:
                raise ValueError(f"参考图端口 {port} 第 {position} 张存在坏图：{error}") from error
            references.append(ReferenceImage(len(references) + 1, pixels))
    if len(references) > REFERENCE_MAX:
        _reject(f"参考图共 {len(references)} 张，超出本节点上限 {REFERENCE_MAX} 张；请减少输入")
    return tuple(references)


def encode_png(pixels):
    stream = io.BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG")
    return stream.getvalue()


def compress_png(pixels, label):
    """单图等比压缩：超过 1.5 MB 时限制长边至 2048 像素（仅缩小，不放大）。"""
    data = encode_png(pixels)
    if len(data) <= api_http.GEMINI_SINGLE_IMAGE_MAX_BYTES:
        return data
    height, width = pixels.shape[:2]
    long_edge = max(height, width)
    scale = min(1.0, api_http.GEMINI_COMPRESS_LONG_EDGE / long_edge)
    if scale < 1.0:
        new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        resized = np.array(Image.fromarray(pixels.astype("uint8")).resize(new_size, Image.LANCZOS))
        data = encode_png(resized)
    if len(data) > api_http.GEMINI_SINGLE_IMAGE_MAX_BYTES:
        # 长边已压到 2048 仍超预算：按比例继续对半压缩长边，直到达标或到达下限。
        while len(data) > api_http.GEMINI_SINGLE_IMAGE_MAX_BYTES and max(height, width) > 256:
            height, width = height // 2, width // 2
            data = encode_png(np.array(Image.fromarray(pixels.astype("uint8")).resize((width, height), Image.LANCZOS)))
        if len(data) > api_http.GEMINI_SINGLE_IMAGE_MAX_BYTES:
            raise ValueError(f"{label}压缩后仍超过单图 1.5 MB 预算，请降低分辨率或改用更小素材")
    return data


# ── GPT Image 2 尺寸换算（复用原仓库规则） ─────────────────────────────


def _multiple_of_16(value):
    return max(16, int(value) // 16 * 16)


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
    best = None
    for dw in range(-16, 17, 16):
        for dh in range(-16, 17, 16):
            w = base_w + dw
            h = base_h + dh
            if w < 16 or h < 16 or w > GPT_IMAGE2_MAX_EDGE or h > GPT_IMAGE2_MAX_EDGE:
                continue
            area = w * h
            if area > target_pixels or area > GPT_IMAGE2_MAX_PIXELS:
                continue
            area_gap = (target_pixels - area) / target_pixels
            ratio_gap = abs((w / h) - ratio_value) / ratio_value
            score = area_gap + ratio_gap
            if best is None or score < best[0]:
                best = (score, w, h)
    if best is not None:
        return f"{best[1]}x{best[2]}"
    w = _multiple_of_16(width)
    h = _multiple_of_16(height)
    while w * h > target_pixels or w * h > GPT_IMAGE2_MAX_PIXELS:
        if w >= h:
            w -= 16
        else:
            h -= 16
    return f"{w}x{h}"


# ── 四协议请求构造 ────────────────────────────────────────────────────


def build_gemini_request(config, prepared):
    """Gemini 原生：单 contents 元素，先文本后按序 M 个独立 inlineData 图片段。"""
    parts = [{"text": prepared.prompt}]
    for reference in prepared.references:
        data = base64.b64encode(reference.encoded).decode("ascii")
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
    generation_config["thinkingConfig"] = {"thinkingLevel": config["thinking_level"]}
    payload = {"contents": [{"role": "user", "parts": parts}], "generationConfig": generation_config}
    if config["google_search"]:
        payload["tools"] = [{"googleSearch": {}}]
    return config["base_url"] + f"/v1beta/models/{config['model']}:generateContent", payload


def build_images_request(config, prepared):
    """OpenAI Images：无图 generations JSON；有图 edits multipart（image / image[]）。"""
    if prepared.references:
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
        for reference in prepared.references:
            field = "image[]" if config["request_format"] == "GPT Image 2" else "image"
            files.append((field, f"image_{reference.index}.png", reference.encoded, "image/png"))
        return config["base_url"] + "/v1/images/edits", ("multipart", fields, files)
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
    return config["base_url"] + "/v1/images/generations", ("json", payload)


def build_chat_request(config, prepared):
    """Chat Completions：一条用户消息内先文本后 M 个有序 image_url（比例作为文本约束）。"""
    chat_prompt = prepared.prompt
    if config["aspect_ratio"] != "auto":
        chat_prompt = f"请生成宽高比为 {config['aspect_ratio']} 的图片，严格保持这个画面比例。\n" + chat_prompt.lstrip()
    content = [{"type": "text", "text": chat_prompt}]
    for reference in prepared.references:
        data = base64.b64encode(reference.encoded).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}})
    payload = {
        "model": config["model"],
        "messages": [{"role": "user", "content": content}],
        "modalities": ["text", "image"],
        "stream": False,
        "n": 1,
    }
    return config["base_url"] + "/v1/chat/completions", payload


def build_runninghub_submit(config, prepared):
    """RunningHub：带图走 image-to-image 且携带完整 imageUrls；无图走 text-to-image。"""
    payload = {
        "prompt": prepared.prompt,
        "aspectRatio": config["aspect_ratio"] if config["aspect_ratio"] != "auto" else "1:1",
        "resolution": config["resolution"].lower(),
        "quality": config["quality"],
    }
    if prepared.references:
        payload["imageUrls"] = [reference.remote_url for reference in prepared.references]
        endpoint = f"/openapi/v2/{config['model']}/image-to-image"
    else:
        endpoint = f"/openapi/v2/{config['model']}/text-to-image"
    return config["base_url"] + endpoint, payload


def build_generation_request(config, prepared):
    """按协议分派；返回 (url, body)，body 形态随协议不同。

    素材在此惰性编码一次（Gemini 压缩预算、其余原样 PNG），供并发各请求复用。
    """
    fmt = config["api_format"]
    if prepared.references and prepared.references[0].encoded is None:
        prepared = prepare_references(prepared, compress=(fmt == "v1beta/models"))
    if fmt == "v1beta/models":
        return build_gemini_request(config, prepared)
    if fmt == "v1/images":
        return build_images_request(config, prepared)
    if fmt == "v1/chat/completions":
        return build_chat_request(config, prepared)
    if fmt == "runninghub-/openapi/v2":
        return build_runninghub_submit(config, prepared)
    _reject(f"不支持的接口协议：{fmt}")


# ── RunningHub 上传与轮询 ─────────────────────────────────────────────


def _parse_json(body, label):
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, binascii.Error) as error:
        raise ProtocolError(f"{label}响应不是有效 JSON；已转译为本地错误（不回显正文）。") from error


def runninghub_upload(transport, config, pixels, label):
    """上传单图取 download_url；失败抛错（调用方保证不创建生成任务）。"""
    data = encode_png(pixels)
    url = config["base_url"] + "/openapi/v2/media/upload/binary"
    status, body = post_multipart(
        transport, url, config["api_key"], [], [("file", "image.png", data, "image/png")],
        RH_UPLOAD_TIMEOUT_SECONDS,
    )
    if status != 200:
        raise ProtocolError(f"{label}上传失败（HTTP {status}）；未创建任何生成任务。")
    parsed = _parse_json(body, f"{label}上传")
    code = parsed.get("code")
    if code != 0:
        raise ProtocolError(f"{label}上传被拒绝（code={code}）；未创建任何生成任务。")
    data_section = parsed.get("data") or {}
    download_url = data_section.get("download_url") or data_section.get("downloadUrl") or data_section.get("url")
    if not download_url:
        raise ProtocolError(f"{label}上传响应缺少结果地址；未创建任何生成任务。")
    return api_http.validate_download_url(download_url)


def runninghub_poll(transport, config, task_id):
    """按源实现预算轮询单 taskId；FAILED 停止；超时报错且不重建任务。"""
    url = config["base_url"] + "/openapi/v2/query"
    start = transport.clock()
    interval = RH_POLL_START_INTERVAL
    while transport.clock() - start < RH_POLL_TOTAL_SECONDS:
        transport.sleeper(min(interval, RH_POLL_MAX_INTERVAL))
        interval = min(interval + 1, RH_POLL_MAX_INTERVAL)
        transport.cancel_check()
        remaining = RH_POLL_TOTAL_SECONDS - (transport.clock() - start)
        status, body = post_json(
            transport, url, config["api_key"], {"taskId": task_id},
            timeout=max(1, min(RH_QUERY_TIMEOUT_SECONDS, int(remaining))),
        )
        if status != 200:
            logger.warning("RunningHub 查询返回 HTTP %s，继续等待。", status)
            continue
        parsed = _parse_json(body, "RunningHub 查询")
        state = (parsed.get("status") or (parsed.get("data") or {}).get("status") or "").upper()
        if state == "FAILED":
            reason = parsed.get("errorMessage") or "任务失败"
            raise ProtocolError(f"RunningHub 任务失败：{reason}。")
        if state in ("SUCCESS", "COMPLETED", "DONE"):
            return parsed
    raise ProtocolError("RunningHub 查询超时；任务可能仍在远端执行，请勿重复提交。")


def runninghub_extract_image_url(poll_data):
    """从查询终态提取首个图片 URL（沿用源实现的字段顺序）。"""
    for container in (poll_data, poll_data.get("data") or {}):
        if not isinstance(container, dict):
            continue
        for key in ("image_url", "output_url", "download_url", "file_url", "url"):
            value = container.get(key)
            if isinstance(value, dict):
                inner = value.get("url") or value.get("download_url")
                if isinstance(inner, str) and inner.startswith("http"):
                    return inner
            if isinstance(value, str) and value.startswith("http"):
                return value
        output = container.get("output")
        if isinstance(output, dict):
            for key in ("url", "image_url", "download_url"):
                value = output.get(key)
                if isinstance(value, str) and value.startswith("http"):
                    return value
        results = container.get("results") or container.get("images") or []
        if isinstance(results, list):
            for item in results:
                if isinstance(item, str) and item.startswith("http"):
                    return item
                if isinstance(item, dict):
                    for key in ("url", "image_url", "download_url", "output_url"):
                        value = item.get(key)
                        if isinstance(value, str) and value.startswith("http"):
                            return value
    return None


# ── 响应解析：每个生成请求只取一张终稿 ────────────────────────────────


def decode_image_bytes(data, label):
    """字节 → float32 RGB 张量 [1,H,W,3]；校验解码像素上限。"""
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as error:
        raise ProtocolError(f"{label}不是可解码图片；已放弃（不回显内容）。") from error
    width, height = image.size
    if width * height > DECODE_MAX_PIXELS:
        raise ProtocolError(f"{label}像素数超过本地解码上限；请降低分辨率。")
    array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)


def _clean_base64(value):
    text = value.strip()
    if text.startswith("data:"):
        comma = text.find(",")
        if comma != -1:
            text = text[comma + 1 :]
    return "".join(text.split())


def _extract_gemini_image(result):
    """遍历首个候选 parts：分离回复文字、跳过思考段、取最后一个非思考图片段。"""
    candidates = result.get("candidates") or []
    if not candidates:
        raise ProtocolError("Gemini 响应没有候选内容；可能是被安全拦截。")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text_segments = []
    image_tensor = None
    for part in parts:
        if part.get("thought"):
            continue  # 思考段不算正文也不算成图
        inline = part.get("inlineData") or part.get("inline_data")
        if isinstance(inline, dict) and inline.get("data"):
            image_tensor = decode_image_bytes(base64.b64decode(_clean_base64(inline["data"])), "Gemini 图片段")
            continue
        text = part.get("text")
        if isinstance(text, str):
            text_segments.append(text)
    return image_tensor, "\n".join(text_segments).strip()


def _extract_images_item(item):
    """Images data[i]：优先 b64_json，其次允许的图片 URL；返回 (tensor|("url",u), text)。"""
    b64 = item.get("b64_json")
    if isinstance(b64, str) and b64.strip():
        return decode_image_bytes(base64.b64decode(_clean_base64(b64)), "Images 图片"), ""
    url = item.get("url")
    if isinstance(item.get("image_url"), dict):
        url = url or (item.get("image_url") or {}).get("url")
    url = url or item.get("output_url") or item.get("download_url")
    if isinstance(url, str) and url.strip():
        return ("url", url.strip()), ""
    raise ProtocolError("Images 响应项既无 b64_json 也无图片地址。")


def _extract_chat_image(result):
    """Chat：choices[].message.content 中的图片项 / data URI / Markdown 图。"""
    choices = result.get("choices") or []
    if not choices:
        raise ProtocolError("Chat 响应没有 choices。")
    message = choices[0].get("message") or {}
    content = message.get("content")
    text_parts = []
    candidates = []
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("text"), str):
                text_parts.append(item["text"])
            image_url = item.get("image_url")
            if isinstance(image_url, dict) and isinstance(image_url.get("url"), str):
                candidates.append(image_url["url"])
            elif isinstance(image_url, str):
                candidates.append(image_url)
        text = "\n".join(text_parts).strip()
    elif isinstance(content, str):
        text = content.strip()
        match = re.search(r"data:image/[a-zA-Z0-9.+-]+;base64,([A-Za-z0-9+/=\s]+)", text)
        if match:
            candidates.append(match.group(0))
        else:
            markdown = re.search(r"!\[[^\]]*\]\((https?://[^\s)]+)\)", text)
            if markdown:
                candidates.append(markdown.group(1))
    else:
        raise ProtocolError("Chat 响应的 content 形态不符合预期。")
    if not candidates:
        return None, text  # 纯文本响应不能冒充成功
    first = candidates[0]
    if first.startswith("data:"):
        return decode_image_bytes(base64.b64decode(_clean_base64(first)), "Chat 图片"), text
    return ("url", first), text


def parse_generation_response(api_format, status, body):
    """统一入口：HTTP 状态检查 + 协议解析。

    返回 (image_tensor | ("url", url), response_text)。
    """
    if status != 200:
        hint = {
            429: "已触发限流",
            401: "鉴权失败，请核对 API Key",
            403: "无权限访问该模型或地址",
            404: "地址或模型不存在，请核对 Base URL 与模型名",
        }.get(status, f"HTTP {status}")
        raise ProtocolError(f"生成请求失败（{hint}）；未回显服务端正文。")
    result = _parse_json(body, "生成")
    if api_format == "v1beta/models":
        image, text = _extract_gemini_image(result)
        if image is None:
            # HTTP 200 但没有任何图片段：纯文本回复不能作为成图输出（IMG-03）。
            raise ProtocolError("响应中没有任何成图；纯文本回复不能作为成图输出。")
    elif api_format == "v1/images":
        data_list = result.get("data") or []
        if not data_list:
            raise ProtocolError("Images 响应没有 data 项。")
        image, text = _extract_images_item(data_list[0])
    elif api_format == "v1/chat/completions":
        image, text = _extract_chat_image(result)
        if image is None:
            raise ProtocolError("响应中没有任何成图；纯文本回复不能作为成图输出。")
    else:
        _reject(f"不支持的接口协议：{api_format}")
    return image, text


def execute_generation(transport, config, prepared):
    """单个生成请求的完整执行：构造 → 发送 → 解析 →（URL 时）隔离下载。

    返回 (image_tensor, response_text)。网络/协议异常按该项失败上抛，不补发。
    """
    fmt = config["api_format"]
    if fmt == "runninghub-/openapi/v2":
        return _execute_runninghub(transport, config, prepared)
    url, body = build_generation_request(config, prepared)
    timeout = config["timeout_seconds"]
    if isinstance(body, dict):  # JSON 协议（Gemini / Chat / RunningHub 创建体）
        status, raw = post_json(transport, url, config["api_key"], body, timeout)
    elif body[0] == "json":
        status, raw = post_json(transport, url, config["api_key"], body[1], timeout)
    else:
        _, fields, files = body
        status, raw = post_multipart(transport, url, config["api_key"], fields, files, timeout)
    image, text = parse_generation_response(fmt, status, raw)
    if image is None:
        raise ProtocolError("响应中没有任何成图；纯文本回复不能作为成图输出。")
    if isinstance(image, tuple):
        data = download_image_bytes(transport, image[1])
        image = decode_image_bytes(data, "下载成图")
    return image, text


def _execute_runninghub(transport, config, prepared):
    """RunningHub 全流程：上传（带图）→ 提交 → 轮询 → 提取 URL → 下载。

    上传复用同一组素材（每个引用只上传一次）；任一上传失败即抛错，创建数为零。
    """
    if prepared.references:
        uploaded_urls = []
        for reference in prepared.references:
            uploaded_urls.append(
                runninghub_upload(transport, config, reference.pixels, f"参考图 {reference.index}")
            )
        prepared = PreparedRequest(
            prepared.prompt,
            tuple(
                ReferenceImage(reference.index, reference.pixels, remote_url=url)
                for reference, url in zip(prepared.references, uploaded_urls)
            ),
            prepared.image_count,
        )
    url, payload = build_generation_request(config, prepared)
    status, raw = post_json(transport, url, config["api_key"], payload, config["timeout_seconds"])
    if status != 200:
        raise ProtocolError(f"RunningHub 任务创建失败（HTTP {status}）；任务未创建。")
    result = _parse_json(raw, "RunningHub 创建")
    task_id = result.get("taskId") or result.get("task_id") or result.get("id")
    if not task_id:
        raise ProtocolError("RunningHub 创建响应缺少 taskId。")
    if (result.get("status") or "").upper() == "FAILED":
        raise ProtocolError(f"RunningHub 任务创建即失败：{result.get('errorMessage') or '未知原因'}。")
    poll = runninghub_poll(transport, config, task_id)
    image_url = runninghub_extract_image_url(poll)
    if not image_url:
        raise ProtocolError("RunningHub 终态响应中没有图片地址。")
    data = download_image_bytes(transport, api_http.validate_download_url(image_url))
    return decode_image_bytes(data, "RunningHub 成图"), ""
