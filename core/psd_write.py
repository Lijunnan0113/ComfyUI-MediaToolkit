"""pytoshop PSD 写入：惰性导入、混合模式映射、背景适配与画布计算。

行为与旧 HAIGC_SavePSD（haigc_psd.py:1378-2330）冻结一致；print 改 logger，
pytoshop 改为执行时惰性导入（缺失时报中文错误，不影响节点注册）。
"""

import base64
import logging
import os
import struct

import numpy as np
import torch

from .psd_layers import hex_to_rgb

logger = logging.getLogger(__name__)

# 16 中英混合模式名 → pytoshop 枚举（旧 get_blend_mode 表原样，haigc_psd.py:26-69）。
_BLEND_MODE_NAMES_EN = (
    "normal",
    "multiply",
    "screen",
    "overlay",
    "darken",
    "lighten",
    "color_dodge",
    "color_burn",
    "hard_light",
    "soft_light",
    "difference",
    "exclusion",
    "hue",
    "saturation",
    "color",
    "luminosity",
)
_BLEND_MODE_NAMES_CN = (
    "正常",
    "正片叠底",
    "滤色",
    "叠加",
    "变暗",
    "变亮",
    "颜色减淡",
    "颜色加深",
    "强光",
    "柔光",
    "差值",
    "排除",
    "色相",
    "饱和度",
    "颜色",
    "明度",
)


def get_blend_mode(mode_name):
    """混合模式名 → pytoshop BlendMode；未知回退 normal（旧规则）。惰性导入 pytoshop。"""
    pytoshop_enums = import_pytoshop_enums()
    if not mode_name:
        return pytoshop_enums.BlendMode.normal
    name = str(mode_name).strip()
    mapping = dict(zip(_BLEND_MODE_NAMES_EN, pytoshop_enums.BlendMode.__members__.values()))
    cn_mapping = {
        "正常": pytoshop_enums.BlendMode.normal,
        "正片叠底": pytoshop_enums.BlendMode.multiply,
        "滤色": pytoshop_enums.BlendMode.screen,
        "叠加": pytoshop_enums.BlendMode.overlay,
        "变暗": pytoshop_enums.BlendMode.darken,
        "变亮": pytoshop_enums.BlendMode.lighten,
        "颜色减淡": pytoshop_enums.BlendMode.color_dodge,
        "颜色加深": pytoshop_enums.BlendMode.color_burn,
        "强光": pytoshop_enums.BlendMode.hard_light,
        "柔光": pytoshop_enums.BlendMode.soft_light,
        "差值": pytoshop_enums.BlendMode.difference,
        "排除": pytoshop_enums.BlendMode.exclusion,
        "色相": pytoshop_enums.BlendMode.hue,
        "饱和度": pytoshop_enums.BlendMode.saturation,
        "颜色": pytoshop_enums.BlendMode.color,
        "明度": pytoshop_enums.BlendMode.luminosity,
    }
    mapping.update(cn_mapping)
    return mapping.get(name, pytoshop_enums.BlendMode.normal)


def import_pytoshop_enums():
    try:
        from pytoshop import enums
    except ImportError as error:
        raise RuntimeError("缺少依赖：pytoshop。请安装节点包的可选依赖组 psd 后重启ComfyUI。") from error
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
        raise RuntimeError("缺少依赖：pytoshop。请安装节点包的可选依赖组 psd 后重启ComfyUI。") from error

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


def inject_raw_effects(psd, layer_rows):
    """按倒序将 raw_effects 注入 tagged blocks（旧 2166-2196；失败记日志不中止）。"""
    try:
        source_infos = list(layer_rows)
        source_infos.reverse()
        if hasattr(psd, "layer_and_mask_info") and psd.layer_and_mask_info:
            layer_records = psd.layer_and_mask_info.layer_info.layer_records
            for index, record in enumerate(layer_records):
                if index >= len(source_infos):
                    continue
                info = source_infos[index]
                if "raw_effects" not in info:
                    continue
                for effect in info["raw_effects"]:
                    try:
                        key = base64.b64decode(effect["key"])
                        data = base64.b64decode(effect["data"])
                        from pytoshop.tagged_block import GenericTaggedBlock

                        block = GenericTaggedBlock(code=key, data=data)
                        record.tagged_blocks[key] = block
                    except Exception as exc:
                        logger.warning("注入效果块失败：%s", exc)
    except Exception as exc:
        logger.warning("处理效果注入时出错：%s", exc)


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
