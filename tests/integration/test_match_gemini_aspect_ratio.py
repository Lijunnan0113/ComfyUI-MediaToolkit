"""GA-01 至 GA-03，固定 SDK 列表调度和 Gemini 离线请求。"""

import asyncio
import base64
import json
from io import BytesIO

import pytest
import torch
from mediatoolkit.core.api_protocols import GEMINI_RATIOS
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI
from mediatoolkit.nodes.image.match_gemini_aspect_ratio import MatchGeminiAspectRatio
from PIL import Image

from .api_pipeline_support import GREEN, RED, FakeResponse, RecordingTransport
from .test_api_pipeline_a import gemini_ok, run_node, tensor_from_color
from .test_photoshop_selection import _load_official_execution_functions, _run_sdk_node


def _match_slot(images):
    map_node, _, get_output = _load_official_execution_functions()
    returns, slots = _run_sdk_node(map_node, get_output, "match", MatchGeminiAspectRatio, {"image": images})
    assert len(returns) == 1
    slot, = slots
    assert len(slot) == 1 and isinstance(slot[0], str)
    return slot


@pytest.mark.parametrize("label", [item for item in GEMINI_RATIOS if item != "auto"])
def test_all_fixed_ratios_reach_gemini_without_sending_the_target_image(label):
    width, height = map(int, label.split(":"))
    # meta 张量只有形状，读取像素或转到 CPU 都会报错。
    images = [torch.empty((2, height * k, width * k, 4), device="meta") for k in (1, 137)]
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, aspect_ratio=_match_slot(images))
    assert len(transport.calls) == 1
    body, = transport.bodies("generateContent")
    request = json.loads(body)
    assert request["generationConfig"]["imageConfig"] == {"aspectRatio": label, "imageSize": "2K"}
    assert len(request["contents"][0]["parts"]) == 1


@pytest.mark.parametrize(
    "width,height,expected",
    [
        (1170, 2532, "9:16"), (3000, 1000, "21:9"), (1000, 3000, "1:4"),
        (2048, 1024, "16:9"), (1000, 1400, "3:4"),
        (374, 1000, "1:4"), (375, 1000, "9:16"), (376, 1000, "9:16"),
    ],
)
def test_nearest_ratio_and_exact_geometric_tie(width, height, expected):
    image = torch.empty((1, height, width, 3), device="meta")
    assert MatchGeminiAspectRatio.execute(image).result == (expected,)


@pytest.mark.parametrize("batch", [False, True], ids=["list", "batch"])
@pytest.mark.parametrize(("model", "resolution"), [
    ("gemini-nano-banana-2.1", "2K"), ("gemini-nano-banana-3", "8K"), ("gemini_3.1_flash", "512"),
])
def test_single_request_keeps_both_references(batch, model, resolution):
    sizes = [(12, 16), (12, 16) if batch else (18, 24)]
    pair = [tensor_from_color(color, size) for color, size in zip((RED, GREEN), sizes)]
    images = [torch.cat(pair)] if batch else pair
    slot = _match_slot(images)
    assert slot == ["3:4"]
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, model=[model], resolution=[resolution], aspect_ratio=slot, images={"image_1": images})
    assert len(transport.calls) == 1
    body, = transport.bodies("generateContent")
    request = json.loads(body)
    assert request["generationConfig"]["imageConfig"] == {"aspectRatio": "3:4", "imageSize": resolution}
    refs = request["contents"][0]["parts"][1:]
    assert len(refs) == 2
    for part, size, color in zip(refs, sizes, (RED, GREEN)):
        with Image.open(BytesIO(base64.b64decode(part["inlineData"]["data"]))) as image:
            assert image.size == size
            assert image.tobytes() == bytes(color) * (size[0] * size[1])


def test_pro_rejects_linked_extreme_ratio_before_generation():
    transport = RecordingTransport()
    slot = _match_slot([tensor_from_color(RED, (8, 1))])
    assert slot == ["8:1"]
    with pytest.raises(ValueError, match="画面比例"):
        run_node(transport, model=["gemini_3_pro"], aspect_ratio=slot)
    assert not transport.calls


def test_different_shapes_can_agree_but_conflicting_ratios_stop_before_generation():
    red = tensor_from_color(RED, (16, 9))
    assert _match_slot([red, tensor_from_color(GREEN, (17, 9))]) == ["16:9"]
    transport = RecordingTransport()
    with pytest.raises(ValueError, match="基准图"):
        run_node(transport, aspect_ratio=_match_slot([red, tensor_from_color(GREEN, (9, 16))]))
    assert not transport.calls


@pytest.mark.parametrize(
    "images",
    [
        [], [None], [torch.empty(1, 4, 4, 3), "image"], [torch.empty(2, 3, 4)],
        [torch.empty(0, 2, 2, 3)], [torch.empty(1, 0, 2, 3)], [torch.empty(1, 2, 0, 3)],
        [torch.empty(1, 2, 2, 1)], [torch.empty(1, 2, 2, 5)],
    ],
)
def test_bad_input_stops_with_a_chinese_error(images):
    with pytest.raises(ValueError, match="图像"):
        _match_slot(images)


def test_requeue_after_cancel_failure_and_same_ratio_source_change():
    from tests.unit.test_video_ancestor_cache import Fingerprints, Graph, official_cache_types

    keys, cache_type = official_cache_types(extra_nodes={"Match": MatchGeminiAspectRatio, "API": GenerateImageByAPI})
    cache = cache_type(keys)
    transport = RecordingTransport(("generateContent", [FakeResponse(401, {}), gemini_ok()]))

    def enqueue(width):
        graph = Graph({
            "source": {"class_type": "Source", "inputs": {"width": width, "height": 9}},
            "match": {"class_type": "Match", "inputs": {"image": ["source", 0]}},
            "api": {"class_type": "API", "inputs": {"aspect_ratio": ["match", 0]}},
        })
        asyncio.run(cache.set_prompt(graph, ["source", "match", "api"], Fingerprints(1)))
        cache.clean_unused()
        if cache.get_local("match") is None:
            cache.set_local("match", _match_slot([tensor_from_color(RED, (width, 9))]))
        if cache.get_local("api") is None:
            cache.set_local("api", run_node(transport, aspect_ratio=cache.get_local("match")))

    def cancel():
        raise InterruptedError()

    transport.cancel_hooks.append(cancel)
    with pytest.raises(InterruptedError):
        enqueue(16)
    assert not transport.calls
    transport.cancel_hooks.clear()
    with pytest.raises(RuntimeError, match="401"):
        enqueue(16)
    assert len(transport.calls) == 1
    enqueue(16)
    assert len(transport.calls) == 2
    enqueue(16)
    assert len(transport.calls) == 2
    # 基准图变化会使下游缓存失效，即便两张图都匹配 16:9。
    enqueue(17)
    assert len(transport.calls) == 3
    for body in transport.bodies("generateContent"):
        assert json.loads(body)["generationConfig"]["imageConfig"]["aspectRatio"] == "16:9"
