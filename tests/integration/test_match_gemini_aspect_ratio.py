"""GA-01 至 GA-05，固定 SDK 列表调度和 Gemini 离线请求。"""

import asyncio
import base64
import json
import runpy
from io import BytesIO
from unittest.mock import patch

import pytest
import torch
from mediatoolkit.core import api_protocols
from mediatoolkit.core.api_protocols import GEMINI_RATIOS
from mediatoolkit.core.image_resize import GEMINI_CROP_SIZES
from mediatoolkit.nodes.image import match_gemini_aspect_ratio as matcher
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI
from mediatoolkit.nodes.image.match_gemini_aspect_ratio import MatchGeminiAspectRatio
from mediatoolkit.nodes.workflow.max_int import MaxIntegers
from PIL import Image

from ..unit.test_image_resize import EXPECTED_RESOLUTIONS
from .api_pipeline_support import GREEN, RED, FakeResponse, RecordingTransport
from .test_api_pipeline_a import gemini_ok, run_node, tensor_from_color
from .test_photoshop_selection import _load_official_execution_functions, _run_sdk_node


def _match_slots(images, **inputs):
    map_node, _, get_output = _load_official_execution_functions()
    returns, slots = _run_sdk_node(map_node, get_output, "match", MatchGeminiAspectRatio, {"image": images, **inputs})
    assert len(returns) == 1
    ratio, width, height = slots
    assert len(ratio) == len(width) == len(height) == 1
    assert isinstance(ratio[0], str) and type(width[0]) is type(height[0]) is int
    return slots


@pytest.mark.parametrize("label", [item for item in GEMINI_RATIOS if item != "auto"])
def test_all_fixed_ratios_reach_gemini_without_sending_the_target_image(label):
    width, height = map(int, label.split(":"))
    # meta 张量只有形状，读取像素或转到 CPU 都会报错。
    images = [torch.empty((2, height * k, width * k, 4), device="meta") for k in (1, 137)]
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, aspect_ratio=_match_slots(images)[0])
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
    assert MatchGeminiAspectRatio.execute(image).result[0] == expected


def test_old_prompt_gives_two_scalar_int_inputs_without_running_resize_auto():
    portrait = torch.empty(1, 2532, 1170, 3, device="meta")
    ratio, width, height = _match_slots([portrait])
    assert (ratio, width, height) == (["9:16"], [1536], [2752])
    map_node, _, get_output = _load_official_execution_functions()
    returns, outputs = _run_sdk_node(map_node, get_output, "consumer", MaxIntegers, {"a": width, "b": height})
    assert len(returns) == 1 and outputs == [[2752]]
    # 按 3:4 直接查表，不能再走尺寸适配的 auto (2k)，后者会选中 2:3。
    image = torch.empty(1, 1400, 1000, 3, device="meta")
    assert MatchGeminiAspectRatio.execute(image).result == ("3:4", 1792, 2400)


@pytest.mark.parametrize("batch", [False, True], ids=["list", "batch"])
@pytest.mark.parametrize(("model", "resolution"), [
    ("gemini-nano-banana-2.1", "2K"), ("gemini-nano-banana-3", "8K"), ("gemini_3.1_flash", "512"),
])
def test_single_request_keeps_both_references(batch, model, resolution):
    sizes = [(12, 16), (12, 16) if batch else (18, 24)]
    pair = [tensor_from_color(color, size) for color, size in zip((RED, GREEN), sizes)]
    images = [torch.cat(pair)] if batch else pair
    slot, width, height = _match_slots(images)
    assert (slot, width, height) == (["3:4"], [1792], [2400])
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
    slot = _match_slots([tensor_from_color(RED, (8, 1))])[0]
    assert slot == ["8:1"]
    with pytest.raises(ValueError, match="画面比例"):
        run_node(transport, model=["gemini_3_pro"], aspect_ratio=slot)
    assert not transport.calls


def test_different_shapes_can_agree_but_conflicting_ratios_stop_before_generation():
    red = tensor_from_color(RED, (16, 9))
    assert _match_slots([red, tensor_from_color(GREEN, (17, 9))])[0] == ["16:9"]
    transport = RecordingTransport()
    with pytest.raises(ValueError, match="基准图"):
        run_node(transport, aspect_ratio=_match_slots([red, tensor_from_color(GREEN, (9, 16))])[0])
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
        _match_slots(images)


def test_requeue_after_cancel_failure_and_same_ratio_source_change():
    from tests.unit.test_video_ancestor_cache import Fingerprints, Graph, official_cache_types

    keys, cache_type = official_cache_types(extra_nodes={"Match": MatchGeminiAspectRatio, "API": GenerateImageByAPI})
    cache = cache_type(keys)
    transport = RecordingTransport(("generateContent", [FakeResponse(401, {}), gemini_ok()]))

    def enqueue(width, resolution="2K"):
        graph = Graph({
            "source": {"class_type": "Source", "inputs": {"width": width, "height": 9}},
            "match": {"class_type": "Match", "inputs": {"image": ["source", 0], "resolution": resolution}},
            "api": {"class_type": "API", "inputs": {"aspect_ratio": ["match", 0]}},
        })
        asyncio.run(cache.set_prompt(graph, ["source", "match", "api"], Fingerprints(1)))
        cache.clean_unused()
        if cache.get_local("match") is None:
            cache.set_local("match", _match_slots([tensor_from_color(RED, (width, 9))], resolution=[resolution]))
        if cache.get_local("api") is None:
            cache.set_local("api", run_node(transport, aspect_ratio=cache.get_local("match")[0]))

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
    enqueue(17, "4K")
    assert len(transport.calls) == 4
    assert cache.get_local("match")[1:] == [[5504], [3072]]
    for body in transport.bodies("generateContent"):
        assert json.loads(body)["generationConfig"]["imageConfig"] == {"aspectRatio": "16:9", "imageSize": "2K"}


# 1K～4K 复用 GR-02 独立测试基线，8K 单独核对 GA-05 的 14 项。
EXPECTED_CROP_SIZES = [
    (tier.upper(), label, w, h) for tier, label, w, h in EXPECTED_RESOLUTIONS if tier != "0.5k"
] + [
    ("8K", "1:1", 8192, 8192), ("8K", "21:9", 12244, 5248),
    ("8K", "2:3", 6656, 9984), ("8K", "3:2", 9984, 6656),
    ("8K", "3:4", 7008, 9344), ("8K", "4:3", 9344, 7008),
    ("8K", "4:5", 7268, 9088), ("8K", "5:4", 9088, 7268),
    ("8K", "9:16", 6120, 10880), ("8K", "16:9", 10880, 6120),
    ("8K", "1:4", 4096, 16384), ("8K", "4:1", 16384, 4096),
    ("8K", "1:8", 2816, 22528), ("8K", "8:1", 22528, 2816),
]


@pytest.mark.parametrize("tier,label,width,height", EXPECTED_CROP_SIZES)
def test_crop_sizes_use_the_matched_label(tier, label, width, height):
    w, h = map(int, label.split(":"))
    image = torch.empty(1, h, w, 3, device="meta")
    assert MatchGeminiAspectRatio.execute(image, resolution=tier).result == (label, width, height)


def test_crop_options_are_independent_of_model_resolutions(monkeypatch):
    # 在模拟的模型档位下重新导入节点，避免沿用模块导入时绑定的旧值。
    monkeypatch.setattr(api_protocols, "BANANA_3_RESOLUTIONS", (*api_protocols.BANANA_3_RESOLUTIONS, "512"))
    node = runpy.run_path(matcher.__file__, run_name=matcher.__name__)["MatchGeminiAspectRatio"]
    resolution = node.define_schema().inputs[2]
    assert resolution.options == ["1K", "2K", "4K", "8K"]
    assert set(GEMINI_CROP_SIZES) == {
        (tier, ratio) for tier in resolution.options for ratio in api_protocols.GEMINI_FIXED_RATIOS
    }
    with pytest.raises(ValueError, match="分辨率"):
        node.execute(torch.empty(1, 2, 3, 3, device="meta"), resolution="512")


def test_mask_bbox_guides_both_crop_and_api_without_sending_inputs():
    image = torch.empty(1, 1200, 1920, 3, device="meta")
    mask = torch.zeros(1200, 1920)
    assert MatchGeminiAspectRatio.execute(image, mask=mask).result == ("3:2", 2528, 1696)
    mask[100:, 200:800] = 0.01
    before = mask.clone()
    assert MatchGeminiAspectRatio.execute(image, mask=mask).result == ("9:16", 1536, 2752)
    ratio, width, height = _match_slots([image], mask=[mask], resolution=["8K"])
    assert (ratio, width, height) == (["9:16"], [6120], [10880])
    assert torch.equal(mask, before)
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, model=["gemini-nano-banana-3"], resolution=["8K"], aspect_ratio=ratio)
    body, = transport.bodies("generateContent")
    request = json.loads(body)
    assert request["generationConfig"]["imageConfig"] == {"aspectRatio": "9:16", "imageSize": "8K"}
    assert len(request["contents"][0]["parts"]) == 1


def test_mask_batch_union_and_single_mask_broadcast_are_distinct_from_lists():
    red, green = [tensor_from_color(color, (32, 18)) for color in (RED, GREEN)]
    batch = torch.cat([red, green])
    masks = torch.zeros(2, 18, 32)
    assert _match_slots([batch], mask=[masks]) == [["16:9"], [2752], [1536]]
    masks[0, 2, 3] = 1
    masks[1, 17, 11] = 0.25
    # 批次并集为 9×16，每个单项分别为 1×1。
    assert _match_slots([batch], mask=[masks]) == [["9:16"], [1536], [2752]]
    assert _match_slots([batch], mask=[masks[:1]]) == [["1:1"], [2048], [2048]]
    assert _match_slots([red, green], mask=list(masks)) == [["1:1"], [2048], [2048]]
    assert _match_slots([red, green], mask=[masks[0]]) == [["1:1"], [2048], [2048]]
    masks[1, 2, 3] = 1
    transport = RecordingTransport()
    with pytest.raises(ValueError, match="基准图"):
        run_node(transport, aspect_ratio=_match_slots([red, green], mask=list(masks))[0])
    assert not transport.calls


def test_shared_mask_is_measured_once_per_execution():
    red, green = [tensor_from_color(color, (32, 18)) for color in (RED, GREEN)]
    images = [red, torch.cat([red, green])] * 4
    mask = torch.zeros(1, 18, 32)
    with patch.object(matcher, "gemini_mask_region_size", wraps=matcher.gemini_mask_region_size) as measure:
        assert _match_slots(images, mask=[mask]) == [["16:9"], [2752], [1536]]
        assert measure.call_count == 1
        mask[:, :16, :9] = 1
        assert _match_slots(images, mask=[mask]) == [["9:16"], [1536], [2752]]
        assert measure.call_count == 2
        assert _match_slots([red, green], mask=[mask, mask.clone()]) == [["9:16"], [1536], [2752]]
        assert measure.call_count == 4


@pytest.mark.parametrize("second_shape", [(2, 18, 31, 3), (2, 17, 32, 3), (1, 18, 32, 3)])
def test_shared_mask_checks_later_image_dimensions_and_batch(second_shape):
    images = [torch.empty(2, 18, 32, 3, device="meta"), torch.empty(second_shape, device="meta")]
    with pytest.raises(ValueError, match="遮罩"):
        _match_slots(images, mask=[torch.zeros(2, 18, 32)])


@pytest.mark.parametrize("resolution", [[], ["2K", "4K"], ["2K", "2K"], [None], ["512"], [2048], ["8k"]])
def test_reject_invalid_resolution(resolution):
    with pytest.raises(ValueError, match="分辨率"):
        _match_slots([torch.zeros(1, 2, 3, 3)], resolution=resolution)


@pytest.mark.parametrize("masks", [
    [], [None], ["mask"], [torch.zeros(2, 3)] * 2, [torch.empty(0, 2, 3)],
    [torch.zeros(3, 2)], [torch.zeros(2, 2, 3)], [torch.zeros(1, 2, 3, 1)],
    [torch.zeros(2, 3, dtype=torch.int64)], [torch.empty(2, 3, device="meta")],
    *[[torch.full((2, 3), value)] for value in (-0.1, 1.1, float("inf"), float("nan"))],
])
def test_reject_invalid_mask_instead_of_using_full_image(masks):
    with pytest.raises(ValueError, match="遮罩"):
        _match_slots([torch.zeros(1, 2, 3, 3)], mask=masks)
