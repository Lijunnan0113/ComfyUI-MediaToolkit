import base64
import io
import json
import os
import ssl
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from urllib.error import URLError

import pytest
import torch
from comfy_api.latest import InputImpl, Types
from mediatoolkit.core import video
from PIL import Image


class Response:
    def __init__(self, body=b"video-bytes", length=None, status=200):
        self._buffer = io.BytesIO(body)
        self.status = status
        self.headers = {"Content-Length": str(length if length is not None else len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, amount=None):
        return self._buffer.read(amount) if amount is not None else self._buffer.read()


class Clock:
    def __init__(self):
        self.time = 0

    def __call__(self):
        return self.time

    def sleep(self, duration):
        self.time += duration


def client(opener):
    clock = Clock()
    return video.H3Client(opener=opener, clock=clock, sleeper=clock.sleep, cancel_check=lambda: None)


def test_submit_preserves_endpoint_payload_and_does_not_poll(caplog):
    requests = []

    def opener(request, timeout):
        requests.append(request)
        return Response(json.dumps({"task_id": "task-1"}).encode())

    service = client(opener)
    payload = video.h3_payload("  final prompt  ", False, InputImpl.VideoFromFile(io.BytesIO(b"base-video")))
    assert service.submit("secret-key", payload) == "task-1"
    assert len(requests) == 1
    assert requests[0].get_method() == "POST"
    assert requests[0].full_url == "https://api.minimax.cn/v2/video_regeneration"
    assert json.loads(requests[0].data) == {
        "model": "MiniMax-H3",
        "resolution": "2K",
        "aigc_watermark": False,
        "content": [
            {"type": "text", "text": "final prompt"},
            {
                "type": "video_url",
                "role": "base_video",
                "video_url": {"url": "data:video/mp4;base64," + base64.b64encode(b"base-video").decode()},
            },
        ],
    }
    assert "secret-key" not in caplog.text


def legacy_h3_baseline():
    source = Path(os.environ.get("MEDIATOOLKIT_LEGACY_SOURCE", str(Path(__file__).resolve().parents[3] / "CHW"))) / "h3_2k_regen_node.py"
    if not source.is_file():
        pytest.skip("旧来源目录未提供，当前仅执行冻结契约测试。")
    spec = spec_from_file_location("legacy_h3_baseline", source)
    legacy = module_from_spec(spec)
    spec.loader.exec_module(legacy)
    return legacy


def test_payload_matches_legacy_valid_text_and_first_frame_branches():
    legacy = legacy_h3_baseline()
    source_video = InputImpl.VideoFromFile(io.BytesIO(b"base-video"))
    image = torch.tensor([[[[0.1, 0.5, 1.0, 0.0]]]], dtype=torch.float32)
    actual = video.h3_payload("same prompt", True, source_video, first_frame=image)
    assert actual["content"] == [
        {"type": "text", "text": "same prompt"},
        legacy._image_input_to_api_item(image, "first_frame"),
        legacy._video_input_to_api_item(source_video, "base_video"),
    ]


def test_image_encoding_preserves_first_frame_quantization_and_rgba_drop():
    images = torch.tensor([[[[0.1, 0.5, 1.0, 0.0]]], [[[1.0, 0.0, 0.0, 1.0]]]])
    item = video.image_api_item(images)
    encoded = item["image_url"]["url"].split(",", 1)[1]
    pixel = Image.open(io.BytesIO(base64.b64decode(encoded))).getpixel((0, 0))
    assert pixel == (25, 127, 255)
    assert item["role"] == "reference_image"


def test_reference_roles_order_and_optional_media(monkeypatch):
    monkeypatch.setattr(video, "audio_api_item", lambda _: {"role": "reference_audio", "type": "audio_url"})
    image = torch.zeros(1, 1, 1, 3)
    payload = video.h3_payload(
        "prompt",
        False,
        InputImpl.VideoFromFile("https://example.invalid/video.mp4"),
        images=(image, None, image, None),
        audio={},
    )
    assert [item.get("role") for item in payload["content"]] == [
        None,
        "reference_image",
        "reference_image",
        "reference_audio",
        "base_video",
    ]


def test_post_result_unknown_is_not_retried():
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise URLError("network failure")

    with pytest.raises(video.SubmissionResultUnknown, match="可能已接收"):
        client(opener).submit("key", {})
    assert len(calls) == 1


def test_get_transient_network_failures_retry_within_limit():
    calls = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) < 3:
            raise ssl.SSLError("transient")
        return Response(
            json.dumps({"task": {"status": "succeeded", "content": {"url": "https://example.invalid/video"}}}).encode()
        )

    service = client(opener)
    assert service.poll("key", "task /1", 5)["status"] == "succeeded"
    assert len(calls) == 3
    assert calls[-1].get_method() == "GET"
    assert calls[-1].full_url.endswith("/task%20%2F1")


def test_get_failure_limit_and_timeout_do_not_post():
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise URLError("offline")

    with pytest.raises(RuntimeError, match="10 次"):
        client(opener).poll("key", "task-1", 5)
    assert len(calls) == 10
    assert all(request.get_method() == "GET" for request in calls)
    service = client(lambda *args, **kwargs: Response(b'{"status":"processing"}'))
    with pytest.raises(TimeoutError, match="本地停止不代表远端取消"):
        service.poll("key", "task-1", 5, timeout=2)


def test_download_failed_length_keeps_existing_file_and_cleans_temp(tmp_path):
    destination = tmp_path / "h3_2k_task-1.mp4"
    destination.write_bytes(b"old-complete-file")
    service = client(lambda *args, **kwargs: Response(b"partial", length=100))
    with pytest.raises(RuntimeError, match="不完整"):
        service.download("https://example.invalid/video", "task-1", tmp_path, validator=lambda _: None)
    assert destination.read_bytes() == b"old-complete-file"
    assert not list(tmp_path.glob(".h3-download-*"))
    assert not destination.with_suffix(".complete.json").exists()


def test_download_uses_digest_receipt_and_rejects_nonempty_or_tampered_cache(tmp_path):
    calls = []

    def opener(*args, **kwargs):
        calls.append(1)
        return Response(b"complete-video")

    service = client(opener)
    destination = tmp_path / "h3_2k_task-1.mp4"
    destination.write_bytes(b"nonempty-unverified")
    first = service.download("https://example.invalid/video", "task-1", tmp_path, validator=lambda _: None)
    assert first.read_bytes() == b"complete-video"
    second = service.download("https://example.invalid/video", "task-1", tmp_path, validator=lambda _: None)
    assert second == first
    assert len(calls) == 1
    first.write_bytes(b"corrupted-video")
    service.download("https://example.invalid/video", "task-1", tmp_path, validator=lambda _: None)
    assert len(calls) == 2


def test_same_task_concurrent_download_is_serialized_in_process(tmp_path):
    calls = []

    def opener(*args, **kwargs):
        calls.append(1)
        return Response()

    service = client(opener)
    with ThreadPoolExecutor(max_workers=4) as executor:
        outputs = list(
            executor.map(
                lambda _: service.download(
                    "https://example.invalid/video", "../../unsafe", tmp_path, validator=lambda _: None
                ),
                range(4),
            )
        )
    assert len(calls) == 1
    assert len(set(outputs)) == 1
    assert outputs[0].parent == tmp_path


def test_download_cancel_does_not_publish_or_leave_partial_files(tmp_path):
    class Cancelled(Exception):
        pass

    checks = []

    def cancel():
        checks.append(1)
        if len(checks) == 2:
            raise Cancelled()

    service = video.H3Client(opener=lambda *args, **kwargs: Response(), cancel_check=cancel)
    with pytest.raises(Cancelled):
        service.download("https://example.invalid/video", "task-1", tmp_path, validator=lambda _: None)
    assert list(tmp_path.iterdir()) == []


def test_confirmation_needs_later_queue_and_preserves_original_object():
    service = video.ConfirmationService()
    chosen = object()
    with pytest.raises(video.ConfirmationRequired):
        service.choose("workflow", "node", "queue-1", "video_1", chosen, "v1")
    with pytest.raises(video.ConfirmationRequired, match="重入"):
        service.choose("workflow", "node", "queue-1", "video_1", chosen, "v1")
    assert service.choose("workflow", "node", "queue-2", "video_1", chosen, "v1") == (chosen, 1)
    assert service.choose("workflow", "node", "queue-3", "video_1", chosen, "v1") == (chosen, 1)


def test_confirmation_invalidates_on_change_missing_and_other_workflow():
    service = video.ConfirmationService()
    chosen = object()
    with pytest.raises(video.ConfirmationRequired):
        service.choose("w1", "node", "q1", "video_1", chosen, "v1")
    service.choose("w1", "node", "q2", "video_1", chosen, "v1")
    for workflow_id, selected, version in [("w1", "video_2", "v1"), ("w1", "video_2", "v2"), ("w2", "video_2", "v2")]:
        with pytest.raises(video.ConfirmationRequired):
            service.choose(workflow_id, "node", "q3", selected, chosen, version)
    for queue in ("q4", "q5"):
        with pytest.raises(video.ConfirmationRequired, match="不能放行"):
            service.choose("w1", "node", queue, "video_2", None, None)


def test_confirmation_same_queue_concurrent_calls_never_confirm_each_other():
    service = video.ConfirmationService()
    chosen = object()

    def execute(_):
        with pytest.raises(video.ConfirmationRequired):
            service.choose("w1", "node", "q1", "video_1", chosen, "v1")

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(execute, range(8)))
    assert service.choose("w1", "node", "q2", "video_1", chosen, "v1") == (chosen, 1)


def test_media_identity_changes_with_frames_audio_rate_and_crop():
    frames = torch.zeros(2, 8, 8, 3)
    first = InputImpl.VideoFromComponents(Types.VideoComponents(frames, Fraction(24)))
    recreated = InputImpl.VideoFromComponents(Types.VideoComponents(frames.clone(), Fraction(24)))
    assert video.media_version(first) == video.media_version(recreated)
    changed = InputImpl.VideoFromComponents(Types.VideoComponents(frames + 0.1, Fraction(24)))
    assert video.media_version(first) != video.media_version(changed)
    assert video.media_version(first) != video.media_version(first.as_cropped(0, 0, 4, 4))
    audio = {"waveform": torch.zeros(1, 1, 480), "sample_rate": 48000}
    audible = InputImpl.VideoFromComponents(Types.VideoComponents(frames, Fraction(24), audio))
    assert video.media_version(first) != video.media_version(audible)


def test_url_media_identity_refuses_unverified_version_without_network():
    with pytest.raises(ValueError, match="URL 视频"):
        video.media_version(InputImpl.VideoFromFile("https://example.invalid/video"))


def test_audio_encoding_keeps_mp3_192k_and_first_batch():
    import av

    audio = {"waveform": torch.zeros(2, 1, 4800), "sample_rate": 48000}
    item = video.audio_api_item(audio)
    encoded = base64.b64decode(item["audio_url"]["url"].split(",", 1)[1])
    with av.open(io.BytesIO(encoded)) as container:
        assert container.format.name == "mp3"
        assert len(container.streams.audio) == 1
        assert container.streams.audio[0].sample_rate == 48000
    assert item["role"] == "reference_audio"


def test_audio_encoding_rejects_more_than_two_channels():
    """B3 回归（2026-12-11）：≥3 声道须 ValueError，不得按 stereo 错编码后发外部 API。

    ComfyUI AUDIO 约定 waveform 为 (B, C, N)，声道在 dim 1。
    """
    audio = {"waveform": torch.zeros(1, 3, 4800), "sample_rate": 48000}
    with pytest.raises(ValueError, match="声道"):
        video.audio_api_item(audio)
    with pytest.raises(ValueError, match="声道"):
        video.audio_api_item({"waveform": torch.zeros(1, 6, 4800), "sample_rate": 48000})


def test_fetch_orchestrates_poll_download_and_wraps_video(tmp_path, monkeypatch):
    """M22（2026-12-11）：fetch 编排层零覆盖——成功路径返回三元组，缺 URL 报错。"""
    service = client(
        lambda request, timeout: Response(
            json.dumps({"task": {"status": "succeeded", "content": {"url": "https://cdn.example.invalid/v.mp4"}}}).encode()
        )
    )
    # 最小 MP4 由 validator 校验；用假 validator 绕过，专注编排逻辑。
    monkeypatch.setattr(video, "validate_video_file", lambda path: None)
    output_path = service.fetch("key", "task-1", 5, output_directory=tmp_path)
    wrapped, task_id, status_json = output_path
    assert task_id == "task-1"
    assert wrapped.get_stream_source() == str(tmp_path / "h3_2k_task-1.mp4")
    assert json.loads(status_json)["status"] == "succeeded"


def test_fetch_rejects_missing_or_non_http_url(tmp_path):
    service = client(
        lambda request, timeout: Response(json.dumps({"task": {"status": "succeeded", "content": {}}}).encode())
    )
    with pytest.raises(RuntimeError, match="URL"):
        service.fetch("key", "task-1", 5, output_directory=tmp_path)


def test_video_api_item_rejects_trimmed_or_cropped_window():
    """M7（2026-12-11）：带 trim 窗口的 VIDEO 须明确拒绝，不按原片字节上传。"""
    trimmed = InputImpl.VideoFromFile(io.BytesIO(b"base-video"), start_time=2.0, duration=3.0)
    with pytest.raises(ValueError, match="裁剪窗口"):
        video.video_api_item(trimmed)
    # 无窗口路径不受影响（URL 直传分支）
    passthrough = video.video_api_item(InputImpl.VideoFromFile("https://example.invalid/v.mp4"))
    assert passthrough["video_url"]["url"] == "https://example.invalid/v.mp4"


def test_whitespace_api_key_falls_back_to_environment(monkeypatch):
    legacy = legacy_h3_baseline()
    monkeypatch.setenv("MINIMAX_API_KEY", " env-key ")
    for node_key in (None, "", "   "):
        assert video.resolve_api_key(node_key) == legacy._get_api_key(node_key) == "env-key"
    assert video.resolve_api_key(" node-key ") == legacy._get_api_key(" node-key ") == "node-key"
    monkeypatch.setenv("MINIMAX_API_KEY", "   ")
    with pytest.raises(ValueError):
        legacy._get_api_key("   ")
    with pytest.raises(ValueError):
        video.resolve_api_key("   ")


def test_invalid_json_post_is_reported_unknown_without_retry():
    calls = []

    def opener(*args, **kwargs):
        calls.append(1)
        return Response(b"not-json")

    with pytest.raises(video.SubmissionResultUnknown):
        client(opener).submit("key", {})
    assert len(calls) == 1


def test_submit_rejects_non_200_or_missing_task_id_without_retry():
    """审计 T5：HTTP 失败形态须逐分支覆盖——status≠200 与缺 task_id 不自动重发。"""
    calls = []
    service = client(
        lambda *args, **kwargs: (calls.append(1), Response(json.dumps({"task_id": "task-1"}).encode(), status=500))[1]
    )
    with pytest.raises(RuntimeError, match="未返回有效 task_id（HTTP 500）"):
        service.submit("key", {})
    assert len(calls) == 1  # 不自动重试

    calls.clear()
    service = client(lambda *args, **kwargs: (calls.append(1), Response(b'{"base_resp": {"status_code": 1004}}'))[1])
    with pytest.raises(RuntimeError, match="未返回有效 task_id"):
        service.submit("key", {})
    assert len(calls) == 1


def test_request_json_wraps_http_error_with_status_code():
    """审计 T5：HTTPError（4xx/5xx）须转译为带状态码的中文 RuntimeError。"""
    import urllib.error

    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", hdrs=None, fp=None)

    with pytest.raises(RuntimeError, match="H3 HTTP 429"):
        client(opener).submit("key", {})


def test_poll_rejects_invalid_interval_before_any_request():
    calls = []

    def opener(*args, **kwargs):
        calls.append(1)
        return Response()

    service = client(opener)
    for bad_interval in (0, 61, 2.5, True, "5"):
        with pytest.raises(ValueError, match="poll_interval"):
            service.poll("key", "task-1", bad_interval)
    assert calls == []  # 校验在任何请求前完成


def test_poll_reports_protocol_business_and_task_failures():
    """审计 T5：status≠200、base_resp 业务错误、error 字段、failed/cancelled 任务状态。

    注：非 JSON body 走 JSONDecodeError → 网络重试路径（单列于既有重试测试）；
    status≠200 协议分支用可解析 JSON 触发。
    """
    cases = [
        (Response(b'{"unexpected": 1}', status=418), "响应不符合协议（HTTP 418）"),
        (Response(json.dumps({"base_resp": {"status_code": 1004}}).encode()), "业务错误"),
        (Response(json.dumps({"error": "quota exceeded"}).encode()), "查询返回错误"),
        (Response(json.dumps({"task": {"status": "failed"}}).encode()), "任务状态为 failed"),
        (Response(json.dumps({"task": {"status": "cancelled"}}).encode()), "任务状态为 cancelled"),
    ]
    for response, expected in cases:
        with pytest.raises(RuntimeError, match=expected):
            client(lambda *args, **kwargs: response).poll("key", "task-1", 5)


def test_normalize_task_id_rejects_empty():
    with pytest.raises(ValueError, match="task_id 必填"):
        video.normalize_task_id("   ")
    with pytest.raises(ValueError, match="task_id 必填"):
        video.normalize_task_id("")


def test_checked_media_enforces_64mib_limit():
    """审计 C1（F7）：单媒体 64 MiB 上限拒绝分支零覆盖。"""
    oversized = b"x" * (video.MAX_MEDIA_BYTES + 1)
    with pytest.raises(ValueError, match="64 MiB"):
        video._checked_media(oversized, "基础视频")
    exact = b"x" * video.MAX_MEDIA_BYTES
    assert video._checked_media(exact, "基础视频") is exact


def test_file_media_projection_identity_detects_same_source_crop_and_trim(tmp_path):
    import av
    import numpy as np

    path = tmp_path / "small.mp4"
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("libx264", rate=24)
        stream.width = 32
        stream.height = 32
        stream.pix_fmt = "yuv420p"
        for index in range(4):
            pixels = np.full((32, 32, 3), index * 50, dtype=np.uint8)
            pixels[:, 16:] = np.minimum(pixels[:, 16:].astype(int) + 20, 255).astype(np.uint8)
            frame = av.VideoFrame.from_ndarray(pixels, format="rgb24")
            container.mux(stream.encode(frame))
        container.mux(stream.encode(None))
    video.validate_video_file(path)
    full = InputImpl.VideoFromFile(str(path))
    cropped = full.as_cropped(0, 0, 16, 16)
    trimmed = full.as_trimmed(start_time=1 / 24, duration=2 / 24)
    assert full.get_stream_source() == cropped.get_stream_source() == trimmed.get_stream_source()
    assert video.media_version(full) != video.media_version(cropped)
    assert video.media_version(full) != video.media_version(trimmed)


def test_wait_clock_crossing_deadline_never_sleeps_negative_duration():
    ticks = iter([0.0, 0.1, 0.3, 0.4])
    sleeps = []
    service = video.H3Client(clock=lambda: next(ticks), sleeper=sleeps.append, cancel_check=lambda: None)
    service.wait(0.25)
    assert sleeps == [0.15]
    assert all(duration > 0 for duration in sleeps)
