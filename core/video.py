import base64
import hashlib
import http.client
import io
import json
import logging
import os
import re
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)
API_BASE = "https://api.minimax.cn"
CREATE_PATH = "/v2/video_regeneration"
QUERY_PATH = "/v2/query/video_generation"
POLL_TIMEOUT = 1800
POLL_INTERVAL_DEFAULT = 5
MAX_MEDIA_BYTES = 64 * 1024 * 1024
MAX_POLL_NET_ERRORS = 10


class ConfirmationRequired(RuntimeError):
    pass


class SubmissionResultUnknown(RuntimeError):
    pass


@dataclass(frozen=True)
class Confirmation:
    selected: str
    media_version: str
    pending_queue_id: str
    confirmed: bool = False


class ConfirmationService:
    def __init__(self):
        self._states = {}
        self._lock = threading.RLock()

    def choose(self, workflow_id, execution_node_id, queue_id, selected, video, version, list_index=None):
        if not workflow_id or not execution_node_id or not queue_id:
            raise ValueError("视频确认需要稳定 workflow.id、完整节点执行 ID 和当前 Queue 身份。")
        key = (workflow_id, execution_node_id, list_index)
        with self._lock:
            if video is None:
                self._states.pop(key, None)
                raise ConfirmationRequired(f"所选 {selected} 尚无 VIDEO，不能放行；请连接媒体后再次 Queue。")
            state = self._states.get(key)
            if state is None or state.selected != selected or state.media_version != version:
                self._states[key] = Confirmation(selected, version, queue_id)
                raise ConfirmationRequired(f"视频已选择 {selected}，请确认选择及素材后再次 Queue；该次执行已中断。")
            if not state.confirmed:
                if queue_id == state.pending_queue_id:
                    raise ConfirmationRequired("同一次 Queue 的重入不能确认自己，请在后续 Queue 继续。")
                self._states[key] = Confirmation(selected, version, state.pending_queue_id, True)
            return video, int(selected.rsplit("_", 1)[1])


confirmation_service = ConfirmationService()


def _hash_tensor(digest, tensor):
    import torch

    value = tensor.detach().cpu().contiguous()
    digest.update(str((tuple(value.shape), str(value.dtype))).encode())
    digest.update(memoryview(value.view(torch.uint8).numpy()).cast("B"))


def media_version(video):
    from comfy_api.latest import InputImpl

    if not isinstance(video, InputImpl.VideoFromComponents):
        source = video.get_stream_source()
        if isinstance(source, str) and source.startswith(("http://", "https://")):
            raise ValueError("URL 视频未提供可验证版本，当前不支持确认；请先取得本地 VIDEO 后使用该节点。")
    components = video.get_components()
    digest = hashlib.sha256()
    _hash_tensor(digest, components.images)
    digest.update(str(components.frame_rate).encode())
    if components.audio is not None:
        digest.update(str(components.audio["sample_rate"]).encode())
        _hash_tensor(digest, components.audio["waveform"])
    if components.alpha is not None:
        _hash_tensor(digest, components.alpha)
    digest.update(str(video.get_bit_depth()).encode())
    return digest.hexdigest()


def resolve_api_key(api_key):
    key = api_key.strip() if api_key and api_key.strip() else os.environ.get("MINIMAX_API_KEY", "").strip()
    if not key:
        raise ValueError("API Key 未提供：请填入 api_key 或设置环境变量 MINIMAX_API_KEY。")
    return key


def _checked_media(data, label):
    if len(data) > MAX_MEDIA_BYTES:
        raise ValueError(f"{label}超过旧实现保留的本地 64 MiB 单媒体限制，请压缩后重试。")
    return data


def _data_uri(data, mime):
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def video_api_item(video, role="base_video"):
    # 审查 M7：带 trim/crop 窗口的 VideoFromFile 上传原片字节会与 media_version 的
    # 身份判定不一致（确认门认为已换媒体、实际仍传原片）；显式拒绝，提示先导出窗口。
    if hasattr(video, "get_active_trim_window"):
        start_time, duration = video.get_active_trim_window()
        if start_time or duration:
            raise ValueError(
                f"H3 素材角色 {role} 收到带裁剪窗口（start={start_time}, duration={duration}）的视频；"
                "为保证确认门与上传内容一致，请先导出裁剪后的视频再连接"
            )
    source = video.get_stream_source()
    if isinstance(source, str):
        if source.startswith(("http://", "https://")):
            return {"type": "video_url", "video_url": {"url": source}, "role": role}
        path = Path(source.strip().strip('"').strip("'"))
        with path.open("rb") as stream:
            data = stream.read(MAX_MEDIA_BYTES + 1)
    elif isinstance(source, io.BytesIO):
        data = source.getvalue()
    elif isinstance(source, (bytes, bytearray)):
        data = bytes(source)
    else:
        raise TypeError("无法从标准 VIDEO 的 get_stream_source() 取得本地文件、内存流或 URL。")
    return {
        "type": "video_url",
        "video_url": {"url": _data_uri(_checked_media(data, "视频"), "video/mp4")},
        "role": role,
    }


def image_api_item(image, role="reference_image"):
    import numpy as np
    from PIL import Image

    value = image.cpu() if hasattr(image, "cpu") else image
    pixels = value.numpy()
    if pixels.ndim == 4:
        if pixels.shape[0] > 1:
            logger.info("H3 图片输入有 %s 张，只取第一张。", pixels.shape[0])
        pixels = pixels[0]
    pixels = (np.clip(pixels, 0.0, 1.0) * 255).astype(np.uint8)
    if pixels.ndim == 2:
        pixels = np.stack([pixels] * 3, axis=-1)
    elif pixels.shape[-1] == 4:
        pixels = pixels[..., :3]
    elif pixels.shape[-1] == 1:
        pixels = np.repeat(pixels, 3, axis=-1)
    stream = io.BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG", optimize=True)
    return {
        "type": "image_url",
        "image_url": {"url": _data_uri(_checked_media(stream.getvalue(), "图片"), "image/png")},
        "role": role,
    }


def audio_api_item(audio):
    try:
        import av
    except ImportError as error:
        raise RuntimeError("H3 音频编码需要 PyAV，请按可选视频依赖说明安装。") from error
    waveform = audio["waveform"]
    sample_rate = int(audio["sample_rate"])
    if waveform.dim() == 3:
        waveform = waveform[0]
    waveform = waveform.cpu()
    channels = waveform.shape[0]
    # 声道数守卫（审查 B3）：≥3 声道按 stereo 编码会把交织字节错位重组为损坏音频并
    # 静默发给付费 API；mono/stereo 之外明确拒绝。
    if channels == 1:
        layout = "mono"
    elif channels == 2:
        layout = "stereo"
    else:
        raise ValueError(f"H3 参考音频仅支持 1（mono）或 2（stereo）声道，收到 {channels} 声道；请在上游转换后重试")
    output = io.BytesIO()
    with av.open(output, mode="w", format="mp3") as container:
        stream = container.add_stream("libmp3lame", rate=sample_rate, layout=layout)
        stream.bit_rate = 192000
        frame = av.AudioFrame.from_ndarray(
            waveform.movedim(0, 1).reshape(1, -1).float().numpy(), format="flt", layout=layout
        )
        frame.sample_rate = sample_rate
        frame.pts = 0
        container.mux(stream.encode(frame))
        container.mux(stream.encode(None))
    return {
        "type": "audio_url",
        "audio_url": {"url": _data_uri(_checked_media(output.getvalue(), "音频"), "audio/mpeg")},
        "role": "reference_audio",
    }


def h3_payload(prompt, aigc_watermark, base_video, first_frame=None, images=(), audio=None):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt 必填：必须使用生成 768P 源视频时的最终 prompt。")
    if not isinstance(aigc_watermark, bool):
        raise TypeError("aigc_watermark 必须为布尔值。")
    content = [{"type": "text", "text": prompt.strip()}]
    if first_frame is not None:
        content.append(image_api_item(first_frame, "first_frame"))
    for image in images:
        if image is not None:
            content.append(image_api_item(image))
    if audio is not None:
        content.append(audio_api_item(audio))
    content.append(video_api_item(base_video))
    return {"model": "MiniMax-H3", "content": content, "resolution": "2K", "aigc_watermark": aigc_watermark}


def host_cancel_check():
    from comfy.model_management import throw_exception_if_processing_interrupted

    throw_exception_if_processing_interrupted()


class H3Client:
    def __init__(self, opener=None, clock=None, sleeper=None, cancel_check=None):
        self.opener = opener or urllib.request.urlopen
        self.clock = clock or time.monotonic
        self.sleeper = sleeper or time.sleep
        self.cancel_check = cancel_check or host_cancel_check
        self._download_locks = {}
        self._locks_lock = threading.Lock()

    def request_json(self, method, path, api_key, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            API_BASE + path,
            data=data,
            method=method,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        try:
            with self.opener(request, timeout=60) as response:
                body = response.read().decode("utf-8")
                return response.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"H3 HTTP {error.code}，请核对平台任务状态与参数。") from error

    def submit(self, api_key, payload):
        self.cancel_check()
        try:
            status, body = self.request_json("POST", CREATE_PATH, resolve_api_key(api_key), payload)
        except (urllib.error.URLError, ssl.SSLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            raise SubmissionResultUnknown(
                "H3 POST 结果未知，服务端可能已接收；不会自动再次提交，请先在平台确认任务。"
            ) from error
        task_id = body.get("task_id") if isinstance(body, dict) else None
        if status != 200 or not isinstance(task_id, str) or not task_id.strip():
            raise RuntimeError(f"H3 未返回有效 task_id（HTTP {status}），请先核对平台任务；不要据此自动重发。")
        logger.info("H3 提交返回 task_id=%s。", task_id)
        return task_id

    def wait(self, duration):
        deadline = self.clock() + duration
        while True:
            self.cancel_check()
            remaining = deadline - self.clock()
            if remaining <= 0:
                break
            self.sleeper(min(0.25, remaining))

    def poll(self, api_key, task_id, interval, timeout=POLL_TIMEOUT):
        task_id = normalize_task_id(task_id)
        if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 60:
            raise ValueError("poll_interval 必须为 1～60 秒的整数。")
        deadline = self.clock() + timeout
        failures = 0
        state = "unknown"
        while self.clock() < deadline:
            self.cancel_check()
            try:
                status, body = self.request_json(
                    "GET", QUERY_PATH + "/" + urllib.parse.quote(task_id, safe=""), api_key
                )
            except (
                urllib.error.URLError,
                ssl.SSLError,
                TimeoutError,
                OSError,
                json.JSONDecodeError,
                http.client.IncompleteRead,
            ) as error:
                failures += 1
                logger.warning("H3 查询网络异常（连续第 %s 次）：%s；远端任务可能继续执行。", failures, error)
                if failures >= MAX_POLL_NET_ERRORS:
                    raise RuntimeError(f"H3 查询连续 {failures} 次网络失败；可用已有 task_id 稍后续查。") from error
                self.wait(min(3, max(0, deadline - self.clock())))
                continue
            failures = 0
            if status != 200 or not isinstance(body, dict):
                raise RuntimeError(f"H3 查询响应不符合协议（HTTP {status}）。")
            base_response = body.get("base_resp")
            if isinstance(base_response, dict) and base_response.get("status_code") not in (0, None):
                raise RuntimeError("H3 查询返回业务错误，请用已有 task_id 在平台核对。")
            if body.get("error"):
                raise RuntimeError("H3 查询返回错误，请用已有 task_id 在平台核对。")
            task = body["task"] if isinstance(body.get("task"), dict) else body
            state = task.get("status", "unknown")
            logger.info("H3 task_id=%s 状态=%s。", task_id, state)
            if state == "succeeded":
                return task
            if state in ("failed", "cancelled"):
                raise RuntimeError(f"H3 任务状态为 {state}。")
            self.wait(min(interval, max(0, deadline - self.clock())))
        raise TimeoutError(f"H3 查询超过 {timeout} 秒，最后状态 {state}；本地停止不代表远端取消。")

    def download(self, url, task_id, output_directory, validator=None):
        task_id = normalize_task_id(task_id)
        safe_name = (
            task_id if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", task_id) else hashlib.sha256(task_id.encode()).hexdigest()
        )
        output_directory = Path(output_directory)
        output_directory.mkdir(parents=True, exist_ok=True)
        destination = output_directory / f"h3_2k_{safe_name}.mp4"
        marker = destination.with_suffix(".complete.json")
        with self._locks_lock:
            lock = self._download_locks.setdefault(str(destination.resolve()), threading.Lock())
        with lock:
            if _complete_download(destination, marker, task_id):
                self.cancel_check()
                return destination
            file_descriptor, temporary_name = tempfile.mkstemp(
                prefix=".h3-download-", suffix=".mp4", dir=output_directory
            )
            temporary = Path(temporary_name)
            marker_temporary = temporary.with_suffix(".json")
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "ComfyUI-MediaToolkit/1.0"})
                digest = hashlib.sha256()
                size = 0
                with os.fdopen(file_descriptor, "wb") as stream:
                    with self.opener(request, timeout=600) as response:
                        expected = response.headers.get("Content-Length")
                        for chunk in iter(lambda: response.read(1024 * 1024), b""):
                            self.cancel_check()
                            stream.write(chunk)
                            size += len(chunk)
                            digest.update(chunk)
                        if expected is not None and size != int(expected):
                            raise RuntimeError("H3 视频下载长度不完整，未发布成品。")
                    stream.flush()
                    os.fsync(stream.fileno())
                if not size:
                    raise RuntimeError("H3 视频下载为空，未发布成品。")
                (validator or validate_video_file)(temporary)
                self.cancel_check()
                marker_temporary.write_text(
                    json.dumps({"task_id": task_id, "size": size, "sha256": digest.hexdigest()}), encoding="utf-8"
                )
                os.replace(temporary, destination)
                os.replace(marker_temporary, marker)
                logger.info("H3 视频已保存：%s。", destination)
                return destination
            finally:
                temporary.unlink(missing_ok=True)
                marker_temporary.unlink(missing_ok=True)
                # 审查 L2：锁条目按目标路径只增不删；并发下载结束后清理，避免长驻进程缓慢泄漏。
                with self._locks_lock:
                    self._download_locks.pop(str(destination.resolve()), None)

    def fetch(self, api_key, task_id, interval, output_directory=None):
        import folder_paths
        from comfy_api.latest import InputImpl

        task_id = normalize_task_id(task_id)
        result = self.poll(resolve_api_key(api_key), task_id, interval)
        content = result.get("content")
        url = content.get("url") if isinstance(content, dict) else content if isinstance(content, str) else None
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise RuntimeError("H3 完成响应缺少有效视频 URL。")
        destination = Path(output_directory) if output_directory else Path(folder_paths.get_output_directory())
        output = self.download(url, task_id, destination)
        return InputImpl.VideoFromFile(str(output)), task_id, json.dumps(result, ensure_ascii=False, indent=2)


def normalize_task_id(task_id):
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("task_id 必填，请连接提交输出或粘贴已有任务 ID。")
    return task_id.strip()


def _complete_download(destination, marker, task_id):
    try:
        record = json.loads(marker.read_text(encoding="utf-8"))
        if record["task_id"] != task_id or destination.stat().st_size != record["size"]:
            return False
        digest = hashlib.sha256()
        with destination.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == record["sha256"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        logger.debug("H3 缓存标记读取或校验失败，按未命中重新下载：%s（%s）", marker, error)
        return False


def validate_video_file(path):
    try:
        import av
    except ImportError as error:
        raise RuntimeError("H3 视频文件检查需要 PyAV，请安装可选视频依赖。") from error
    with av.open(str(path)) as container:
        if not container.streams.video or next(container.decode(video=0), None) is None:
            raise RuntimeError("H3 下载文件不含可解码的视频帧，未发布成品。")


h3_client = H3Client()

