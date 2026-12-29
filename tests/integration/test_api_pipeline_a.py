"""A 组回归：参数联动、地址拼接与参考图预检（IMG-08、IMG-09）。

每条用例对应 openspec/changes/archive/2026-12-15-fix-api-image-generation-pipeline/acceptance.md 的 A01–A07。
全部经固定 SDK 归一化入口（run_node）进入真实预检与请求构造，只替换传输。
"""

import base64
import io
import json
from pathlib import Path

import numpy as np
import pytest
import torch
from comfy_api.internal import make_locked_method_func
from comfy_api.latest import _io
from mediatoolkit.core import api_media
from mediatoolkit.core import api_protocols as protocols
from mediatoolkit.core.api_http import validate_base_url
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI
from PIL import Image

from .api_pipeline_support import BLUE, GREEN, RED, FakeResponse, RecordingTransport

GPT = {"api_format.request_format": ["GPT Image 2"], "api_format.request_format.quality": ["high"],
       "api_format.request_format.moderation": ["low"]}
GENERIC = {"api_format.request_format": ["通用"]}
BRANCHES = {
    "gemini": ("v1beta/models", {"api_format.response_modalities": ["IMAGE"], "api_format.thinking_level": ["medium"]}),
    "images": ("v1/images", GENERIC),
    "gpt": ("v1/images", GPT),
    "chat": ("v1/chat/completions", {}),
    "runninghub": ("runninghub-/openapi/v2", {"api_format.quality": ["high"]}),
}


def png_bytes(color=(9, 9, 9), size=(4, 3)):
    stream = io.BytesIO()
    Image.new("RGB", size, color).save(stream, format="PNG")
    return stream.getvalue()


def tensor_from_color(color, size=(4, 3), dtype=torch.float32):
    array = np.asarray(Image.new("RGB", size, color), dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0).to(dtype)


def gemini_ok(color=RED, size=(4, 3)):
    b64 = base64.b64encode(png_bytes(color, size)).decode()
    parts = [{"inlineData": {"mimeType": "image/png", "data": b64}}]
    return FakeResponse(200, json.dumps({"candidates": [{"content": {"parts": parts}}]}).encode())


def images_ok(color=RED):
    b64 = base64.b64encode(png_bytes(color)).decode()
    return FakeResponse(200, json.dumps({"data": [{"b64_json": b64}]}).encode())


def chat_ok(color=RED):
    b64 = base64.b64encode(png_bytes(color)).decode()
    return FakeResponse(200, json.dumps({"choices": [{"message": {"content": [
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
    ]}}]}).encode())


def three_references():
    return {"image_1": [tensor_from_color(RED, (6, 9))], "image_2": [tensor_from_color(GREEN, (4, 4))],
            "image_10": [tensor_from_color(BLUE, (6, 8))]}


def run_node(transport, hidden_node_id=None, **overrides):
    """经 SDK 归一化入口执行：只保留当前分支的子字段（宿主不会提交非活动分支控件）。"""
    protocol = overrides.get("api_format", ["v1beta/models"])[0]
    values = {
        "prompt": ["第一行\n第二行"], "api_format": [protocol], "api_key": ["test-key"],
        "base_url": ["https://api.apiyi.com"], "model": ["gemini-nano-banana-2.1"], "image_count": [1],
        "aspect_ratio": ["1:1"], "resolution": ["2K"], "timeout_seconds": [360], "google_search": [False],
    }
    if protocol == "v1beta/models":
        values.update({"api_format.response_modalities": ["IMAGE"], "api_format.thinking_level": ["medium"]})
    elif protocol == "v1/images":
        values["api_format.request_format"] = ["通用"]
    elif protocol == "runninghub-/openapi/v2":
        values["api_format.quality"] = ["high"]
    images = overrides.pop("images", {})
    values.update(overrides)
    values.update({f"images.{key}": value for key, value in images.items()})
    live = {k: v[0] if v else None for k, v in values.items()}
    node = GenerateImageByAPI
    node.VALIDATE_CLASS()
    _, _, data = _io.get_finalized_class_inputs(node.INPUT_TYPES(), live)
    inputs = _io.build_nested_inputs(values, data, input_is_list=node.INPUT_IS_LIST)
    data["hidden_inputs"] = {} if hidden_node_id is None else {_io.Hidden.unique_id: hidden_node_id}
    clone = node.PREPARE_CLASS_CLONE(data)
    clone._transport = classmethod(lambda cls: transport)
    return make_locked_method_func(node, node.FUNCTION, clone)(**inputs)


def run_branch(transport, branch, **overrides):
    protocol, selection = BRANCHES[branch]
    return run_node(transport, **{"api_format": [protocol], **selection, **overrides})


# ── A01：五分支 4:5 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("branch", list(BRANCHES))
@pytest.mark.parametrize("count", [1, 4])
def test_a01_ratio_4_5_passes_every_branch_with_three_references(branch, count):
    transport = RecordingTransport(
        ("generateContent", gemini_ok()), ("images/generations", images_ok()), ("images/edits", images_ok()),
        ("chat/completions", chat_ok()), ("image-to-image", FakeResponse(200, {"taskId": "t"})),
        ("media/upload", FakeResponse(200, {"code": 0, "data": {"download_url": "https://cdn.example/in.png"}})),
        ("query", FakeResponse(200, {"status": "SUCCESS", "results": [{"url": "https://cdn.example/out.png"}]})),
        ("cdn.example/out", FakeResponse(200, png_bytes())),
    )
    run_branch(transport, branch, aspect_ratio=["4:5"], image_count=[count], images=three_references(),
               model=["test-model"])
    assert transport.count("generateContent") + transport.count("images/") + transport.count("chat/completions") + transport.count("image-to-image") == count
    for body in transport.bodies("generateContent") + transport.bodies("images/") + transport.bodies("chat/completions") + transport.bodies("image-to-image"):
        assert b"4:5" in body or b"1824x2288" in body


def test_a01_gpt_image2_explicit_sizes_for_4_5():
    sizes = {resolution: protocols.gpt_image2_size_from_ratio("4:5", resolution) for resolution in ("1K", "2K", "4K")}
    assert sizes["1K"] == "896x1120"
    budgets = {"1K": 1248 * 1248, "2K": 4194304, "4K": 8294400}
    for resolution, size in sizes.items():
        width, height = (int(part) for part in size.split("x"))
        assert width % 16 == 0 and height % 16 == 0
        assert max(width, height) <= protocols.GPT_IMAGE2_MAX_EDGE
        assert width * height <= budgets[resolution]
        assert abs(width / height - 0.8) / 0.8 < 0.05


def test_gpt_image2_size_for_every_supported_ratio_and_resolution():
    for ratio in protocols.GPT_IMAGE2_RATIOS:
        for resolution in protocols.RESOLUTIONS:
            size = protocols.gpt_image2_size_from_ratio(ratio, resolution)
            if ratio == "auto":
                assert size == "auto"
                continue
            width, height = map(int, size.split("x"))
            assert 0 < width <= 3840 and 0 < height <= 3840
            assert width % 16 == height % 16 == 0
            assert width * height <= {"1K": 1572864, "2K": 4194304, "4K": 8294400}[resolution]


# ── A02：比例并集、分支一致性与非法值 ─────────────────────────────────


def test_a02_schema_ratio_union_matches_capability_table():
    schema = GenerateImageByAPI.define_schema()
    by_id = {x.id: x for x in schema.inputs}
    union = set(by_id["aspect_ratio"].options)
    expected = set()
    for capability in protocols.PROTOCOL_CAPABILITIES.values():
        expected.update(capability["ratios"])
    assert union == expected
    # 第二轮修订：分支比例表只维护在 api_format 元数据（frontend_branches），aspect_ratio 不再重复一份。
    assert "mediatoolkit" not in by_id["aspect_ratio"].extra_dict
    api_meta = by_id["api_format"].extra_dict["mediatoolkit"]
    for formats in api_meta["branches"].values():
        for entry in formats.values():
            assert set(entry["ratios"]) <= union
    assert protocols.frontend_branches() == api_meta["branches"]


@pytest.mark.parametrize("branch", list(BRANCHES))
def test_a02_each_branch_accepts_its_ratios_and_rejects_others(branch):
    protocol, selection = BRANCHES[branch]
    branch_key = protocols.branch_key(protocol, selection.get("api_format.request_format", ["通用"])[0])
    allowed = set(protocols.PROTOCOL_CAPABILITIES[branch_key]["ratios"])
    union = set(GenerateImageByAPI.define_schema().inputs[[x.id for x in GenerateImageByAPI.define_schema().inputs].index("aspect_ratio")].options)
    transport = RecordingTransport()
    for ratio in sorted(union - allowed):
        with pytest.raises(ValueError, match="画面比例"):
            run_node(transport, api_format=[protocol], **selection, aspect_ratio=[ratio])
    assert transport.calls == []  # 非法值零上传零生成
    transport.plan = [
        ("generateContent", gemini_ok()), ("images/generations", images_ok()), ("chat/completions", chat_ok()),
        ("text-to-image", FakeResponse(200, {"taskId": "t"})),
        ("query", FakeResponse(200, {"status": "SUCCESS", "url": "https://cdn.example/out.png"})),
        ("cdn.example/out", FakeResponse(200, png_bytes())),
    ]
    for ratio in sorted(allowed):
        transport.calls.clear()
        output = run_branch(transport, branch, aspect_ratio=[ratio])
        assert len(output.result[0]) == 1 and output.result[0][0].shape[0] == 1
        assert len(transport.calls) == (3 if branch == "runninghub" else 1)
        payload = json.loads(transport.calls[0][1])
        if branch == "gemini":
            assert payload["generationConfig"]["imageConfig"].get("aspectRatio", "auto") == ratio
        elif branch == "images":
            assert payload.get("aspect_ratio", "auto") == ratio
        elif branch == "gpt":
            if ratio == "auto":
                assert payload["size"] == "auto"
            else:
                w, h = map(int, payload["size"].split("x"))
                x, y = map(int, ratio.split(":"))
                assert w / h == pytest.approx(x / y, rel=0.05)
        elif branch == "chat":
            content = payload["messages"][0]["content"]
            assert content[0]["text"] == "第一行\n第二行"
            assert len(content) == (1 if ratio == "auto" else 2)
            if ratio != "auto":
                assert ratio in content[1]["text"]
        else:
            assert payload.get("aspectRatio", "auto") == ratio


def test_a02_gemini_extreme_ratios_not_exposed_to_other_branches():
    schema_ratio = next(x for x in GenerateImageByAPI.define_schema().inputs if x.id == "aspect_ratio")
    assert "1:8" in schema_ratio.options and "1:3" in schema_ratio.options  # 并集含 Gemini/GPT 专有
    assert "1:8" not in protocols.PROTOCOL_CAPABILITIES["images"]["ratios"]
    assert "1:3" not in protocols.PROTOCOL_CAPABILITIES["gemini"]["ratios"]


@pytest.mark.parametrize(("model", "extra_size", "extreme"), [
    ("gemini_3_pro", None, False),
    ("gemini-3-pro-image", None, False),
    ("gemini-3-pro-image-preview", None, False),
    ("gemini_3.1_flash", "512", True),
    ("gemini-3.1-flash-image", "512", True),
    ("gemini-3.1-flash-image-preview", "512", True),
    ("gemini-nano-banana-2.1", None, True),
    ("gemini-nano-banana-3", "8K", True),
    ("gemini-nano-banana-3-custom", None, True),
])
def test_gemini_model_image_config(model, extra_size, extreme):
    common = ("auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
    extra = ("1:4", "4:1", "1:8", "8:1")
    transport = RecordingTransport(("generateContent", gemini_ok()))
    for ratio in common + extra:
        for size in ("512", "1K", "2K", "4K", "8K"):
            transport.calls.clear()
            inputs = {
                "model": [f" {model} "], "aspect_ratio": [ratio], "resolution": [size],
                "api_format.thinking_level": ["auto"],
            }
            if size in ("512", "8K") and size != extra_size:
                with pytest.raises(ValueError, match="分辨率"):
                    run_node(transport, **inputs)
                assert not transport.calls
            elif ratio in extra and not extreme:
                with pytest.raises(ValueError, match="画面比例"):
                    run_node(transport, **inputs)
                assert not transport.calls
            else:
                run_node(transport, **inputs)
                [(url, body, _)] = transport.calls
                assert url.endswith(f"/v1beta/models/{model}:generateContent")
                expected = {"imageSize": size}
                if ratio != "auto":
                    expected["aspectRatio"] = ratio
                assert json.loads(body)["generationConfig"]["imageConfig"] == expected


@pytest.mark.parametrize("branch", ["images", "gpt", "runninghub"])
@pytest.mark.parametrize("size", ["512", "8K"])
def test_gemini_only_sizes_rejected_before_upload(branch, size):
    transport = RecordingTransport()
    with pytest.raises(ValueError, match="分辨率"):
        run_branch(transport, branch, model=["gemini-nano-banana-3"], resolution=[size], images=three_references())
    assert not transport.calls


# ── A03：联动元数据与残留值 ───────────────────────────────────────────


def test_a03_chat_hides_resolution_and_gemini_search_only_when_enabled():
    transport = RecordingTransport(("chat/completions", chat_ok()))
    run_node(transport, api_format=["v1/chat/completions"], aspect_ratio=["1:1"], resolution=["4K"], google_search=[True])
    (body,) = transport.bodies("chat/completions")
    assert b"4K" not in body and b"googleSearch" not in body
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, google_search=[True])
    (body,) = transport.bodies("generateContent")
    assert b"googleSearch" in body
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, google_search=[False])
    assert b"googleSearch" not in transport.bodies("generateContent")[0]


def test_a03_schema_declares_linkage_metadata_for_frontend():
    schema = GenerateImageByAPI.define_schema()
    by_id = {x.id: x for x in schema.inputs}
    linkage = by_id["api_format"].extra_dict["mediatoolkit"]
    assert linkage["aspect_ratios_key"] == "aspect_ratio"
    assert linkage["branches"] == protocols.frontend_branches()
    assert set(linkage["branches"]) == {capability["protocol"] for capability in protocols.PROTOCOL_CAPABILITIES.values()}
    top_level = {x.id for x in schema.inputs}
    nested = {"request_format", "quality", "moderation", "response_modalities", "thinking_level"}
    for formats in linkage["branches"].values():
        for branch in formats.values():
            assert set(branch["active_fields"]) <= top_level | nested, branch


# ── A04：多行 STRING 与类型边界 ──────────────────────────────────────


def test_a04_multiline_prompt_keeps_internal_newline():
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, prompt=["  第一行\n第二行  "])
    payload = json.loads(transport.bodies("generateContent")[0])
    assert payload["contents"][0]["parts"][0]["text"] == "  第一行\n第二行  "


@pytest.mark.parametrize("overrides, match", [
    ({"prompt": [[]]}, "提示词"),
    ({"google_search": [1]}, "Google 搜索必须是布尔值"),
    ({"timeout_seconds": [True]}, "单次超时必须是整数"),
    ({"image_count": [1.0]}, "生成张数必须是整数"),
    ({"api_format": [[]]}, "接口协议"),
    ({"api_format": ["v1/images"], "api_format.request_format": ["GPT Image 2"], "api_format.request_format.quality": [[]]}, "质量"),
    ({"aspect_ratio": ["7:5"]}, "画面比例"),
])
def test_a04_invalid_scalar_types_name_the_control(overrides, match):
    transport = RecordingTransport()
    with pytest.raises(ValueError, match=match):
        run_node(transport, **overrides)
    assert transport.calls == []


# ── A05：地址版本与代理前缀 ──────────────────────────────────────────


@pytest.mark.parametrize("branch, base, expected_path", [
    ("images", "https://relay.example/v1/", "/v1/images/generations"),
    ("images", "https://relay.example", "/v1/images/generations"),
    ("images", "https://relay.example/proxy/v1", "/proxy/v1/images/generations"),
    ("chat", "https://relay.example/proxy/v1/", "/proxy/v1/chat/completions"),
    ("gemini", "https://relay.example/proxy/v1beta/", "/proxy/v1beta/models/m:generateContent"),
    ("gemini", "https://relay.example", "/v1beta/models/m:generateContent"),
])
def test_a05_endpoint_joins_version_once_keeping_proxy_prefix(branch, base, expected_path):
    transport = RecordingTransport(("generateContent", gemini_ok()), ("images/generations", images_ok()),
                                   ("chat/completions", chat_ok()))
    run_branch(transport, branch, base_url=[base], model=["m"])
    assert transport.calls[0][0] == "https://relay.example" + expected_path


def test_a05_images_edits_endpoint_uses_stripped_version():
    transport = RecordingTransport(("images/edits", images_ok()))
    run_branch(transport, "images", base_url=["https://relay.example/v1/"], images={"image_1": [tensor_from_color(RED)]})
    assert transport.calls[0][0] == "https://relay.example/v1/images/edits"


@pytest.mark.parametrize("bad", [
    "https://relay.example/v1/v1/", "https://relay.example/v1beta", "https://relay.example/v1/images/generations",
    "https://relay.example/v1?x=1", "https://user:pw@relay.example/v1",
])
def test_a05_mismatched_or_endpoint_urls_rejected_locally(bad):
    transport = RecordingTransport()
    with pytest.raises(ValueError):
        run_branch(transport, "images", base_url=[bad])
    assert transport.calls == []


def test_a05_path_middle_v1_is_not_a_version():
    assert validate_base_url("https://relay.example/v1/proxy", "v1/images") == "https://relay.example/v1/proxy"


# ── A06：通道与 dtype 预检 ──────────────────────────────────────────


def decode_first_inline(body):
    payload = json.loads(body)
    part = next(p for p in payload["contents"][0]["parts"] if "inlineData" in p)
    return Image.open(io.BytesIO(base64.b64decode(part["inlineData"]["data"])))


def test_a06_float_dtypes_produce_identical_rgb():
    """BF16/FP16/FP32 均为合法输入。量化沿用基线截断（不四舍五入）：fp16 对 128/255 的最近表示
    0.501953×255=127.998 截断为 127；fp32/bfloat16 得 128。四舍五入是 6b22e88 未授权的变化，不恢复。"""
    expected = {
        torch.float32: (0, 128, 255),
        torch.float16: (0, 127, 255),
        torch.bfloat16: (0, 128, 255),
    }
    for dtype, rgb in expected.items():
        transport = RecordingTransport(("generateContent", gemini_ok()))
        run_node(transport, images={"image_1": [tensor_from_color((0, 128, 255), dtype=dtype)]})
        decoded = tuple(np.asarray(decode_first_inline(transport.bodies("generateContent")[0]))[0, 0])
        assert decoded == rgb, dtype


@pytest.mark.parametrize("channels, expected", [(1, (7, 7, 7)), (3, (7, 8, 9)), (4, (7, 8, 9, 10))])
def test_a06_one_three_four_channels_convert_by_design(channels, expected):
    transport = RecordingTransport(("generateContent", gemini_ok()))
    frame = torch.zeros(1, 2, 2, channels)
    for index in range(channels):
        frame[..., index] = (7 + index) / 255.0
    run_node(transport, images={"image_1": [frame]})
    decoded = decode_first_inline(transport.bodies("generateContent")[0])
    assert tuple(np.asarray(decoded)[0, 0]) == expected


@pytest.mark.parametrize("channels", [2, 5])
def test_a06_invalid_channels_rejected_before_encoding_with_port_and_frame(channels):
    transport = RecordingTransport()
    with pytest.raises(ValueError, match=r"参考图端口 2 第 1 张.*通道"):
        run_node(transport, images={"image_1": [tensor_from_color(RED)], "image_2": [torch.zeros(1, 4, 4, channels)]})
    assert transport.calls == []


def test_a06_non_floating_tensor_rejected_before_pillow():
    transport = RecordingTransport()
    with pytest.raises(ValueError, match="浮点"):
        run_node(transport, images={"image_1": [torch.zeros(1, 4, 4, 3, dtype=torch.uint8)]})
    assert transport.calls == []


# ── A07：混合坏项与上限 ─────────────────────────────────────────────


@pytest.mark.parametrize("bad, match", [
    (torch.zeros(1, 0, 4, 3), "非空"),
    (torch.full((1, 2, 2, 3), float("nan")), "有限"),
    (torch.full((1, 2, 2, 3), float("inf")), "有限"),
])
def test_a07_mixed_group_with_bad_item_rejects_whole_batch(bad, match):
    transport = RecordingTransport()
    with pytest.raises(ValueError, match=match):
        run_node(transport, images={"image_1": [tensor_from_color(RED)], "image_2": [bad]})
    assert transport.calls == []


@pytest.mark.parametrize("as_list", [True, False], ids=["list", "batch"])
def test_a07_clip_finite_pixels_only_when_encoding(as_list):
    frames = torch.tensor([[[[-0.0001, 0.5, 1.0001]]], [[[1.5, -0.2, 0.25]]]])
    before = frames.clone()
    images = list(frames.split(1)) if as_list else [frames]
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, images={"image_1": images})
    assert torch.equal(frames, before)
    [(_, body, _)] = transport.calls
    parts = json.loads(body)["contents"][0]["parts"]
    pixels = []
    for part in parts[1:]:
        with Image.open(io.BytesIO(base64.b64decode(part["inlineData"]["data"]))) as image:
            pixels.append(image.getpixel((0, 0)))
    assert pixels == [(0, 127, 255), (255, 0, 63)]


def test_a07_empty_group_cannot_trigger_text_to_image():
    transport = RecordingTransport()
    with pytest.raises(ValueError, match="全部为空"):
        run_node(transport, images={"image_1": [torch.zeros(0, 4, 4, 3)], "image_2": []})
    assert transport.calls == []


def test_a07_fourteen_references_kept_fifteen_rejected_duplicates_kept():
    red = tensor_from_color(RED)
    fourteen = {f"image_{i}": [red] for i in range(1, 15)}
    prepared = api_media.collect_reference_images(fourteen)
    assert len(prepared) == 14
    fifteen = {**fourteen, "image_15": [red]}
    with pytest.raises(ValueError, match="上限"):
        api_media.collect_reference_images(fifteen, limit=14)
    duplicates = api_media.collect_reference_images({"image_1": [red], "image_2": [red]})
    assert [r.index for r in duplicates] == [1, 2]


def test_a07_preparation_does_not_mutate_input_tensor():
    frame = tensor_from_color(RED).clone()
    before = frame.clone()
    run_node(RecordingTransport(("generateContent", gemini_ok())), images={"image_1": [frame]})
    assert torch.equal(frame, before)


def test_gemini_five_references_above_six_mib_sent_intact():
    pixels = np.random.default_rng(51).integers(0, 256, size=(5, 680, 680, 3), dtype=np.uint8)
    transport = RecordingTransport(("generateContent", gemini_ok()))
    run_node(transport, images={"image_1": [torch.from_numpy(pixels).float() / 255]}, image_count=[2])
    bodies = transport.bodies("generateContent")
    assert len(bodies) == len(transport.calls) == 2
    for body in bodies:
        parts = json.loads(body)["contents"][0]["parts"]
        images = [base64.b64decode(part["inlineData"]["data"]) for part in parts if "inlineData" in part]
        assert len(images) == 5 and sum(map(len, images)) > 6_291_456
        for data, expected in zip(images, pixels):
            with Image.open(io.BytesIO(data)) as image:
                np.testing.assert_array_equal(np.asarray(image), expected)


def test_gemini_custom_endpoint_large_image_and_remote_413(caplog):
    pixels = np.random.default_rng(8).integers(0, 256, size=(300, 2304, 3), dtype=np.uint8)
    transport = RecordingTransport(("generateContent", FakeResponse(413, b"private-response")))
    with pytest.raises(RuntimeError, match="已发 1.*HTTP 413.*请求体过大") as exc:
        run_node(
            transport, base_url=["https://api.example/v1beta"],
            images={"image_1": [torch.from_numpy(pixels).float().unsqueeze(0) / 255]},
        )
    assert len(transport.calls) == 1 and "private-response" not in str(exc.value) + caplog.text
    part = json.loads(transport.calls[0][1])["contents"][0]["parts"][1]
    data = base64.b64decode(part["inlineData"]["data"])
    with Image.open(io.BytesIO(data)) as image:
        np.testing.assert_array_equal(np.asarray(image), pixels)


def test_a03_js_linkage_subsets_ratios_and_isolates_instances():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("需要 Node.js 验证前端联动")
    payload = GenerateImageByAPI.GET_NODE_INFO_V1()
    result = subprocess.run([node, "tests/verify_api_linkage_js.js"], capture_output=True, text=True,
                            input=json.dumps(payload), cwd=str(Path(__file__).resolve().parents[2]))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok"
