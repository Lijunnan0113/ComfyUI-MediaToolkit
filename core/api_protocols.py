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
import threading
from dataclasses import dataclass
from urllib.parse import urlsplit

import numpy as np
import torch
from PIL import Image

from . import api_http
from .api_http import TransportError, download_image_bytes, post_json, post_multipart

logger = logging.getLogger(__name__)

GEMINI_RATIOS = (
    "auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
    "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1",
)
# 通用 Images 分支：原仓库基础比例表加 4:5（IMG-02 三图换装用例要求）。
IMAGES_GENERIC_RATIOS = ("auto", "1:1", "2:3", "3:2", "4:3", "3:4", "4:5", "9:16", "16:9", "9:21", "21:9")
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
# 解码像素上限（设计 §3.1 实现边界：限制响应体和解码像素）。
DECODE_MAX_PIXELS = 100_000_000

# 协议能力表（IMG-08 唯一来源）：Schema 选项、前端联动元数据、服务端预检与请求映射
# 均由此派生。`ratios` 为当前分支允许的画面比例；`active_fields` 为该分支实际消费的
# 顶层/子控件（其余控件残留值被忽略，不发送、不计费提示）；`endpoint` 为基址后的端点。
PROTOCOL_CAPABILITIES = {
    "gemini": {
        "protocol": "v1beta/models",
        "ratios": GEMINI_RATIOS,
        "active_fields": ("aspect_ratio", "resolution", "google_search", "response_modalities", "thinking_level"),
        "endpoint": "/v1beta/models/{model}:generateContent",
        "version_segment": "/v1beta",
    },
    "images": {
        "protocol": "v1/images",
        "ratios": IMAGES_GENERIC_RATIOS,
        "active_fields": ("aspect_ratio", "resolution", "request_format"),
        "endpoint": "/v1/images/generations",
        "version_segment": "/v1",
    },
    "gpt": {
        "protocol": "v1/images",
        "ratios": GPT_IMAGE2_RATIOS,
        "active_fields": ("aspect_ratio", "resolution", "request_format", "quality", "moderation"),
        "endpoint": "/v1/images/generations",
        "version_segment": "/v1",
    },
    "chat": {
        "protocol": "v1/chat/completions",
        "ratios": IMAGES_GENERIC_RATIOS,
        "active_fields": ("aspect_ratio", "request_format"),
        "endpoint": "/v1/chat/completions",
        "version_segment": "/v1",
    },
    "runninghub": {
        "protocol": "runninghub-/openapi/v2",
        "ratios": IMAGES_GENERIC_RATIOS,
        "active_fields": ("aspect_ratio", "resolution", "quality"),
        "endpoint": "/openapi/v2/{model}/text-to-image",
        "version_segment": None,
    },
}
ALL_RATIOS = tuple(dict.fromkeys(ratio for capability in PROTOCOL_CAPABILITIES.values() for ratio in capability["ratios"]))


def branch_key(api_format, request_format="通用"):
    """五条请求分支的稳定键：Images 按 request_format 区分通用与 GPT Image 2。"""
    if api_format == "v1/images":
        return "gpt" if request_format == "GPT Image 2" else "images"
    for key, capability in PROTOCOL_CAPABILITIES.items():
        if capability["protocol"] == api_format:
            return key
    _reject(f"不支持的接口协议：{api_format}")


def ratios_for(api_format, request_format="通用"):
    return PROTOCOL_CAPABILITIES[branch_key(api_format, request_format)]["ratios"]


def frontend_branches():
    """前端联动元数据（IMG-08）：{协议值: {request_format 值: {ratios, active_fields}}}。

    Images 协议按 request_format 区分通用 / GPT Image 2；其余协议的分支键为空串。
    """
    branches = {}
    for key, capability in PROTOCOL_CAPABILITIES.items():
        request_format = {"gpt": "GPT Image 2", "images": "通用"}.get(key, "")
        entry = {"ratios": list(capability["ratios"]), "active_fields": list(capability["active_fields"])}
        branches.setdefault(capability["protocol"], {})[request_format] = entry
    return branches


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


class ProtocolError(RuntimeError):
    """协议响应不符合预期（不含原始正文）。"""


class PreparationError(RuntimeError):
    """素材准备阶段失败（上传/编码/预算）；消息只含受控原因，整批未提交。"""


def prepare_batch_media(control, config, references):
    """IMG-10：整批只读素材在并发前准备一次，供 N 个请求共享。

    - Gemini：每张压缩一次并执行 1.5 MiB 单图 / 6 MiB 组预算；
    - Images / Chat：每张 PNG 编码一次（惰性编码已移出请求构造）；
    - RunningHub：每个位置上传一次，按位置保存远端地址；任一失败抛 PreparationError，
      此时还没有任何创建请求发出。
    """
    fmt = config["api_format"]
    if not references:
        return PreparedRequest(config["prompt"], (), config["image_count"])
    if fmt == "runninghub-/openapi/v2":
        uploaded = []
        for reference in references:
            control.cancel_check()
            try:
                uploaded.append(_run_stoppable(control, runninghub_upload, control, config, reference))
            except (ProtocolError, TransportError, ValueError) as error:
                # 受控文本已并入 PreparationError；可见异常链不携带原始异常（IMG-15）。
                raise PreparationError(str(error)) from None
        references = tuple(
            ReferenceImage(reference.index, reference.pixels, remote_url=url)
            for reference, url in zip(references, uploaded)
        )
    elif fmt == "v1beta/models":
        encoded = []
        total = 0
        for reference in references:
            data = compress_png(reference.pixels, f"参考图 {reference.index}")
            total += len(data)
            encoded.append(data)
        if total > api_http.GEMINI_REQUEST_MAX_BYTES:
            raise PreparationError(
                f"参考图压缩后合计 {total} 字节，超过 Gemini 单请求 6 MB 预算；请减少参考图或降低素材分辨率"
            )
        references = tuple(
            ReferenceImage(reference.index, reference.pixels, encoded=data)
            for reference, data in zip(references, encoded)
        )
    else:
        references = tuple(
            ReferenceImage(reference.index, reference.pixels, encoded=encode_png(reference.pixels))
            for reference in references
        )
    return PreparedRequest(config["prompt"], references, config["image_count"])


def _reject(reason):
    raise ValueError(reason)


def _run_stoppable(control, function, *args, poll_seconds=0.05):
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
            control.cancel_check()  # 停止信号已置位时抛 BatchStopped，由调用方传播中断
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


# ── 素材准备 ──────────────────────────────────────────────────────────


def frame_uint8_rgb(tensor, label):
    """单帧张量 → uint8 RGB；批次与列表由调用方展开，本函数只收 3 维。

    先判形状、通道、像素数与值域，再按需转 CPU float32 编码（IMG-09）：
    BF16/FP16/FP32 同色块得到相同 RGB；1 通道复制、3 通道保留、4 通道取前三；
    其他通道数、非浮点、非有限或越界在进入 Pillow 前拒绝，不修改原张量。
    """
    if isinstance(tensor, torch.Tensor) and tensor.dim() == 4:
        # 宿主批次可能以 [B,H,W,C] 整体到达（未逐帧展开的 IMAGE 批次）：
        # 多帧在这里是重复展开的职责错误，单帧 4D 降为 3 维。
        if tensor.shape[0] != 1:
            raise ValueError(f"{label}收到 {tensor.shape[0]} 帧批次；批次应由展开逻辑逐帧处理，不直接进入单帧编码")
        tensor = tensor[0]
    if not isinstance(tensor, torch.Tensor):
        raise ValueError(f"{label}必须是稠密浮点张量。")
    if tensor.dim() != 3:
        raise ValueError(f"{label}必须是非空 3 维张量。")
    channels = tensor.shape[2]
    if channels not in (1, 3, 4):
        raise ValueError(f"{label}有 {channels} 个通道；仅支持 1（灰度）、3（RGB）或 4（RGBA）通道")
    if not tensor.is_floating_point() or tensor.layout != torch.strided:
        raise ValueError(f"{label}必须是稠密浮点张量。")
    if tensor.device.type == "meta":
        raise ValueError(f"{label}必须包含实际像素数据。")
    if tensor.numel() == 0:
        raise ValueError(f"{label}必须是非空 3 维张量。")
    if not bool(torch.isfinite(tensor).all()):
        raise ValueError(f"{label}只能包含有限数值，不能含 NaN 或 Inf。")
    if bool((tensor < 0).any()) or bool((tensor > 1).any()):
        raise ValueError(f"{label}数值必须在 [0,1] 范围内。")
    array = tensor.detach().to(device="cpu", dtype=torch.float32).numpy()
    if channels == 4:
        array = array[..., :3]
    elif channels == 1:
        array = np.repeat(array, 3, axis=-1)
    # 量化沿用节点原始行为（85aaa35/0965545）：clip 到 [0,1] 后乘 255 截断为 uint8，不四舍五入。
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
        """宿主 list 包装 → 单帧张量序列；批次张量 [B,H,W,C] 逐帧展开。

        空批次张量（shape[0]==0）保留为 None 占位：位置存在但没有帧，由逐项校验拒绝，
        不静默消失（IMG-09：混合批次也整批拒绝）。
        """
        frames = value if isinstance(value, (list, tuple)) else [value]
        expanded = []
        for frame in frames:
            if isinstance(frame, (list, tuple)):
                expanded.extend(expand_frames(frame))
            elif isinstance(frame, torch.Tensor) and frame.dim() == 4:
                if frame.shape[0] == 0:
                    expanded.append(None)
                else:
                    for position in range(frame.shape[0]):
                        expanded.append(frame[position])
            elif frame is None:
                expanded.append(None)
            else:
                expanded.append(frame)
        return expanded

    for port, value in rows:
        expanded = expand_frames(value)
        if not expanded:
            _reject(f"参考图端口 {port} 为空批次：不能跳过已连接端口，请检查上游输出")
        # 同一端口内有效帧与空批次混合时逐项校验（IMG-09）：空批次项先于编码被拒绝，
        # 整批零上传零生成，不允许静默丢弃后继续。
        for position, frame in enumerate(expanded, start=1):
            if frame is None:
                _reject(f"参考图端口 {port} 第 {position} 张收到空批次：请检查上游输出")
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

    素材已由 prepare_batch_media 编码一次；此处不再编码，只组装请求体。
    """
    fmt = config["api_format"]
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


def _parse_json(body, label, as_dict=False):
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, binascii.Error) as error:
        raise ProtocolError(f"{label}响应不是有效 JSON；已转译为本地错误（不回显正文）。") from error
    if as_dict and not isinstance(parsed, dict):
        # 顶层非对象（数组、标量等）不能再用对象访问并泄漏 AttributeError 原文（IMG-15）。
        raise ProtocolError(f"{label}响应形态不符合预期；已转译为本地错误（不回显正文）。")
    return parsed


def runninghub_upload(control, config, reference):
    """上传单个位置取远端地址；失败抛受控错误（IMG-10：此时不得创建任何生成任务）。"""
    label = f"参考图 {reference.index}"
    data = reference.encoded or encode_png(reference.pixels)
    url = config["base_url"] + "/openapi/v2/media/upload/binary"
    status, body = post_multipart(
        control, url, config["api_key"], [], [("file", "image.png", data, "image/png")], RH_UPLOAD_TIMEOUT_SECONDS, kind="upload"
    )
    if status != 200:
        raise ProtocolError(f"{label}上传失败（HTTP {status}）；未创建任何生成任务。")
    parsed = _parse_json(body, f"{label}上传", as_dict=True)
    code = parsed.get("code")
    if code != 0:
        # 不回显服务端 code 原文或 message（IMG-15）。
        raise ProtocolError(f"{label}上传被拒绝；未创建任何生成任务。")
    data_section = parsed.get("data")
    download_url = data_section.get("download_url") or data_section.get("downloadUrl") or data_section.get("url") if isinstance(data_section, dict) else None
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
    start = control.clock()
    interval = RH_POLL_START_INTERVAL
    while True:
        control.cancel_check()
        elapsed = control.clock() - start
        remaining = RH_POLL_TOTAL_SECONDS - elapsed
        if remaining <= 0:
            break
        control.sleeper(min(interval, RH_POLL_MAX_INTERVAL, remaining))
        interval = min(interval + 1, RH_POLL_MAX_INTERVAL)
        control.cancel_check()
        remaining = RH_POLL_TOTAL_SECONDS - (control.clock() - start)
        if remaining < 1:
            break
        status, body = post_json(
            control, url, config["api_key"], {"taskId": task_id},
            timeout=max(1, min(RH_QUERY_TIMEOUT_SECONDS, int(remaining))), kind="query",
        )
        if status != 200:
            logger.warning("RunningHub 查询返回 HTTP %s，继续等待。", status)
            continue
        parsed = _parse_json(body, "RunningHub 查询")
        data_section = parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
        state = str(parsed.get("status") or data_section.get("status") or "").upper()
        if state == "FAILED":
            raise ProtocolError("RunningHub 任务失败（服务端报告 FAILED）；不回显远端原因，请核对提示词与素材。")
        if state in ("SUCCESS", "COMPLETED", "DONE"):
            return parsed
        if state not in ("", "QUEUED", "RUNNING", "PENDING", "PROCESSING", "WAITING", "IN_PROGRESS", "NOT_START", "INIT"):
            raise ProtocolError("RunningHub 返回无法识别的任务状态；任务可能仍在远端执行，请勿重复提交。")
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
    """字节 → float32 RGB 张量 [1,H,W,3]；像素上限在读取头部尺寸后、格式转换与像素分配前检查。"""
    try:
        image = Image.open(io.BytesIO(data))
        width, height = image.size
    except Exception as error:
        raise ProtocolError(f"{label}不是可解码图片；已放弃（不回显内容）。") from error
    if width * height > DECODE_MAX_PIXELS:
        # 先拒绝再 convert：超限图不执行格式转换，不分配完整像素（IMG-14）。
        raise ProtocolError(f"{label}像素数超过本地解码上限；请降低分辨率。")
    try:
        image = image.convert("RGB")
    except Exception as error:
        raise ProtocolError(f"{label}不是可解码图片；已放弃（不回显内容）。") from error
    array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)


def _clean_base64(value):
    text = value.strip()
    if text.startswith("data:"):
        comma = text.find(",")
        if comma != -1:
            text = text[comma + 1 :]
    return "".join(text.split())


_IMAGE_MIME_PREFIXES = ("image/",)
# 无 MIME 的既有响应按内容验证：Base64 解码后以 PNG/JPEG/GIF/WebP/BMP 魔数判定。
_IMAGE_MAGIC = (b"\x89PNG\r\n", b"\xff\xd8", b"GIF8", b"RIFF", b"BM")


def _is_declared_image(inline):
    """inlineData 是否声明为图片：有 mimeType 时按前缀；无 mimeType 时留待内容验证。"""
    mime = inline.get("mimeType") or inline.get("mime_type")
    if isinstance(mime, str) and mime.strip():
        return mime.strip().lower().startswith(_IMAGE_MIME_PREFIXES)
    return True


def _looks_like_image(data):
    return data.startswith(_IMAGE_MAGIC)


def _extract_gemini_image(result):
    """IMG-13：首个候选中跳过思考段，分离正文，按出现顺序标记图片候选并只解码最后一段。

    明确声明为图片的段即使缺 data / data 为空也占据终稿位置（终稿无效即失败，不回退草稿）；
    声明为非图片的媒体不能替代图片；无 MIME 的既有有效响应按解码后内容验证。
    """
    candidates = result.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        raise ProtocolError("Gemini 响应没有候选内容；可能是被安全拦截。")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    if not isinstance(parts, list):
        raise ProtocolError("Gemini 响应的 content.parts 形态不符合预期。")
    text_segments = []
    final_image_data = None
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("thought"):
            continue  # 思考段不算正文也不算成图
        inline = part.get("inlineData") or part.get("inline_data")
        if isinstance(inline, dict):
            if not _is_declared_image(inline):
                continue  # 非图片媒体（如 audio）不占据终稿位置
            final_image_data = inline.get("data")
            continue
        text = part.get("text")
        if isinstance(text, str):
            text_segments.append(text)
    if final_image_data is None:
        return None, "\n".join(text_segments).strip()
    if not isinstance(final_image_data, str) or not final_image_data.strip():
        raise ProtocolError("Gemini 终稿图片段缺少图像数据；不回退草稿。")
    try:
        raw = base64.b64decode(_clean_base64(final_image_data), validate=True)
    except (binascii.Error, ValueError) as error:
        raise ProtocolError("Gemini 终稿图片段不是有效 Base64；不回退草稿。") from error
    if not _looks_like_image(raw):
        raise ProtocolError("Gemini 终稿图片段内容不是可识别图片；不回退草稿。")
    return decode_image_bytes(raw, "Gemini 终稿"), "\n".join(text_segments).strip()


def _extract_images_item(item):
    """IMG-14：Images data[0] 先读有效非空 b64_json，无该数据时读取允许的结果图片地址。

    输入 JSON 类型错误、字段缺失与解码失败均给出受控原因；首选数据损坏不改源重试。
    """
    if not isinstance(item, dict):
        raise ProtocolError("Images 响应的图片项形态不符合预期。")
    b64 = item.get("b64_json")
    if isinstance(b64, str) and b64.strip():
        try:
            raw = base64.b64decode(_clean_base64(b64), validate=True)
        except (binascii.Error, ValueError) as error:
            raise ProtocolError("Images 响应的 b64_json 不是有效 Base64。") from error
        return decode_image_bytes(raw, "Images 图片"), ""
    url = item.get("url")
    if isinstance(item.get("image_url"), dict):
        url = url or (item.get("image_url") or {}).get("url")
    url = url or item.get("output_url") or item.get("download_url")
    if isinstance(url, str) and url.strip():
        try:
            return ("url", api_http.validate_download_url(url.strip())), ""
        except ValueError:
            # URL 解析器的原文（含敏感主机信息）不进入诊断（IMG-15）。
            raise ProtocolError("Images 响应的结果图片地址不合法：已拒绝下载。") from None
    if isinstance(b64, str):
        raise ProtocolError("Images 响应的 b64_json 为空且无图片地址。")
    raise ProtocolError("Images 响应项既无 b64_json 也无图片地址。")


# Chat 文本中的图片标记（IMG-14）：按出现顺序识别，首项为成图来源，其余全部从正文移除。
# Base64 载荷只允许同一行内的空白，行尾即终止，避免吞掉下一行英文正文。
_CHAT_DATA_URI = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/= \t]+")
_CHAT_MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*(https?://[^\s)]+)\s*\)")


def _scan_chat_text(text):
    """把一段文本拆成 (正文, 图片来源列表)；来源按文本偏移排序（IMG-14）。

    data URI、Markdown 图片先按偏移合并（重叠时先出现者优先），剩余文本再逐行识别
    独立成行的裸 URL。裸 URL 只检查 URL 路径的扩展名（查询串不参与判断），保留完整
    URL 供下载。
    """
    spans = []
    for match in _CHAT_DATA_URI.finditer(text):
        spans.append((match.start(), match.end(), match.group(0)))
    for match in _CHAT_MARKDOWN_IMAGE.finditer(text):
        spans.append((match.start(), match.end(), match.group(1)))
    # 裸 URL 按行独立识别：记下有效行在原文中的偏移区间，与其他标记合并排序（IMG-14）。
    line_offset = 0
    for line in text.split("\n"):
        stripped = line.strip()
        if _looks_like_bare_image_url(stripped):
            start = line_offset + line.index(stripped)
            spans.append((start, start + len(stripped), stripped))
        line_offset += len(line) + 1
    spans.sort(key=lambda item: item[0])
    deduplicated = []
    last_end = -1
    for start, end, source in spans:
        if start >= last_end:
            deduplicated.append((start, end, source))
            last_end = end
    pieces = []
    last = 0
    for start, end, _ in deduplicated:
        pieces.append(text[last:start])
        last = end
    pieces.append(text[last:])
    body = "".join(pieces)
    sources = [source for _, _, source in deduplicated]
    return "\n".join(line for line in body.split("\n") if not _looks_like_bare_image_url(line.strip())), sources

_BARE_URL_SCHEME = re.compile(r"^https?://", re.IGNORECASE)
_BARE_URL_PATH_IMAGE = re.compile(r"\.(?:png|jpe?g|webp|gif)$", re.IGNORECASE)


def _looks_like_bare_image_url(line):
    """整行独立且 URL 路径以已支持图片扩展名结尾才成立；查询串与片段不参与扩展名判断。"""
    if not line or not _BARE_URL_SCHEME.match(line):
        return False
    if re.search(r"\s", line):
        return False
    path = urlsplit(line).path
    return bool(_BARE_URL_PATH_IMAGE.search(path))


def _extract_chat_image(result):
    """IMG-14：首条回复中的结构化图片项、data URI、Markdown 图片和独立图片行按原顺序提取。

    字符串与数组项用同一规则扫描；只取第一张明确图片，正文移除所有图片标记、数据和签名地址。
    没有明确图片时返回 (None, text)，由调用方判为失败且不下载。
    """
    choices = result.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise ProtocolError("Chat 响应没有 choices。")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise ProtocolError("Chat 响应缺少 message。")
    content = message.get("content")
    sources = []
    text_parts = []
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("text"), str):
                body, found = _scan_chat_text(item["text"])
                text_parts.append(body)
                sources.extend(found)
                continue
            image_url = item.get("image_url")
            if isinstance(image_url, dict) and isinstance(image_url.get("url"), str) and image_url["url"].strip():
                sources.append(image_url["url"].strip())
            elif isinstance(image_url, str) and image_url.strip():
                sources.append(image_url.strip())
        text = "\n".join(text_parts).strip()
    elif isinstance(content, str):
        text, found = _scan_chat_text(content)
        sources.extend(found)
        text = text.strip()
    else:
        raise ProtocolError("Chat 响应的 content 形态不符合预期。")
    if not sources:
        return None, text
    first = sources[0]
    if first.startswith("data:"):
        return decode_image_bytes(base64.b64decode(_clean_base64(first)), "Chat 图片"), text
    try:
        return ("url", api_http.validate_download_url(first)), text
    except ValueError:
        # URL 解析器的原文（含敏感主机信息）不进入诊断（IMG-15）。
        raise ProtocolError("Chat 响应的图片地址不合法：已拒绝。") from None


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
        if not isinstance(result, dict):
            raise ProtocolError("Images 响应形态不符合预期（应为 JSON 对象）。")
        data_list = result.get("data")
        if not isinstance(data_list, list):
            raise ProtocolError("Images 响应的 data 字段形态不符合预期（应为数组）。")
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


def execute_generation(control, config, prepared):
    """单个生成请求的完整执行：构造 → 发送 → 解析 →（URL 时）隔离下载。

    control 为 BatchControl：发送前最后一次取消检查并登记"已发"；返回 (image_tensor,
    response_text)。网络/协议异常按该项失败上抛，不补发。
    """
    fmt = config["api_format"]
    if fmt == "runninghub-/openapi/v2":
        return _execute_runninghub(control, config, prepared)
    url, body = build_generation_request(config, prepared)
    timeout = config["timeout_seconds"]
    control.cancel_check()
    # 生成创建请求才登记"已发"（IMG-12）：构造在本地完成、不进入传输的失败记为未发。
    with control.generation_request():
        if isinstance(body, dict):
            status, raw = post_json(control, url, config["api_key"], body, timeout)
        elif body[0] == "json":
            status, raw = post_json(control, url, config["api_key"], body[1], timeout)
        else:
            _, fields, files = body
            status, raw = post_multipart(control, url, config["api_key"], fields, files, timeout)
    image, text = parse_generation_response(fmt, status, raw)
    if isinstance(image, tuple):
        control.cancel_check()  # 迟到响应不再启动下载（IMG-11）
        data = download_image_bytes(control, image[1])
        image = decode_image_bytes(data, "下载成图")
    return image, text


def _execute_runninghub(control, config, prepared):
    """RunningHub 创建 → 轮询 → 提取 URL → 下载。上传已在准备阶段按位置完成一次。

    创建响应缺少 taskId 或状态未知时提示"远端结果未知"，绝不重建任务。
    """
    url, payload = build_generation_request(config, prepared)
    control.cancel_check()
    with control.generation_request():
        status, raw = post_json(control, url, config["api_key"], payload, config["timeout_seconds"])
    if status != 200:
        raise ProtocolError(f"RunningHub 任务创建失败（HTTP {status}）；任务可能未创建，请勿自动重试。")
    result = _parse_json(raw, "RunningHub 创建")
    if not isinstance(result, dict):
        raise ProtocolError("RunningHub 创建响应形态不符合预期；远端结果未知，可能已计费，请勿重复提交。")
    task_id = result.get("taskId") or result.get("task_id") or result.get("id")
    if not isinstance(task_id, (str, int)) or isinstance(task_id, bool) or not str(task_id).strip():
        raise ProtocolError("RunningHub 创建响应缺少 taskId；远端结果未知，可能已计费，请勿重复提交。")
    if str(result.get("status") or "").upper() == "FAILED":
        raise ProtocolError("RunningHub 任务创建即失败（服务端报告 FAILED）；可能已计费，不回显远端原因。")
    poll = runninghub_poll(control, config, str(task_id))
    image_url = runninghub_extract_image_url(poll)
    if not image_url:
        raise ProtocolError("RunningHub 终态响应中没有图片地址；任务可能已计费。")
    try:
        safe_url = api_http.validate_download_url(image_url)
    except ValueError:
        raise ProtocolError("RunningHub 终态返回的图片地址不合法；已放弃下载。") from None
    data = download_image_bytes(control, safe_url)
    return decode_image_bytes(data, "RunningHub 成图"), ""
