"""pytoshop PSD 写入：惰性导入、混合模式映射、背景适配与画布计算。

图层混合模式按名称写入。pytoshop 在执行时惰性导入，缺失时报中文错误，不影响节点注册。
"""

import base64
import io
import logging
import os
import struct

import numpy as np
import torch

from .psd_layers import LAYER_UID_KEY, hex_to_rgb

logger = logging.getLogger(__name__)

# 只允许约定的 16 对名称，组的 pass_through 由 build_batch_group 单独设置。
_BLEND_MODES = {
    "正常": "normal",
    "正片叠底": "multiply",
    "滤色": "screen",
    "叠加": "overlay",
    "变暗": "darken",
    "变亮": "lighten",
    "颜色减淡": "color_dodge",
    "颜色加深": "color_burn",
    "强光": "hard_light",
    "柔光": "soft_light",
    "差值": "difference",
    "排除": "exclusion",
    "色相": "hue",
    "饱和度": "saturation",
    "颜色": "color",
    "明度": "luminosity",
}
_BLEND_MODES.update({name: name for name in _BLEND_MODES.values()})


def get_blend_mode(mode_name):
    """按中英文名称查找写入枚举，空值和未知名称回退 normal。"""
    modes = import_pytoshop_enums().BlendMode
    name = str(mode_name).strip() if mode_name else ""
    return modes[_BLEND_MODES.get(name, "normal")]


def import_pytoshop_enums():
    try:
        from pytoshop import enums
    except ImportError as error:
        raise RuntimeError("缺少依赖：pytoshop。请用运行 ComfyUI 的 Python 安装节点包的 requirements.txt，然后重启 ComfyUI。") from error
    return enums


def psd_blend_mode_to_name(blend_mode) -> str:
    """pytoshop 枚举/字符串 → 小写名（旧 psd_blend_mode_to_name 一致）。"""
    if blend_mode is None:
        return "normal"
    if hasattr(blend_mode, "name"):
        return str(blend_mode.name).lower()
    value = str(blend_mode).strip().lower()
    if value.startswith("blendmode."):
        value = value.split(".", 1)[1]
    return value or "normal"


def resolve_adapt_mode(adapt_mode: str, config: dict) -> str:
    """背景适应模式的旧别名归一（haigc_psd.py:1718-1739 / 1924-1932）。"""
    if adapt_mode == "无":
        if config.get("adapt_layers_to_bg"):
            return "图层适应背景(居中)"
        if config.get("adapt_to_layer_size"):
            return "背景适应图层(拉伸)"
        return "背景适应图层(居中)"
    if adapt_mode == "背景适应图层":
        return "背景适应图层(拉伸)"
    return adapt_mode


def resize_tensor_bilinear(tensor, target_h: int, target_w: int):
    """[H,W,C] → [target_h,target_w,C] 双线性（旧 interpolate 模式/参数一致）。"""
    permuted = tensor.unsqueeze(0).permute(0, 3, 1, 2)
    resized = torch.nn.functional.interpolate(permuted, size=(target_h, target_w), mode="bilinear", align_corners=False)
    return resized.permute(0, 2, 3, 1).squeeze(0)


def blend_numpy(bg, fg, mode, opacity):
    """NumPy Photoshop 合成（预览用；旧 blend_numpy 逐行一致，haigc_psd.py:446-538）。"""
    alpha_fg = fg[:, :, 3:] * opacity
    alpha_bg = bg[:, :, 3:]

    rgb_fg = fg[:, :, :3]
    rgb_bg = bg[:, :, :3]

    def get_blended_rgb(b, s, m):
        if m in ["normal", "正常"]:
            return s
        if m in ["multiply", "正片叠底"]:
            return b * s
        if m in ["screen", "滤色"]:
            return 1 - (1 - b) * (1 - s)
        if m in ["overlay", "叠加"]:
            mask = b < 0.5
            res = np.zeros_like(b)
            res[mask] = 2 * b[mask] * s[mask]
            res[~mask] = 1 - 2 * (1 - b[~mask]) * (1 - s[~mask])
            return res
        if m in ["soft_light", "柔光"]:
            mask = s < 0.5
            res = np.zeros_like(b)
            res[mask] = 2 * b[mask] * s[mask] + (b[mask] ** 2) * (1 - 2 * s[mask])
            res[~mask] = 2 * b[~mask] * (1 - s[~mask]) + np.sqrt(np.maximum(b[~mask], 0)) * (2 * s[~mask] - 1)
            return res
        if m in ["hard_light", "强光"]:
            mask = s < 0.5
            res = np.zeros_like(b)
            res[mask] = 2 * s[mask] * b[mask]
            res[~mask] = 1 - 2 * (1 - s[~mask]) * (1 - b[~mask])
            return res
        if m in ["darken", "变暗"]:
            return np.minimum(b, s)
        if m in ["lighten", "变亮"]:
            return np.maximum(b, s)
        if m in ["color_dodge", "颜色减淡"]:
            denom = 1 - s
            denom[denom == 0] = 1e-6
            return np.minimum(1, b / denom)
        if m in ["color_burn", "颜色加深"]:
            s_safe = s.copy()
            s_safe[s_safe == 0] = 1e-6
            return 1 - np.minimum(1, (1 - b) / s_safe)
        if m in ["difference", "差值"]:
            return np.abs(b - s)
        if m in ["exclusion", "排除"]:
            return b + s - 2 * b * s
        if m in ["hue", "色相"]:
            return set_lum(set_sat(s, get_sat(b)), get_lum(b))
        if m in ["saturation", "饱和度"]:
            return set_lum(set_sat(b, get_sat(s)), get_lum(b))
        if m in ["color", "颜色"]:
            return set_lum(s, get_lum(b))
        if m in ["luminosity", "明度"]:
            return set_lum(b, get_lum(s))
        return s

    blended_rgb = get_blended_rgb(rgb_bg, rgb_fg, mode)

    term1 = (1 - alpha_bg) * alpha_fg * rgb_fg
    term2 = (1 - alpha_fg) * alpha_bg * rgb_bg
    term3 = alpha_bg * alpha_fg * blended_rgb

    out_rgb_premul = term1 + term2 + term3
    out_alpha = alpha_fg + alpha_bg * (1 - alpha_fg)

    mask_sq = out_alpha[:, :, 0] == 0
    out_rgb = np.zeros_like(out_rgb_premul)
    out_rgb[~mask_sq] = out_rgb_premul[~mask_sq] / out_alpha[~mask_sq]

    return np.concatenate([out_rgb, out_alpha], axis=2)


def get_lum(rgb):
    return 0.3 * rgb[:, :, 0] + 0.59 * rgb[:, :, 1] + 0.11 * rgb[:, :, 2]


def clip_color(rgb):
    lum = get_lum(rgb)
    n = np.min(rgb, axis=2)
    x = np.max(rgb, axis=2)

    mask_n = n < 0
    if np.any(mask_n):
        l_masked = lum[mask_n]
        n_masked = n[mask_n]
        denom = l_masked - n_masked
        denom[denom == 0] = 1e-6
        l_exp = l_masked[:, None]
        denom_exp = denom[:, None]
        rgb_masked = rgb[mask_n]
        rgb[mask_n] = l_exp + (((rgb_masked - l_exp) * l_exp) / denom_exp)

    x = np.max(rgb, axis=2)
    mask_x = x > 1
    if np.any(mask_x):
        l_masked = lum[mask_x]
        x_masked = x[mask_x]
        denom = x_masked - l_masked
        denom[denom == 0] = 1e-6
        l_exp = l_masked[:, None]
        denom_exp = denom[:, None]
        rgb_masked = rgb[mask_x]
        rgb[mask_x] = l_exp + (((rgb_masked - l_exp) * (1 - l_exp)) / denom_exp)

    return rgb


def set_lum(rgb, lum):
    delta = lum - get_lum(rgb)
    rgb = rgb + delta[:, :, None]
    return clip_color(rgb)


def get_sat(rgb):
    return np.max(rgb, axis=2) - np.min(rgb, axis=2)


def set_sat(rgb, saturation):
    idx = np.argsort(rgb, axis=2)
    sorted_rgb = np.take_along_axis(rgb, idx, axis=2)

    c_min = sorted_rgb[:, :, 0]
    c_mid = sorted_rgb[:, :, 1]
    c_max = sorted_rgb[:, :, 2]

    mask_gt = c_max > c_min
    new_mid = np.zeros_like(c_mid)
    new_max = np.zeros_like(c_max)

    if np.any(mask_gt):
        denom = c_max[mask_gt] - c_min[mask_gt]
        denom[denom == 0] = 1e-6
        new_mid[mask_gt] = ((c_mid[mask_gt] - c_min[mask_gt]) * saturation[mask_gt]) / denom
        new_max[mask_gt] = saturation[mask_gt]

    res_sorted = np.stack([np.zeros_like(c_min), new_mid, new_max], axis=2)
    res = np.zeros_like(rgb)
    np.put_along_axis(res, idx, res_sorted, axis=2)
    return res


def compute_canvas_bounds(layers, bg_config):
    """画布边界与背景适配（旧 save_psd 1705-1864 分支，含缺陷冻结）。返回 (min_x, min_y, max_x, max_y)。"""
    if not layers and (bg_config is None or bg_config.get("image") is None):
        return 0, 0, 512, 512

    min_x, min_y = 0, 0
    max_x, max_y = 0, 0

    has_bg_image = bool(bg_config) and bg_config.get("image") is not None
    adapt_mode = resolve_adapt_mode(bg_config.get("adapt_mode", "背景适应图层(居中)") if bg_config else "背景适应图层(居中)", bg_config or {})

    if has_bg_image and adapt_mode == "图层适应背景(居中)":
        bg_img = bg_config["image"]
        canvas_w, canvas_h = int(bg_img.shape[1]), int(bg_img.shape[2])
        min_x, min_y = 0, 0

        if layers:
            g_min_x = layers[0].get("x", 0)
            g_min_y = layers[0].get("y", 0)
            g_max_x = g_min_x + layers[0].get("width", 0)
            g_max_y = g_min_y + layers[0].get("height", 0)
            for layer in layers:
                lx = layer.get("x", 0)
                ly = layer.get("y", 0)
                lw = layer.get("width", 0)
                lh = layer.get("height", 0)
                if lx < g_min_x:
                    g_min_x = lx
                if ly < g_min_y:
                    g_min_y = ly
                if lx + lw > g_max_x:
                    g_max_x = lx + lw
                if ly + lh > g_max_y:
                    g_max_y = ly + lh

            group_w = g_max_x - g_min_x
            group_h = g_max_y - g_min_y

            scale = 1.0
            if group_w > 0 and group_h > 0:
                scale = min(canvas_w / group_w, canvas_h / group_h)

            new_group_w = int(group_w * scale)
            new_group_h = int(group_h * scale)
            offset_x = (canvas_w - new_group_w) // 2
            offset_y = (canvas_h - new_group_h) // 2

            for layer in layers:
                old_x = layer.get("x", 0)
                old_y = layer.get("y", 0)
                old_w = layer.get("width", 0)
                old_h = layer.get("height", 0)
                new_w = int(old_w * scale)
                new_h = int(old_h * scale)
                rel_x = old_x - g_min_x
                rel_y = old_y - g_min_y
                layer["x"] = offset_x + int(rel_x * scale)
                layer["y"] = offset_y + int(rel_y * scale)
                layer["width"] = new_w
                layer["height"] = new_h

                img_tensor = layer["image"]
                if new_w > 0 and new_h > 0 and (new_w != old_w or new_h != old_h):
                    layer["image"] = resize_tensor_bilinear(img_tensor, new_h, new_w)
                    if layer.get("mask") is not None:
                        mask_tensor = layer["mask"]
                        mask_permuted = mask_tensor.unsqueeze(0).unsqueeze(0)
                        mask_resized = torch.nn.functional.interpolate(
                            mask_permuted, size=(new_h, new_w), mode="bilinear", align_corners=False
                        )
                        layer["mask"] = mask_resized.squeeze(0).squeeze(0)
        # 旧分支在此处直接返回 bg 尺寸为 max（1745-1747），不再与图层扩展边界。
        return min_x, min_y, canvas_w, canvas_h

    should_use_bg_size = has_bg_image and (adapt_mode == "无" or not layers)
    if should_use_bg_size:
        bg_img = bg_config["image"]
        # 旧分支用 shape[1]/shape[2] 取背景宽高（1836-1839，四维 [B,H,W,C] 输入）；冻结保留。
        max_x = int(bg_img.shape[1])
        max_y = int(bg_img.shape[2])
    if layers:
        first = layers[0]
        if not should_use_bg_size:
            min_x = first.get("x", 0)
            min_y = first.get("y", 0)
            max_x = min_x + first.get("width", 512)
            max_y = min_y + first.get("height", 512)
        for layer in layers:
            lx = layer.get("x", 0)
            ly = layer.get("y", 0)
            lw = layer.get("width", 0)
            lh = layer.get("height", 0)
            if lx < min_x:
                min_x = lx
            if ly < min_y:
                min_y = ly
            if lx + lw > max_x:
                max_x = lx + lw
            if ly + lh > max_y:
                max_y = ly + lh
    return min_x, min_y, max_x, max_y


def build_psd_object(output_layers, canvas_width: int, canvas_height: int):
    """nested_layers → PSD 对象（RLE 优先、packbits 缺失回退 raw；旧 2133-2164 规则）。

    返回对象而非 bytes：调用方（save_psd）在写盘前还要 inject_raw_effects 与
    lock_background_layer，bytes 形态无法完成这两步注入。
    """
    pytoshop_enums = import_pytoshop_enums()
    try:
        from pytoshop.user import nested_layers
    except ImportError as error:
        raise RuntimeError("缺少依赖：pytoshop。请用运行 ComfyUI 的 Python 安装节点包的 requirements.txt，然后重启 ComfyUI。") from error

    try:
        from pytoshop import codecs as psd_codecs

        packbits_available = hasattr(psd_codecs, "packbits")
    except Exception:
        packbits_available = False

    preferred_compression = pytoshop_enums.Compression.rle if packbits_available else pytoshop_enums.Compression.raw
    try:
        return nested_layers.nested_layers_to_psd(
            output_layers,
            color_mode=pytoshop_enums.ColorMode.rgb,
            depth=8,
            size=(canvas_width, canvas_height),
            compression=preferred_compression,
        )
    except Exception as error:
        message = repr(error)
        is_packbits_issue = ("packbits" in message) and isinstance(error, (NameError, ModuleNotFoundError, ImportError))
        if not is_packbits_issue:
            raise
        return nested_layers.nested_layers_to_psd(
            output_layers,
            color_mode=pytoshop_enums.ColorMode.rgb,
            depth=8,
            size=(canvas_width, canvas_height),
            compression=pytoshop_enums.Compression.raw,
        )


# 读取侧可以保留未知格式的原始块。写入侧只接受有对应校验的类型。
_WRITABLE_EFFECT_KEYS = {b"lfx2", b"lrFX", b"iOpa"}


def _decode_effect_base64(value):
    if isinstance(value, str):
        raw = value.encode("ascii")
    elif isinstance(value, bytes):
        raw = value
    else:
        raise TypeError("effect field must be str or bytes")
    return base64.b64decode(raw, validate=True)


def _lfx2_payload_error(data):
    try:
        from psd_tools.psd.descriptor import Bool, Descriptor, DescriptorBlock2, UnitFloat
        from psd_tools.terminology import Key, Unit
    except ImportError:
        return "缺少 psd-tools，无法校验 lfx2 载荷"
    stream = io.BytesIO(data)
    try:
        descriptor = DescriptorBlock2.read(stream)
    except Exception:
        return "载荷不是可解析的 lfx2 描述符"
    class_id = getattr(descriptor, "classID", None)
    class_id = getattr(class_id, "value", class_id)
    if class_id != b"Lefx":
        return "lfx2 描述符类不是 Lefx"
    if Key.DropShadow in descriptor:
        shadow = descriptor[Key.DropShadow]
        if not isinstance(shadow, Descriptor) or shadow.classID != b"DrSh":
            return "投影必须为 DrSh 描述符"
        if Key.Enabled in shadow and not isinstance(shadow[Key.Enabled], Bool):
            return "投影启用标志无效"
        if Key.Opacity in shadow:
            opacity = shadow[Key.Opacity]
            if not isinstance(opacity, UnitFloat) or opacity.unit != Unit.Percent or not 0 <= opacity.value <= 100:
                return "投影不透明度无效"
    if len(data) - stream.tell() > 3 or any(data[stream.tell():]):
        return "lfx2 载荷尾部填充无效"
    return None


def _raw_effect_payload_error(key, data):
    if not data:
        return "载荷为空"
    if key == b"lfx2":
        return _lfx2_payload_error(data)
    if key == b"iOpa":
        if len(data) not in (1, 4) or any(data[1:]):
            return "填充不透明度长度或填充无效"
        return None
    if key == b"lrFX":
        try:
            from psd_tools.psd.effects_layer import EffectsLayer
        except ImportError:
            return "缺少 psd-tools，无法校验 lrFX 载荷"
        try:
            legacy = EffectsLayer.frombytes(data)
            canonical = legacy.tobytes()
        except Exception:
            return "无法解析 lrFX 效果记录"
        # 允许省略结尾的对齐零字节，拒绝解析器忽略的额外数据。
        padding = len(canonical) - len(data)
        if legacy.version != 0 or not 0 <= padding <= 3 or data.ljust(len(canonical), b"\0") != canonical:
            return "lrFX 版本或记录内容无法验证"
        return None
    return "缺少对应的载荷校验"


def _effect_layer_label(index, layer):
    name = layer.get("name") if isinstance(layer, dict) else None
    uid = layer.get(LAYER_UID_KEY) if isinstance(layer, dict) else None
    label = f"图层 {index}「{name if isinstance(name, str) else ''}」"
    if isinstance(uid, str) and uid:
        label += f"({uid})"
    return label


def _effect_channel_index(records):
    channel_owners = {}
    ambiguous_channels = set()
    records_by_id = {}
    for record in records:
        records_by_id[id(record)] = record
        channels = getattr(record, "channels", None) or {}
        if not hasattr(channels, "values"):
            continue
        for channel_data in channels.values():
            try:
                image = getattr(channel_data, "image", None)
            except Exception:
                image = None
            if not isinstance(image, np.ndarray):
                continue
            channel_id = id(image)
            owner = channel_owners.get(channel_id)
            if owner is not None and owner is not record:
                ambiguous_channels.add(channel_id)
            elif owner is None and channel_id not in ambiguous_channels:
                channel_owners[channel_id] = record
    return channel_owners, ambiguous_channels, records_by_id


def _resolve_effect_record(encoded, channel_owners, ambiguous_channels, records_by_id):
    channels = getattr(encoded, "channels", None)
    if not isinstance(channels, dict) or not channels:
        return None, "编码对象缺少通道身份"
    owners = set()
    for image in channels.values():
        if not isinstance(image, np.ndarray):
            return None, "通道数据身份不可验证"
        channel_id = id(image)
        if channel_id in ambiguous_channels:
            return None, "通道身份映射不唯一"
        record = channel_owners.get(channel_id)
        if record is None:
            return None, "无法找到对应叶层记录（可能因全透明被编码器省略）"
        owners.add(id(record))
    if len(owners) != 1:
        return None, "通道身份无法唯一定位目标叶层"
    record = records_by_id[next(iter(owners))]
    if not getattr(record, "channels", None) or getattr(record, "pixel_data_irrelevant", False):
        return None, "目标记录不是可注入叶层"
    return record, None


def _inject_effects_into_record(record, effects, label):
    blocks = getattr(record, "blocks", None)
    if not isinstance(blocks, list):
        logger.warning("PSD 效果块跳过：%s 目标记录缺少块列表", label)
        return
    existing_codes = {getattr(block, "code", None) for block in blocks}
    seen_keys = set()
    for effect_index, effect in enumerate(effects, 1):
        if not isinstance(effect, dict) or "key" not in effect or "data" not in effect:
            logger.warning("PSD 效果块跳过：%s 第 %d 项缺少键或载荷", label, effect_index)
            continue
        try:
            key = _decode_effect_base64(effect["key"])
        except Exception:
            logger.warning("PSD 效果块跳过：%s 第 %d 项键 Base64 无效", label, effect_index)
            continue
        if len(key) != 4 or key not in _WRITABLE_EFFECT_KEYS:
            logger.warning("PSD 效果块跳过：%s 第 %d 项键不受支持", label, effect_index)
            continue
        key_text = key.decode("ascii", "replace")
        try:
            data = _decode_effect_base64(effect["data"])
        except Exception:
            logger.warning("PSD 效果块跳过：%s 第 %d 项键 %s 载荷 Base64 无效", label, effect_index, key_text)
            continue
        payload_error = _raw_effect_payload_error(key, data)
        if payload_error:
            logger.warning("PSD 效果块跳过：%s 第 %d 项键 %s %s", label, effect_index, key_text, payload_error)
            continue
        if key in seen_keys:
            logger.warning("PSD 效果块跳过：%s 第 %d 项键 %s 重复，跳过", label, effect_index, key_text)
            continue
        seen_keys.add(key)
        if key in existing_codes:
            logger.warning("PSD 效果块跳过：%s 第 %d 项键 %s 已存在，跳过", label, effect_index, key_text)
            continue
        try:
            from pytoshop.tagged_block import GenericTaggedBlock

            blocks.append(GenericTaggedBlock(code=key, data=data))
            existing_codes.add(key)
        except Exception:
            logger.warning("注入效果块失败：%s 第 %d 项键 %s", label, effect_index, key_text)


def inject_raw_effects(psd, layer_rows, encoded_pairs=None):
    """按源图层关联与通道身份定位目标叶层，仅追加未冲突的受支持效果块。"""
    try:
        rows = list(layer_rows) if layer_rows is not None else []
        pairs = list(encoded_pairs) if encoded_pairs is not None else []
        pairs_by_row = {}
        group_by_row = {}
        for entry in pairs:
            if not isinstance(entry, tuple) or len(entry) != 3:
                continue
            layer, encoded, group_label = entry
            pairs_by_row[id(layer)] = encoded
            group_by_row[id(layer)] = group_label
        pending = []
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict) or "raw_effects" not in row:
                continue
            effects = row.get("raw_effects")
            if effects is None or (isinstance(effects, list) and not effects):
                continue
            label = _effect_layer_label(index, row)
            if not isinstance(effects, list):
                logger.warning("PSD 效果块跳过：%s 的 raw_effects 格式无效", label)
                continue
            group_label = group_by_row.get(id(row))
            if group_label:
                logger.warning("PSD 效果块跳过：%s 位于分组「%s」，暂不支持分组注入", label, group_label)
                continue
            pending.append((row, effects, label))
        if not pending:
            return
        if not pairs:
            for _, _, label in pending:
                logger.warning("PSD 效果块跳过：%s 缺少编码对象关联，无法定位目标叶层", label)
            return
        records = []
        if hasattr(psd, "layer_and_mask_info") and psd.layer_and_mask_info:
            layer_info = getattr(psd.layer_and_mask_info, "layer_info", None)
            records = list(getattr(layer_info, "layer_records", []) or [])
        channel_owners, ambiguous_channels, records_by_id = _effect_channel_index(records)
        resolved = []
        for row, effects, label in pending:
            encoded = pairs_by_row.get(id(row))
            if encoded is None:
                logger.warning("PSD 效果块跳过：%s 缺少编码对象关联，无法定位目标叶层", label)
                continue
            record, reason = _resolve_effect_record(
                encoded, channel_owners, ambiguous_channels, records_by_id
            )
            if record is None:
                logger.warning("PSD 效果块跳过：%s %s，已跳过 %d 项", label, reason, len(effects))
                continue
            resolved.append((effects, label, record))
        target_counts = {}
        for _, _, record in resolved:
            target_counts[id(record)] = target_counts.get(id(record), 0) + 1
        for effects, label, record in resolved:
            if target_counts[id(record)] > 1:
                logger.warning("PSD 效果块跳过：%s 的目标记录与其他图层冲突，无法唯一定位", label)
                continue
            _inject_effects_into_record(record, effects, label)
    except Exception as exc:
        logger.warning("处理效果注入时出错：%s", type(exc).__name__)


def lock_background_layer(psd, bg_config):
    """锁定 Background 层（旧 2198-2217；transparency_protected + lspf 块；失败仅记日志）。"""
    if not (bg_config and bg_config.get("locked")):
        return
    if not (hasattr(psd, "layer_and_mask_info") and psd.layer_and_mask_info):
        return
    try:
        layer_records = psd.layer_and_mask_info.layer_info.layer_records
        for layer_record in layer_records:
            if layer_record.name == "Background":
                if hasattr(layer_record, "transparency_protected"):
                    layer_record.transparency_protected = True
                try:
                    lock_flags = (1 << 0) | (1 << 1) | (1 << 2)
                    from pytoshop.tagged_block import GenericTaggedBlock

                    lspf_block = GenericTaggedBlock(code=b"lspf", data=struct.pack(">I", lock_flags))
                    layer_record.blocks.append(lspf_block)
                except Exception as exc:
                    logger.warning("PSD 背景锁定块写入失败：%s", exc)
    except Exception as exc:
        logger.warning("PSD 背景锁定处理失败：%s", exc)


def build_background_layer(bg_config, canvas_width: int, canvas_height: int, canvas_min_x: int, canvas_min_y: int):
    """构造背景 nested_layers.Image（旧 1922-2044 规则）。返回 (bg_layer, bg_tensor)。"""
    pytoshop_enums = import_pytoshop_enums()
    from pytoshop.user import nested_layers

    bg_tensor = None
    adapt_bg_mode = resolve_adapt_mode(bg_config.get("adapt_mode", "背景适应图层(居中)"), bg_config)

    if bg_config.get("image") is not None:
        bg_tensor = bg_config["image"][0]
        if adapt_bg_mode == "背景适应图层(拉伸)":
            bg_tensor = resize_tensor_bilinear(bg_tensor, canvas_height, canvas_width)
        elif adapt_bg_mode == "背景适应图层(居中)":
            bg_h_raw, bg_w_raw = int(bg_tensor.shape[0]), int(bg_tensor.shape[1])
            if bg_w_raw > 0 and bg_h_raw > 0:
                scale = max(canvas_width / bg_w_raw, canvas_height / bg_h_raw)
                new_bg_w = int(bg_w_raw * scale)
                new_bg_h = int(bg_h_raw * scale)
                bg_permuted = bg_tensor.unsqueeze(0).permute(0, 3, 1, 2)
                bg_resized = torch.nn.functional.interpolate(
                    bg_permuted, size=(new_bg_h, new_bg_w), mode="bilinear", align_corners=False
                )
                start_x = max(0, (new_bg_w - canvas_width) // 2)
                start_y = max(0, (new_bg_h - canvas_height) // 2)
                end_x = start_x + canvas_width
                end_y = start_y + canvas_height
                cropped = bg_resized[:, :, start_y:end_y, start_x:end_x]
                pad_h = canvas_height - cropped.shape[2]
                pad_w = canvas_width - cropped.shape[3]
                if pad_h > 0 or pad_w > 0:
                    cropped = torch.nn.functional.pad(cropped, (0, pad_w, 0, pad_h), mode="constant", value=0)
                bg_tensor = cropped.permute(0, 2, 3, 1).squeeze(0)
    else:
        rgb = hex_to_rgb(bg_config.get("color", "#FFFFFF"))
        if not rgb:
            rgb = (255, 255, 255)
        r, g, b = [c / 255.0 for c in rgb]
        bg_tensor = torch.tensor([[[r, g, b]]]).repeat(canvas_height, canvas_width, 1)

    bg_h, bg_w, bg_c = int(bg_tensor.shape[0]), int(bg_tensor.shape[1]), int(bg_tensor.shape[2])
    bg_np = (bg_tensor.cpu().numpy() * 255.0).clip(0, 255).astype(np.uint8)
    bg_alpha = bg_np[:, :, 3] if bg_c == 4 else np.full((bg_h, bg_w), 255, dtype=np.uint8)

    if bg_config.get("image") is not None and adapt_bg_mode == "无":
        bg_left = 0 - canvas_min_x
        bg_top = 0 - canvas_min_y
    else:
        bg_left = 0
        bg_top = 0

    bg_opacity = int(bg_config.get("opacity", 100) * 255 / 100)
    bg_layer = nested_layers.Image(
        name="Background",
        visible=True,
        opacity=bg_opacity,
        group_id=0,
        blend_mode=pytoshop_enums.BlendMode.normal,
        top=bg_top,
        left=bg_left,
        bottom=bg_top + bg_h,
        right=bg_left + bg_w,
        channels={0: bg_np[:, :, 0], 1: bg_np[:, :, 1], 2: bg_np[:, :, 2], -1: bg_alpha},
    )
    return bg_layer, bg_tensor


def build_nested_image(layer_data, canvas_min_x: int, canvas_min_y: int):
    """图层 dict → pytoshop nested_layers.Image（旧 build_nested_image 1876-1919）。"""
    import_pytoshop_enums()  # 缺 pytoshop 时在此抛中文错误
    from pytoshop.user import nested_layers

    img_tensor = layer_data["image"]
    height, width, channels = int(img_tensor.shape[0]), int(img_tensor.shape[1]), int(img_tensor.shape[2])
    img_np = (img_tensor.cpu().numpy() * 255.0).clip(0, 255).astype(np.uint8)

    mask_np = img_np[:, :, 3] if channels == 4 else None
    if layer_data.get("mask") is not None:
        m_tensor = layer_data["mask"]
        mask_np = (m_tensor.cpu().numpy() * 255.0).clip(0, 255).astype(np.uint8)
    if mask_np is None:
        mask_np = np.full((height, width), 255, dtype=np.uint8)

    name = (layer_data.get("name", "") or "").replace("\x00", "")
    opacity = layer_data.get("opacity", 255)
    blend_mode = get_blend_mode(layer_data.get("blend_mode", "normal"))
    final_left = int(layer_data.get("x", 0)) - canvas_min_x
    final_top = int(layer_data.get("y", 0)) - canvas_min_y

    return nested_layers.Image(
        name=name,
        visible=True,
        opacity=opacity,
        group_id=0,
        blend_mode=blend_mode,
        top=final_top,
        left=final_left,
        bottom=final_top + height,
        right=final_left + width,
        channels={0: img_np[:, :, 0], 1: img_np[:, :, 1], 2: img_np[:, :, 2], -1: mask_np},
    )


def build_batch_group(name, child_layers):
    """构造批次分组 nested_layers.Group（旧 save_psd 分组编码规则）。"""
    pytoshop_enums = import_pytoshop_enums()
    from pytoshop.user import nested_layers

    return nested_layers.Group(
        name=name.replace("\x00", ""),
        visible=True,
        opacity=255,
        group_id=0,
        blend_mode=pytoshop_enums.BlendMode.pass_through,
        layers=child_layers,
        closed=True,
    )


def write_psd_file(psd, file_path: str):
    """将 PSD 对象写入目标路径（保持 open/write 异常直接传播）。"""
    with open(file_path, "wb") as stream:
        psd.write(stream)


def _preview_rgba_array(tensor):
    """展开为预览用 RGBA；返回 (数组, 是否独立新数组)。

    CPU 张量的 .cpu().numpy() 与输入共享内存：4 通道视图需要缩放 alpha 时由调用方
    复制到预览临时数组；3 通道拼接结果本身是新数组，可直接缩放。
    """
    np_data = tensor.cpu().numpy()
    if np_data.shape[2] == 3:
        return (
            np.concatenate(
                [np_data, np.ones((np_data.shape[0], np_data.shape[1], 1), dtype=np.float32)], axis=2
            ),
            True,
        )
    return np_data, False


def render_preview(layers, bg_config, bg_tensor, canvas_width: int, canvas_height: int, canvas_min_x: int, canvas_min_y: int):
    """画布预览合成（旧 2222-2316 规则，blend_numpy 路径）。返回 RGBA np.uint8 数组。"""

    canvas_np = np.zeros((canvas_height, canvas_width, 4), dtype=np.float32)

    if bg_config is not None and bg_tensor is not None:
        bg_np_preview, bg_np_owned = _preview_rgba_array(bg_tensor)
        opacity_factor = bg_config.get("opacity", 100) / 100.0
        # 非浮点 4 通道背景在基线中乘 float64 会按原 dtype 报转换错误，保留该失败路径。
        if opacity_factor != 1.0 or not np.issubdtype(bg_np_preview.dtype, np.inexact):
            if not bg_np_owned:
                bg_np_preview = bg_np_preview.copy()
            bg_np_preview[:, :, 3] *= opacity_factor

        adapt_bg_mode = resolve_adapt_mode(bg_config.get("adapt_mode", "背景适应图层(居中)"), bg_config)
        if bg_config.get("image") is not None and adapt_bg_mode == "无":
            bg_left = 0 - canvas_min_x
            bg_top = 0 - canvas_min_y
        else:
            bg_left = 0
            bg_top = 0

        h_bg, w_bg = bg_np_preview.shape[:2]
        y1, x1 = max(0, bg_top), max(0, bg_left)
        y2, x2 = min(canvas_height, bg_top + h_bg), min(canvas_width, bg_left + w_bg)
        if y2 > y1 and x2 > x1:
            src_y1 = y1 - bg_top
            src_x1 = x1 - bg_left
            canvas_np[y1:y2, x1:x2] = bg_np_preview[src_y1 : src_y1 + (y2 - y1), src_x1 : src_x1 + (x2 - x1)]

    for layer_data in reversed(layers):
        img_tensor = layer_data["image"]
        img_np, img_np_owned = _preview_rgba_array(img_tensor)
        if layer_data.get("mask") is not None:
            mask_np = layer_data["mask"].cpu().numpy()
            if mask_np.ndim == 2:
                mask_np = mask_np[:, :, np.newaxis]
            if not img_np_owned:
                img_np = img_np.copy()
            img_np[:, :, 3:] *= mask_np

        final_left = int(layer_data.get("x", 0)) - canvas_min_x
        final_top = int(layer_data.get("y", 0)) - canvas_min_y
        opacity = layer_data.get("opacity", 255) / 255.0
        blend_mode = layer_data.get("blend_mode", "normal")

        h, w = img_np.shape[:2]
        y1, x1 = max(0, final_top), max(0, final_left)
        y2, x2 = min(canvas_height, final_top + h), min(canvas_width, final_left + w)
        if y2 > y1 and x2 > x1:
            bg_slice = canvas_np[y1:y2, x1:x2]
            fg_slice = img_np[y1 - final_top : y2 - final_top, x1 - final_left : x2 - final_left]
            canvas_np[y1:y2, x1:x2] = blend_numpy(bg_slice, fg_slice, blend_mode, opacity)

    return (canvas_np * 255.0).clip(0, 255).astype(np.uint8)


def save_preview_png(preview_np, full_output_folder: str, preview_filename: str):
    from PIL import Image

    image = Image.fromarray(preview_np)
    image.save(os.path.join(full_output_folder, preview_filename))
