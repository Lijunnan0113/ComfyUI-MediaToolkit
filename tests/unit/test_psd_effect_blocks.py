"""PSD-D4 raw effect block identity, validation, and real readback regressions."""

import base64
import io
import logging

import numpy as np
import pytest
import torch
from mediatoolkit.core.psd_read import extract_raw_effects
from mediatoolkit.core.psd_write import (
    build_nested_image,
    build_psd_object,
    inject_raw_effects,
    write_psd_file,
)
from mediatoolkit.nodes.psd.save_psd import SavePSD
from psd_tools import PSDImage
from psd_tools.constants import Tag
from psd_tools.psd.descriptor import (
    Bool,
    Descriptor,
    DescriptorBlock2,
    Double,
    Enumerated,
    UnitFloat,
)
from psd_tools.terminology import Key, Unit
from pytoshop.tagged_block import GenericTaggedBlock


def lfx2_payload(opacity=50.0, distance=5.0, blur=4.0, angle=120.0, color=(0.1, 0.2, 0.3)):
    shadow = Descriptor(
        classID=b"DrSh",
        items=[
            (Key.Enabled, Bool(True)),
            (b"present", Bool(True)),
            (b"showInDialog", Bool(True)),
            (Key.Opacity, UnitFloat(opacity, Unit.Percent)),
            (Key.Mode, Enumerated(b"BlnM", b"Nrml")),
            (Key.Distance, UnitFloat(distance, Unit.Pixels)),
            (Key.LocalLightingAngle, UnitFloat(angle, Unit.Angle)),
            (Key.UseGlobalAngle, Bool(False)),
            (Key.Blur, UnitFloat(blur, Unit.Pixels)),
            (Key.ChokeMatte, UnitFloat(0.0, Unit.Percent)),
            (Key.Noise, UnitFloat(0.0, Unit.Percent)),
            (
                Key.Color,
                Descriptor(
                    classID=b"RGBC",
                    items=[
                        (b"Rd  ", Double(color[0])),
                        (b"Grn ", Double(color[1])),
                        (b"Bl  ", Double(color[2])),
                    ],
                ),
            ),
        ],
    )
    block = DescriptorBlock2(
        classID=b"Lefx",
        items=[
            (b"masterFXSwitch", Bool(True)),
            (Key.Scale, UnitFloat(100.0, Unit.Percent)),
            (Key.DropShadow, shadow),
        ],
    )
    stream = io.BytesIO()
    block.write(stream)
    return stream.getvalue()


def b64(value):
    return base64.b64encode(value).decode("ascii")


def raw_fx(payload, key=b"lfx2"):
    return [{"key": b64(key), "data": b64(payload)}]


def make_layer(
    name,
    rgb,
    *,
    effects=None,
    uid=None,
    mask=None,
    width=2,
    height=2,
    x=0,
    y=0,
    **extra,
):
    image = torch.tensor([[[channel / 255.0 for channel in rgb]]], dtype=torch.float32)
    row = {
        "__haigc_layer_uid": uid or f"uid-{name}-{rgb}",
        "image": image.repeat(height, width, 1),
        "mask": mask,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }
    if effects is not None:
        row["raw_effects"] = effects
    row.update(extra)
    return row


def save_layers(tmp_path, prefix, rows, bg_config=None):
    target = tmp_path / prefix
    SavePSD.execute([prefix], None, None, [rows], bg_config, [str(target)])
    path = next(target.glob("*.psd"))
    return PSDImage.open(path), path


def leaf_layers(psd):
    return [layer for layer in psd.descendants() if not layer.is_group()]


def find_by_color(psd, rgb):
    for layer in leaf_layers(psd):
        pixel = np.asarray(layer.topil().convert("RGBA"))[0, 0, :3].tolist()
        if pixel == list(rgb):
            return layer
    raise AssertionError(f"未找到颜色 {rgb} 的图层")


def tag_codes(layer):
    return {getattr(key, "value", key) for key in layer._record.tagged_blocks.keys()}


def assert_lfx2(layer, payload, *, opacity, distance, blur, angle, color=(0.1, 0.2, 0.3)):
    assert extract_raw_effects(layer) == [{"key": b64(b"lfx2"), "data": b64(payload)}]
    shadows = list(layer.effects.find("DropShadow"))
    assert len(shadows) == 1
    shadow = shadows[0]
    assert layer.effects.enabled is True
    assert shadow.enabled is True
    assert shadow.opacity == opacity
    assert shadow.distance == distance
    assert shadow.angle == angle
    assert shadow.size == blur
    assert {key: float(value) for key, value in shadow.color.items()} == {
        b"Rd  ": color[0],
        b"Grn ": color[1],
        b"Bl  ": color[2],
    }


def assert_no_effect(layer):
    assert b"lfx2" not in tag_codes(layer)
    assert extract_raw_effects(layer) == []
    assert list(layer.effects.items) == []


PAYLOAD_A = lfx2_payload(opacity=50.0, distance=5.0, blur=4.0, angle=120.0)
PAYLOAD_B = lfx2_payload(opacity=35.0, distance=9.0, blur=7.0, angle=60.0, color=(0.4, 0.5, 0.6))


@pytest.mark.parametrize("reverse_order", [False, True])
@pytest.mark.parametrize("same_name", [False, True])
@pytest.mark.parametrize("with_background", [False, True])
@pytest.mark.parametrize("sorted_batch", [False, True])
def test_identity_matrix_real_save(tmp_path, reverse_order, same_name, with_background, sorted_batch):
    red = make_layer(
        "同名" if same_name else "红层",
        (255, 0, 0),
        uid="uid-red",
        effects=raw_fx(PAYLOAD_A),
    )
    blue = make_layer(
        "同名" if same_name else "蓝层",
        (0, 0, 255),
        uid="uid-blue",
        effects=raw_fx(PAYLOAD_B),
    )
    if sorted_batch:
        red.update(batch_index=0, layer_order=20)
        blue.update(batch_index=0, layer_order=10)
    rows = [blue, red] if reverse_order else [red, blue]
    background = (
        {
            "image": None,
            "color": "#FFFFFF",
            "opacity": 100,
            "locked": True,
            "adapt_mode": "背景适应图层(居中)",
        }
        if with_background
        else None
    )
    psd, _ = save_layers(tmp_path, "matrix", rows, background)
    red_layer = find_by_color(psd, (255, 0, 0))
    blue_layer = find_by_color(psd, (0, 0, 255))
    assert red_layer.name.rstrip("\x00") == ("同名" if same_name else "红层")
    assert blue_layer.name.rstrip("\x00") == ("同名" if same_name else "蓝层")
    assert red_layer.layer_id != blue_layer.layer_id
    assert_lfx2(red_layer, PAYLOAD_A, opacity=50.0, distance=5.0, blur=4.0, angle=120.0)
    assert_lfx2(
        blue_layer,
        PAYLOAD_B,
        opacity=35.0,
        distance=9.0,
        blur=7.0,
        angle=60.0,
        color=(0.4, 0.5, 0.6),
    )
    if with_background:
        background_layer = find_by_color(psd, (255, 255, 255))
        assert background_layer.name.rstrip("\x00") == "Background"
        assert_no_effect(background_layer)
        assert background_layer.locks == 7
        assert background_layer._record.tagged_blocks.get_data(Tag.PROTECTED_SETTING) == 7
        assert len(leaf_layers(psd)) == 3
    else:
        assert len(leaf_layers(psd)) == 2


@pytest.mark.parametrize("with_background", [False, True])
def test_effect_injection_preserves_names_ids_and_existing_blocks(tmp_path, with_background):
    background = (
        {
            "image": None,
            "color": "#FFFFFF",
            "opacity": 100,
            "locked": True,
            "adapt_mode": "背景适应图层(居中)",
        }
        if with_background
        else None
    )
    control_rows = [
        make_layer("同名", (255, 0, 0), uid="uid-red"),
        make_layer("同名", (0, 0, 255), uid="uid-blue"),
    ]
    effect_rows = [
        make_layer("同名", (255, 0, 0), uid="uid-red", effects=raw_fx(PAYLOAD_A)),
        make_layer("同名", (0, 0, 255), uid="uid-blue"),
    ]
    control, _ = save_layers(tmp_path, "control", control_rows, background)
    injected, _ = save_layers(tmp_path, "injected", effect_rows, background)
    for rgb in ((255, 0, 0), (0, 0, 255)):
        before = find_by_color(control, rgb)
        after = find_by_color(injected, rgb)
        assert after.name == before.name
        assert after.layer_id == before.layer_id
        assert tag_codes(after) - {b"lfx2"} == tag_codes(before)
    red = find_by_color(injected, (255, 0, 0))
    blue = find_by_color(injected, (0, 0, 255))
    assert_lfx2(red, PAYLOAD_A, opacity=50.0, distance=5.0, blur=4.0, angle=120.0)
    assert_no_effect(blue)
    if with_background:
        before_bg = find_by_color(control, (255, 255, 255))
        after_bg = find_by_color(injected, (255, 255, 255))
        assert after_bg.name == before_bg.name
        assert after_bg.layer_id == before_bg.layer_id
        assert after_bg.locks == before_bg.locks == 7
        assert after_bg._record.tagged_blocks.get_data(Tag.PROTECTED_SETTING) == 7
        assert tag_codes(after_bg) == tag_codes(before_bg)


def test_transparent_layer_with_effects_is_skipped_with_locatable_warning(tmp_path, caplog):
    red = make_layer("红层", (255, 0, 0), uid="uid-red", effects=raw_fx(PAYLOAD_A))
    transparent = make_layer(
        "透明层",
        (0, 255, 0),
        uid="uid-transparent",
        effects=raw_fx(PAYLOAD_B),
        mask=torch.zeros((2, 2)),
    )
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        psd, _ = save_layers(tmp_path, "transparent", [red, transparent])
    red_layer = find_by_color(psd, (255, 0, 0))
    assert_lfx2(red_layer, PAYLOAD_A, opacity=50.0, distance=5.0, blur=4.0, angle=120.0)
    assert len(leaf_layers(psd)) == 1
    assert "透明层" in caplog.text
    assert "全透明" in caplog.text
    assert "跳过" in caplog.text
    assert b64(PAYLOAD_B) not in caplog.text


WRONG_CLASS_PAYLOAD = b""
block = DescriptorBlock2(classID=b"nope", items=[])
stream = io.BytesIO()
block.write(stream)
WRONG_CLASS_PAYLOAD = stream.getvalue()
stream.close()

INVALID_EFFECT_CASES = [
    ("truncated-lrFX", raw_fx(b"\x00\x00\x00\x01", b"lrFX")),
    ("oversized-iOpa", raw_fx(b"\x00BAD-EXTRA", b"iOpa")),
    ("unverified-dsdw", raw_fx(b"BAD-EXTRA", b"dsdw")),
    ("non-list-array", np.array([1, 2])),
    ("bad-key-base64", [{"key": "***", "data": b64(PAYLOAD_A)}]),
    ("bad-data-base64", [{"key": b64(b"lfx2"), "data": "***"}]),
    ("unsupported-key", [{"key": b64(b"luni"), "data": b64(PAYLOAD_A)}]),
    ("short-key", [{"key": b64(b"lfx"), "data": b64(PAYLOAD_A)}]),
    ("garbage-lfx2", [{"key": b64(b"lfx2"), "data": b64(b"not-a-descriptor-MARKER")}]),
    ("wrong-descriptor-class", [{"key": b64(b"lfx2"), "data": b64(WRONG_CLASS_PAYLOAD)}]),
    ("empty-payload", [{"key": b64(b"lfx2"), "data": b64(b"")}]),
    ("missing-field", [{"key": b64(b"lfx2")}]),
    ("non-dict-entry", ["not-a-dict"]),
    ("non-list-raw-effects", "not-a-list"),
]


@pytest.mark.parametrize("case_name,effects", INVALID_EFFECT_CASES, ids=[c[0] for c in INVALID_EFFECT_CASES])
def test_invalid_effects_are_skipped_without_harming_other_layers(tmp_path, caplog, case_name, effects):
    red = make_layer("红层", (255, 100, 0), uid="uid-red", effects=raw_fx(PAYLOAD_A))
    bad = make_layer("异常层", (0, 255, 0), uid="uid-bad", effects=effects)
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        psd, _ = save_layers(tmp_path, "invalid", [red, bad])
    red_layer = find_by_color(psd, (255, 100, 0))
    bad_layer = find_by_color(psd, (0, 255, 0))
    assert_lfx2(red_layer, PAYLOAD_A, opacity=50.0, distance=5.0, blur=4.0, angle=120.0)
    assert bad_layer.fill_opacity == 255
    assert_no_effect(bad_layer)
    assert "异常层" in caplog.text
    assert "跳过" in caplog.text
    assert b64(PAYLOAD_A) not in caplog.text
    assert "not-a-descriptor-MARKER" not in caplog.text
    assert "BAD-EXTRA" not in caplog.text


def test_duplicate_key_keeps_first_effect_and_warns(tmp_path, caplog):
    red = make_layer(
        "重复层",
        (255, 0, 0),
        uid="uid-dup",
        effects=raw_fx(PAYLOAD_A) + raw_fx(PAYLOAD_B),
    )
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        psd, _ = save_layers(tmp_path, "duplicate", [red])
    red_layer = find_by_color(psd, (255, 0, 0))
    assert_lfx2(red_layer, PAYLOAD_A, opacity=50.0, distance=5.0, blur=4.0, angle=120.0)
    assert b64(PAYLOAD_A) not in caplog.text
    assert b64(PAYLOAD_B) not in caplog.text
    assert "重复层" in caplog.text
    assert "重复" in caplog.text


def test_duplicate_key_appends_only_one_record_block(caplog):
    row = make_layer(
        "重复块",
        (255, 0, 0),
        uid="uid-dup-block",
        effects=raw_fx(PAYLOAD_A) + raw_fx(PAYLOAD_B),
    )
    encoded = build_nested_image(row, 0, 0)
    psd = build_psd_object([encoded], 2, 2)
    record = psd.layer_and_mask_info.layer_info.layer_records[0]
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        inject_raw_effects(psd, [row], [(row, encoded, None)])
    lfx2_blocks = [block for block in record.blocks if getattr(block, "code", None) == b"lfx2"]
    assert len(lfx2_blocks) == 1
    assert lfx2_blocks[0].data == PAYLOAD_A
    assert "重复块" in caplog.text
    assert "重复" in caplog.text


def test_existing_block_is_not_overwritten_or_duplicated(tmp_path, caplog):
    row = make_layer("已有块", (255, 0, 0), uid="uid-existing", effects=raw_fx(PAYLOAD_B))
    encoded = build_nested_image(row, 0, 0)
    psd = build_psd_object([encoded], 2, 2)
    record = psd.layer_and_mask_info.layer_info.layer_records[0]
    record.blocks.append(GenericTaggedBlock(code=b"lfx2", data=PAYLOAD_A))
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        inject_raw_effects(psd, [row], [(row, encoded, None)])
    lfx2_blocks = [block for block in record.blocks if getattr(block, "code", None) == b"lfx2"]
    assert len(lfx2_blocks) == 1
    assert lfx2_blocks[0].data == PAYLOAD_A
    path = tmp_path / "existing.psd"
    write_psd_file(psd, str(path))
    leaf = PSDImage.open(path)[0]
    assert extract_raw_effects(leaf) == [{"key": b64(b"lfx2"), "data": b64(PAYLOAD_A)}]
    assert "已有块" in caplog.text
    assert "跳过" in caplog.text


def test_unmatched_or_stale_association_skips_without_injection(tmp_path, caplog):
    row = make_layer("失配层", (255, 0, 0), uid="uid-stale", effects=raw_fx(PAYLOAD_A))
    other = make_layer("另一层", (0, 0, 255), uid="uid-other")
    encoded = build_nested_image(row, 0, 0)
    stale_encoded = build_nested_image(other, 0, 0)
    psd = build_psd_object([encoded], 2, 2)
    record = psd.layer_and_mask_info.layer_info.layer_records[0]
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        inject_raw_effects(psd, [row], [(row, stale_encoded, None)])
    assert all(getattr(block, "code", None) != b"lfx2" for block in record.blocks)
    assert "失配层" in caplog.text
    assert "无法" in caplog.text or "跳过" in caplog.text


@pytest.mark.parametrize("target_first", [False, True])
def test_ambiguous_channel_identity_skips_without_injection(caplog, target_first):
    row = make_layer("歧义层", (255, 0, 0), uid="uid-amb", effects=raw_fx(PAYLOAD_A))
    other = make_layer("另一层", (0, 0, 255), uid="uid-other2")
    encoded = build_nested_image(row, 0, 0)
    encoded_other = build_nested_image(other, 0, 0)
    # 编码器会反转记录。目标先入索引时，只有歧义检查能阻止共享通道被当成唯一匹配。
    inputs = [encoded_other, encoded] if target_first else [encoded, encoded_other]
    psd = build_psd_object(inputs, 2, 2)
    records = psd.layer_and_mask_info.layer_info.layer_records
    target = next(
        record
        for record in records
        if any(getattr(channel, "image", None) is encoded.channels[0] for channel in record.channels.values())
    )
    assert (records[0] is target) == target_first
    neighbor = next(record for record in records if record is not target)
    next(iter(neighbor.channels.values())).image = encoded.channels[0]
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        inject_raw_effects(psd, [row], [(row, encoded, None)])
    assert all(
        getattr(block, "code", None) != b"lfx2" for record in records for block in record.blocks
    )
    assert "歧义层" in caplog.text
    assert "不唯一" in caplog.text or "无法" in caplog.text


def test_conflicting_target_records_skip_without_injection(caplog):
    row1 = make_layer("目标一", (255, 0, 0), uid="uid-target1", effects=raw_fx(PAYLOAD_A))
    row2 = make_layer("目标二", (0, 0, 255), uid="uid-target2", effects=raw_fx(PAYLOAD_B))
    encoded = build_nested_image(row1, 0, 0)
    psd = build_psd_object([encoded], 2, 2)
    record = psd.layer_and_mask_info.layer_info.layer_records[0]
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        inject_raw_effects(psd, [row1, row2], [(row1, encoded, None), (row2, encoded, None)])
    assert all(getattr(block, "code", None) != b"lfx2" for block in record.blocks)
    assert "目标一" in caplog.text and "目标二" in caplog.text
    assert "冲突" in caplog.text or "无法" in caplog.text


def test_grouped_batch_layers_skip_with_warning_while_flat_layer_injects(tmp_path, caplog):
    flat = make_layer("公共层", (0, 255, 0), uid="uid-flat", effects=raw_fx(PAYLOAD_A))
    batch0 = make_layer(
        "批次层0", (255, 0, 0), uid="uid-b0", effects=raw_fx(PAYLOAD_B), batch_index=0
    )
    batch1 = make_layer(
        "批次层1", (0, 0, 255), uid="uid-b1", effects=raw_fx(PAYLOAD_B), batch_index=1
    )
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        psd, _ = save_layers(tmp_path, "grouped", [flat, batch0, batch1])
    flat_layer = find_by_color(psd, (0, 255, 0))
    assert_lfx2(flat_layer, PAYLOAD_A, opacity=50.0, distance=5.0, blur=4.0, angle=120.0)
    assert_no_effect(find_by_color(psd, (255, 0, 0)))
    assert_no_effect(find_by_color(psd, (0, 0, 255)))
    group_names = {layer.name.rstrip("\x00") for layer in psd if layer.is_group()}
    assert group_names == {"批次 1", "批次 2"}
    assert "批次 1" in caplog.text and "批次 2" in caplog.text
    assert "批次层0" in caplog.text and "批次层1" in caplog.text
    assert "跳过" in caplog.text


def test_absent_and_empty_raw_effects_produce_identical_psd_bytes(tmp_path):
    rows = [
        make_layer("红层", (255, 0, 0), uid="uid-red"),
        make_layer("蓝层", (0, 0, 255), uid="uid-blue"),
    ]
    _, absent_path = save_layers(tmp_path, "absent", rows)
    empty_rows = [
        make_layer("红层", (255, 0, 0), uid="uid-red", effects=[]),
        make_layer("蓝层", (0, 0, 255), uid="uid-blue", effects=[]),
    ]
    _, empty_path = save_layers(tmp_path, "empty", empty_rows)
    assert absent_path.read_bytes() == empty_path.read_bytes()


@pytest.mark.parametrize(
    "bad_shadow",
    [
        Bool(True),
        Descriptor(classID=b"DrSh", items=[(Key.Enabled, Double(1.0))]),
        Descriptor(classID=b"DrSh", items=[(Key.Opacity, UnitFloat(101.0, Unit.Percent))]),
    ],
    ids=["wrong-type", "wrong-enabled", "wrong-opacity"],
)
def test_invalid_shadow_does_not_displace_valid_duplicate(tmp_path, caplog, bad_shadow):
    invalid = DescriptorBlock2(
        classID=b"Lefx", items=[(b"masterFXSwitch", Bool(True)), (Key.DropShadow, bad_shadow)]
    ).tobytes()
    row = make_layer("红层", (255, 0, 0), effects=raw_fx(invalid) + raw_fx(PAYLOAD_A))
    with caplog.at_level(logging.WARNING, logger="mediatoolkit.core.psd_write"):
        psd, _ = save_layers(tmp_path, "invalid_shadow", [row])
    assert_lfx2(psd[0], PAYLOAD_A, opacity=50, distance=5, blur=4, angle=120)
    assert "红层" in caplog.text and "跳过" in caplog.text


def test_valid_legacy_and_fill_opacity_coexist_with_lfx2(tmp_path):
    from psd_tools.constants import EffectOSType
    from psd_tools.psd.effects_layer import CommonStateInfo, EffectsLayer

    legacy = EffectsLayer(items=[(EffectOSType.COMMON_STATE, CommonStateInfo())]).tobytes()
    effects = raw_fx(legacy, b"lrFX") + raw_fx(b"\x80\x00\x00\x00", b"iOpa") + raw_fx(PAYLOAD_A)
    row = make_layer("红层", (255, 0, 0), effects=effects)
    psd, _ = save_layers(tmp_path, "legacy", [row])
    leaf = psd[0]
    assert leaf.fill_opacity == 128
    assert isinstance(leaf._record.tagged_blocks[b"lrFX"].data, EffectsLayer)
    assert {item["key"]: item["data"] for item in extract_raw_effects(leaf)} == {
        item["key"]: item["data"] for item in effects
    }
    assert [shadow.opacity for shadow in leaf.effects.find("DropShadow")] == [50]
