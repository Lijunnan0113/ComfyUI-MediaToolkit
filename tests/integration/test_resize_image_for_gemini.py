"""Gemini 图像尺寸适配节点集成测试（固定 SDK Schema、执行对照、批处理与下游联调）。"""

from __future__ import annotations

import asyncio
import inspect

import pytest
import torch
from comfy_api.latest import io
from mediatoolkit import comfy_entrypoint
from mediatoolkit.core.image_resize import (
    DEFAULT_FIT,
    DEFAULT_PAD_COLOR,
    DEFAULT_PRESET_SIZE,
    FIT_OPTIONS,
    PRESET_OPTIONS,
    resize_image_for_gemini,
)
from mediatoolkit.nodes.image.resize_image_for_gemini import ResizeImageForGemini
from mediatoolkit.nodes.image.smart_crop import CropImageByMaskCentroid

FIXED_512 = "[0.5k] 512x512 (1:1)"


def _has_chinese(text: str | None) -> bool:
    return bool(text) and any("一" <= char <= "\u9fff" for char in text)


def _asymmetric_640x480() -> torch.Tensor:
    y = torch.linspace(0.1, 0.7, 480, dtype=torch.float32).view(1, 480, 1, 1)
    x = torch.linspace(0.15, 0.85, 640, dtype=torch.float32).view(1, 1, 640, 1)
    img = torch.empty((1, 480, 640, 3), dtype=torch.float32)
    img[..., 0:1] = x * 0.6 + 0.1
    img[..., 1:2] = y
    img[..., 2:3] = 0.2 + 0.3 * (1.0 - x)
    # 裁切窗内非居中特征块，验证像素在下游方形裁剪后位置保持一致
    img[:, 40:120, 120:220, :] = torch.tensor([0.9, 0.85, 0.1], dtype=torch.float32)
    img[:, 320:420, 400:500, :] = torch.tensor([0.1, 0.2, 0.95], dtype=torch.float32)
    return img


# ---------------------------------------------------------------------------
# 1. Schema 契约（固定 SDK）
# ---------------------------------------------------------------------------


def test_schema_contract_and_finalized_sdk_metadata():
    extension = asyncio.run(comfy_entrypoint())
    node_list = asyncio.run(extension.get_node_list())
    assert ResizeImageForGemini in node_list
    assert node_list.count(ResizeImageForGemini) == 1

    assert issubclass(ResizeImageForGemini, io.ComfyNode)
    assert ResizeImageForGemini.__name__ == "ResizeImageForGemini"
    assert isinstance(ResizeImageForGemini.__dict__["define_schema"], classmethod)
    assert isinstance(ResizeImageForGemini.__dict__["execute"], classmethod)
    assert not {
        "INPUT_TYPES",
        "RETURN_TYPES",
        "FUNCTION",
        "NODE_CLASS_MAPPINGS",
        "IS_CHANGED",
        "VALIDATE_INPUTS",
        "fingerprint_inputs",
    }.intersection(ResizeImageForGemini.__dict__)

    schema = ResizeImageForGemini.define_schema()
    assert schema.node_id == "MediaToolkit_ResizeImageForGemini"
    assert schema.display_name == "Gemini 图像尺寸适配"
    assert schema.category == "MediaToolkit/图像"
    assert schema.is_output_node is False
    assert schema.is_input_list is False
    assert schema.not_idempotent is False
    assert schema.hidden == []

    # 输入顺序、类型、默认值与可选性
    assert [field.id for field in schema.inputs] == ["preset_size", "fit", "pad_color", "image", "mask"]
    assert [field.get_io_type() for field in schema.inputs] == ["COMBO", "COMBO", "STRING", "IMAGE", "MASK"]
    assert [field.display_name for field in schema.inputs] == ["目标尺寸", "适配方式", "补边颜色", "图像", "掩码"]
    assert [field.optional for field in schema.inputs] == [False, False, False, True, True]
    assert not any(field.lazy for field in schema.inputs)

    preset_field, fit_field, pad_color_field, image_field, mask_field = schema.inputs
    assert isinstance(preset_field.options, list)
    assert len(preset_field.options) == 63
    assert preset_field.options == list(PRESET_OPTIONS)
    assert preset_field.options[:7] == [
        "auto",
        "auto (0.5k)",
        "auto (1k)",
        "auto (2k)",
        "auto (4k)",
        "auto (1k | 2k)",
        "auto (2k | 4k)",
    ]
    assert preset_field.default == DEFAULT_PRESET_SIZE == "auto (2k | 4k)"

    assert fit_field.options == list(FIT_OPTIONS) == ["crop", "pad", "stretch"]
    assert fit_field.default == DEFAULT_FIT == "crop"

    assert pad_color_field.default == DEFAULT_PAD_COLOR == "1.0"
    assert pad_color_field.multiline is False

    assert not hasattr(image_field, "default")
    assert not hasattr(mask_field, "default")

    # 输出顺序与类型
    assert [field.id for field in schema.outputs] == ["image", "mask", "native_image", "native_mask"]
    assert [field.get_io_type() for field in schema.outputs] == ["IMAGE", "MASK", "IMAGE", "MASK"]
    assert [field.display_name for field in schema.outputs] == ["目标图像", "目标掩码", "源尺度图像", "源尺度掩码"]
    assert [field.is_output_list for field in schema.outputs] == [False, False, False, False]

    # 中文说明与 tooltip
    assert _has_chinese(schema.description)
    assert "Gemini 3.1 Flash Image" in schema.description
    assert "不调用" in schema.description or "本地" in schema.description
    assert "实测" not in schema.description
    assert all(_has_chinese(field.tooltip) for field in schema.inputs + schema.outputs)

    # execute 参数名、顺序及可选默认值与 Schema 一致
    sig = inspect.signature(ResizeImageForGemini.execute)
    assert list(sig.parameters) == ["preset_size", "fit", "pad_color", "image", "mask"]
    assert sig.parameters["image"].default is None
    assert sig.parameters["mask"].default is None

    # 固定 SDK 最终化与 V1 info 读取
    validated = ResizeImageForGemini.GET_SCHEMA()
    assert validated.hidden == []
    assert validated.not_idempotent is False
    info = ResizeImageForGemini.GET_NODE_INFO_V1()
    assert info["name"] == "MediaToolkit_ResizeImageForGemini"
    assert info["display_name"] == "Gemini 图像尺寸适配"
    assert info["category"] == "MediaToolkit/图像"
    assert info["output"] == ["IMAGE", "MASK", "IMAGE", "MASK"]
    assert info["output_name"] == ["目标图像", "目标掩码", "源尺度图像", "源尺度掩码"]
    assert info["output_is_list"] == [False, False, False, False]
    assert info["is_input_list"] is False
    assert info["output_node"] is False
    assert info["input_order"]["required"] == ["preset_size", "fit", "pad_color"]
    assert info["input_order"]["optional"] == ["image", "mask"]
    assert info["input"]["required"]["preset_size"][1]["default"] == "auto (2k | 4k)"
    assert "hidden" not in info["input"]

    # 固定 SDK 包装执行入口正常可用
    wrapped = ResizeImageForGemini.EXECUTE_NORMALIZED(
        preset_size=FIXED_512,
        fit="crop",
        pad_color="1.0",
        image=torch.zeros((1, 8, 12, 3), dtype=torch.float32),
    )
    assert isinstance(wrapped, io.NodeOutput)
    assert len(wrapped.result) == 4


# ---------------------------------------------------------------------------
# 2. 实际执行与核心函数结果对照
# ---------------------------------------------------------------------------


def test_execute_matches_core_for_image_only_mask_only_and_paired_inputs():
    rgb = _asymmetric_640x480()
    rgba = torch.cat((rgb, torch.full((1, 480, 640, 1), 0.6, dtype=torch.float32)), dim=3)
    mask = torch.full((2, 32, 48), 0.4, dtype=torch.float32)
    mask[1, :16, :24] = 0.8

    # 仅 IMAGE（含默认参数调用与显式 pad）
    out_default = ResizeImageForGemini.execute(image=rgb)
    assert isinstance(out_default, io.NodeOutput)
    assert len(out_default.result) == 4
    core_default = resize_image_for_gemini(image=rgb)
    for actual, expected in zip(out_default.result, core_default):
        assert torch.equal(actual, expected)

    out_rgba_pad = ResizeImageForGemini.execute("auto (0.5k)", "pad", "#204060", image=rgba)
    core_rgba_pad = resize_image_for_gemini("auto (0.5k)", "pad", "#204060", image=rgba)
    for actual, expected in zip(out_rgba_pad.result, core_rgba_pad):
        assert torch.equal(actual, expected)

    # 仅 MASK
    out_mask_only = ResizeImageForGemini.execute("[0.5k] 600x448 (4:3)", "pad", "0.25", mask=mask)
    core_mask_only = resize_image_for_gemini("[0.5k] 600x448 (4:3)", "pad", "0.25", mask=mask)
    for actual, expected in zip(out_mask_only.result, core_mask_only):
        assert torch.equal(actual, expected)

    # IMAGE + MASK
    paired_img = torch.rand((2, 32, 48, 3), dtype=torch.float32)
    out_paired = ResizeImageForGemini.execute("auto (1k)", "stretch", "1.0", image=paired_img, mask=mask)
    core_paired = resize_image_for_gemini("auto (1k)", "stretch", "1.0", image=paired_img, mask=mask)
    for actual, expected in zip(out_paired.result, core_paired):
        assert torch.equal(actual, expected)


def test_execute_error_semantics_and_unused_pad_color():
    img = torch.zeros((2, 12, 16, 3), dtype=torch.float32)
    msk_same = torch.ones((2, 12, 16), dtype=torch.float32)

    # 无输入时清晰报错
    with pytest.raises(ValueError, match="至少提供图像或掩码"):
        ResizeImageForGemini.execute()
    with pytest.raises(ValueError, match="至少提供图像或掩码"):
        ResizeImageForGemini.execute(DEFAULT_PRESET_SIZE, DEFAULT_FIT, DEFAULT_PAD_COLOR, None, None)

    # 输入批量不同报错
    with pytest.raises(ValueError, match="维度不一致"):
        ResizeImageForGemini.execute(FIXED_512, "crop", "1.0", image=img, mask=torch.ones((1, 12, 16)))

    # 宽高不同报错
    with pytest.raises(ValueError, match="维度不一致"):
        ResizeImageForGemini.execute(FIXED_512, "crop", "1.0", image=img, mask=torch.ones((2, 16, 12)))

    # 非法 preset_size 和 fit 被拒绝
    with pytest.raises(ValueError, match="目标尺寸"):
        ResizeImageForGemini.execute("auto (3k)", "crop", "1.0", image=img)
    with pytest.raises(ValueError, match="目标尺寸"):
        ResizeImageForGemini.execute("[0.5k] 624x416 (3:2)", "crop", "1.0", image=img)
    with pytest.raises(ValueError, match="适配方式"):
        ResizeImageForGemini.execute(FIXED_512, "fill", "1.0", image=img)
    with pytest.raises(ValueError, match="补边颜色"):
        ResizeImageForGemini.execute(FIXED_512, "pad", 123, image=img)
    with pytest.raises(ValueError, match="pad_color"):
        ResizeImageForGemini.execute(FIXED_512, "pad", "not_a_color", image=img)

    # 有 IMAGE 的 crop、stretch 不解析无关颜色字符串
    for fit in ("crop", "stretch"):
        node_out = ResizeImageForGemini.execute(FIXED_512, fit, "not_a_color", image=img, mask=msk_same)
        core_out = resize_image_for_gemini(FIXED_512, fit, "not_a_color", image=img, mask=msk_same)
        for actual, expected in zip(node_out.result, core_out):
            assert torch.equal(actual, expected)


@pytest.mark.parametrize("pad_color", ["transparent", ""])
def test_execute_transparent_padding_outputs_rgba(pad_color):
    rgb = torch.full((1, 12, 24, 3), 0.75, dtype=torch.float32)
    out = ResizeImageForGemini.execute(FIXED_512, "pad", pad_color, image=rgb)
    core_out = resize_image_for_gemini(FIXED_512, "pad", pad_color, image=rgb)

    out_image, out_mask, nat_image, nat_mask = out.result
    assert out_image.shape == (1, 512, 512, 4)
    assert nat_image.shape == (1, 24, 24, 4)
    assert torch.equal(out_image[0, 0, 0], torch.tensor([0.0, 0.0, 0.0, 0.0]))
    assert torch.equal(out_image[0, 256, 256], torch.tensor([0.75, 0.75, 0.75, 1.0]))
    assert torch.equal(out_mask[:, :128], torch.zeros((1, 128, 512)))
    assert torch.equal(out_mask[:, 128:384], torch.ones((1, 256, 512)))
    assert torch.equal(out_mask[:, 384:], torch.zeros((1, 128, 512)))
    for actual, expected in zip(out.result, core_out):
        assert torch.equal(actual, expected)


# ---------------------------------------------------------------------------
# 3. 两次独立单图执行与一次双帧批次
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fit", "pad_color"),
    [("crop", "1.0"), ("pad", "#183048"), ("stretch", "1.0")],
)
def test_two_single_runs_match_two_frame_tensor_batch(fit, pad_color):
    # 构造两张颜色明显不同且带非对称标记的 40x60 图像与不同位置/数值的掩码
    frame0_img = torch.full((1, 40, 60, 3), 0.15, dtype=torch.float32)
    frame0_img[:, :, :10, :] = torch.tensor([0.95, 0.05, 0.05])  # 左侧区域（crop 时被裁掉）
    frame0_img[:, 4:14, 14:24, :] = torch.tensor([0.05, 0.95, 0.15])  # 中心窗左上非对称绿块
    frame0_msk = torch.full((1, 40, 60), 0.2, dtype=torch.float32)
    frame0_msk[:, 4:14, 14:24] = 0.85
    frame0_msk[:, 26:36, 36:46] = 0.65

    frame1_img = torch.full((1, 40, 60, 3), 0.85, dtype=torch.float32)
    frame1_img[:, :, 50:, :] = torch.tensor([0.95, 0.95, 0.05])  # 右侧区域（crop 时被裁掉）
    frame1_img[:, 24:34, 36:46, :] = torch.tensor([0.85, 0.1, 0.85])  # 中心窗右下非对称洋红块
    frame1_msk = torch.full((1, 40, 60), 0.1, dtype=torch.float32)
    frame1_msk[:, 24:34, 36:46] = 0.45
    frame1_msk[:, 4:14, 14:24] = 0.95

    single0 = ResizeImageForGemini.execute(FIXED_512, fit, pad_color, image=frame0_img, mask=frame0_msk)
    single0_snapshot = tuple(t.clone() for t in single0.result)

    single1 = ResizeImageForGemini.execute(FIXED_512, fit, pad_color, image=frame1_img, mask=frame1_msk)

    batch_img = torch.cat((frame0_img, frame1_img), dim=0)
    batch_msk = torch.cat((frame0_msk, frame1_msk), dim=0)
    batch_out = ResizeImageForGemini.execute(FIXED_512, fit, pad_color, image=batch_img, mask=batch_msk)

    # 先前结果不被后续调用串写
    for prev, snap in zip(single0.result, single0_snapshot):
        assert torch.equal(prev, snap)

    # 四项输出逐帧与两次独立单图结果完全一致，不丢帧、不换序、不串色
    for slot in range(4):
        batched_tensor = batch_out.result[slot]
        assert batched_tensor.shape[0] == 2
        assert torch.equal(batched_tensor[0:1], single0.result[slot])
        assert torch.equal(batched_tensor[1:2], single1.result[slot])
        assert not torch.equal(single0.result[slot], single1.result[slot])


# ---------------------------------------------------------------------------
# 4. 下游实际联调（CropImageByMaskCentroid）
# ---------------------------------------------------------------------------


def test_default_round_trip_retains_thin_line_for_centroid_crop():
    mask = torch.zeros(1, 768, 768)
    mask[:, :, 122] = 1
    image = mask[..., None].expand(-1, -1, -1, 3)
    main, main_mask, native, native_mask = ResizeImageForGemini.execute(image=image, mask=mask).result

    cropped, cropped_mask = CropImageByMaskCentroid.execute(native, native_mask, "1:1", 1, 1, 0.25).result
    assert torch.all(cropped[0, :, 96, 0] > 0.5)
    assert torch.all(cropped_mask[0, :, 96] == 1)
    assert torch.equal(native_mask, mask)
    assert torch.equal(native[..., 0] > 0.5, mask.bool())

    expected = torch.zeros(1, 2048, 2048)
    expected[:, :, 325:328] = 1
    assert torch.equal(main_mask, expected)
    assert torch.equal(main[..., 0] > 0.5, expected.bool())


def test_downstream_crop_by_mask_centroid_case_a_image_only_crop():
    """场景 A：640x480 RGB 仅图像 -> 512x512 crop，两对输出分别接入遮罩质心裁剪并与显式全 1 掩码对照。"""
    image = _asymmetric_640x480()
    auto_out = ResizeImageForGemini.execute(FIXED_512, "crop", "1.0", image=image)
    explicit_out = ResizeImageForGemini.execute(
        FIXED_512,
        "crop",
        "1.0",
        image=image,
        mask=torch.ones((1, 480, 640), dtype=torch.float32),
    )

    out_image, out_mask, nat_image, nat_mask = auto_out.result
    assert out_image.shape == (1, 512, 512, 3)
    assert out_mask.shape == (1, 512, 512)
    assert nat_image.shape == (1, 480, 480, 3)
    assert nat_mask.shape == (1, 480, 480)
    assert torch.equal(out_mask, torch.ones((1, 512, 512), dtype=torch.float32))
    assert torch.equal(nat_mask, torch.ones((1, 480, 480), dtype=torch.float32))

    # 主输出接入下游
    down_main = CropImageByMaskCentroid.execute(out_image, out_mask, "1:1", 1, 1, 1.0)
    down_main_exp = CropImageByMaskCentroid.execute(
        explicit_out.result[0], explicit_out.result[1], "1:1", 1, 1, 1.0
    )
    assert torch.equal(down_main.result[0], down_main_exp.result[0])
    assert torch.equal(down_main.result[1], down_main_exp.result[1])
    assert torch.equal(down_main.result[0], out_image)
    assert torch.equal(down_main.result[1], out_mask)

    # 源尺度输出接入下游
    down_native = CropImageByMaskCentroid.execute(nat_image, nat_mask, "1:1", 1, 1, 1.0)
    down_native_exp = CropImageByMaskCentroid.execute(
        explicit_out.result[2], explicit_out.result[3], "1:1", 1, 1, 1.0
    )
    assert torch.equal(down_native.result[0], down_native_exp.result[0])
    assert torch.equal(down_native.result[1], down_native_exp.result[1])
    assert torch.equal(down_native.result[0], nat_image)
    assert torch.equal(down_native.result[1], nat_mask)


@pytest.mark.parametrize(
    ("fit", "expected_native"),
    [("crop", 480), ("pad", 640), ("stretch", 554)],
)
def test_downstream_crop_by_mask_centroid_case_b_two_frame_mask_only(fit, expected_native):
    """场景 B：两帧全 1 / 全 0 掩码遍历 crop/pad/stretch，两对输出分别接入遮罩质心裁剪。"""
    mask = torch.zeros((2, 480, 640), dtype=torch.float32)
    mask[0] = 1.0
    mask[1] = 0.0

    # 使用显式非全白颜色验证真实 RGB 像素经下游透传保持精确一致
    out = ResizeImageForGemini.execute(FIXED_512, fit, "#204080", mask=mask)
    out_image, out_mask, nat_image, nat_mask = out.result
    expected_rgb = torch.tensor([0x20 / 255.0, 0x40 / 255.0, 0x80 / 255.0], dtype=torch.float32)

    down_main = CropImageByMaskCentroid.execute(out_image, out_mask, "1:1", 1, 1, 1.0)
    down_native = CropImageByMaskCentroid.execute(nat_image, nat_mask, "1:1", 1, 1, 1.0)

    # 主输出下游结果核对
    main_img, main_msk = down_main.result
    assert main_img.shape == (2, 512, 512, 3)
    assert main_msk.shape == (2, 512, 512)
    assert torch.equal(main_img, out_image)
    assert torch.equal(main_msk, out_mask)
    torch.testing.assert_close(main_img[0, 256, 256], expected_rgb, atol=1e-6, rtol=0)
    torch.testing.assert_close(main_img[1, 256, 256], expected_rgb, atol=1e-6, rtol=0)
    assert main_msk[0, 256, 256].item() == 1.0
    assert main_msk[1, 256, 256].item() == 0.0

    # 源尺度下游结果核对
    nat_down_img, nat_down_msk = down_native.result
    assert nat_down_img.shape == (2, expected_native, expected_native, 3)
    assert nat_down_msk.shape == (2, expected_native, expected_native)
    assert torch.equal(nat_down_img, nat_image)
    assert torch.equal(nat_down_msk, nat_mask)
    torch.testing.assert_close(nat_down_img[0, expected_native // 2, expected_native // 2], expected_rgb, atol=1e-6, rtol=0)
    torch.testing.assert_close(nat_down_img[1, expected_native // 2, expected_native // 2], expected_rgb, atol=1e-6, rtol=0)
    assert nat_down_msk[0, expected_native // 2, expected_native // 2].item() == 1.0
    assert nat_down_msk[1, expected_native // 2, expected_native // 2].item() == 0.0
