"""psd-tools PSD 读取：叶层收集、效果序列化与图层信息 JSON（旧 LoadPSD 侧 helpers）。

行为与旧 haigc_psd.py（82-100, 130-365）冻结一致；psd-tools 惰性导入；
print 改 logger。
"""

import base64
import logging
import math
import os
import struct

import numpy as np
import torch

logger = logging.getLogger(__name__)


def import_psd_image():
    """惰性导入 psd_tools.PSDImage；缺失时抛中文 RuntimeError（旧 2469-2470 语义）。"""
    try:
        from psd_tools import PSDImage
    except ImportError as error:
        raise RuntimeError("缺少依赖：psd-tools。请用运行 ComfyUI 的 Python 安装节点包的 requirements.txt，然后重启 ComfyUI。") from error
    return PSDImage


def pil_to_image_tensor(pil_img):
    """PIL → [1,H,W,3] float32（旧 82-85：convert("RGB")，丢弃 alpha）。"""
    img = pil_img.convert("RGB")
    np_img = np.array(img).astype(np.float32) / 255.0
    return torch.from_numpy(np_img).unsqueeze(0)


def image_list_to_batch(images):
    """零填充拼 batch（旧 102-128 逐行一致；空 → (1,1,1,3) 零张量）。"""
    if not images:
        return torch.zeros((1, 1, 1, 3), dtype=torch.float32)
    normalized = []
    for img in images:
        if not isinstance(img, torch.Tensor):
            continue
        if img.dim() == 3:
            img = img.unsqueeze(0)
        if img.dim() != 4:
            continue
        normalized.append(img)
    if not normalized:
        return torch.zeros((1, 1, 1, 3), dtype=torch.float32)
    max_h = max(int(t.shape[1]) for t in normalized)
    max_w = max(int(t.shape[2]) for t in normalized)
    max_c = max(int(t.shape[3]) for t in normalized)
    dtype = normalized[0].dtype
    device = normalized[0].device
    total_b = sum(int(t.shape[0]) for t in normalized)
    out = torch.zeros((total_b, max_h, max_w, max_c), dtype=dtype, device=device)
    cursor = 0
    for t in normalized:
        b, h, w, c = (int(t.shape[0]), int(t.shape[1]), int(t.shape[2]), int(t.shape[3]))
        out[cursor : cursor + b, 0:h, 0:w, 0:c] = t
        cursor += b
    return out


def is_group_like(node):
    """组图层鸭子类型判定（旧 130-136 一致）。"""
    attr = getattr(node, "is_group", None)
    if attr is not None:
        return attr() if callable(attr) else bool(attr)
    if hasattr(node, "__iter__") and not hasattr(node, "bbox"):
        return True
    return False


def serialize_object(obj):
    """psd-tools 描述符 → JSON 安全结构（旧 138-153 一致）。"""
    if isinstance(obj, (int, float, str, bool, type(None))):
        return obj
    if isinstance(obj, (list, tuple)):
        return [serialize_object(x) for x in obj]
    if hasattr(obj, "items"):
        try:
            return {str(k): serialize_object(v) for k, v in obj.items()}
        except Exception:
            return str(obj)
    if hasattr(obj, "name"):
        return str(obj.name)
    if hasattr(obj, "value"):
        return serialize_object(obj.value)
    return str(obj)


def get_layer_effects(layer):
    """收集图层效果序列化 dict（旧 155-180 一致）。"""
    if not hasattr(layer, "effects"):
        return None
    try:
        eff = layer.effects
        if not eff:
            return None
        res = {}
        effect_types = [
            "drop_shadow",
            "inner_shadow",
            "outer_glow",
            "inner_glow",
            "bevel_emboss",
            "satin",
            "color_overlay",
            "gradient_overlay",
            "pattern_overlay",
            "stroke",
        ]
        enabled_any = False
        for et in effect_types:
            val = getattr(eff, et, None)
            if val:
                res[et] = serialize_object(val)
                enabled_any = True
        if not enabled_any:
            return None
        return res
    except Exception:
        return None


def apply_layer_styles(image, effects):
    """栅格化投影/外发光到图层后面（旧 182-314 逐行一致）。返回 (pil, off_x, off_y)。"""
    from PIL import Image, ImageFilter

    if not image or not effects:
        return image, 0, 0

    render_list = []
    shadows = effects.get("drop_shadow")
    if shadows:
        if not isinstance(shadows, list):
            shadows = [shadows]
        for s in shadows:
            if s.get("enabled", True):
                s["_type"] = "shadow"
                render_list.append(s)
    glows = effects.get("outer_glow")
    if glows:
        if not isinstance(glows, list):
            glows = [glows]
        for g in glows:
            if g.get("enabled", True):
                g["_type"] = "glow"
                render_list.append(g)

    if not render_list:
        return image, 0, 0

    original_w, original_h = image.size
    min_x, min_y = 0, 0
    max_x, max_y = original_w, original_h
    processed_effects = []

    for eff in render_list:
        eff_type = eff.get("_type", "shadow")
        opacity = eff.get("opacity", 75.0)
        color_data = eff.get("color", {})
        blur = eff.get("blur", 5.0)
        dx, dy = 0, 0
        if eff_type == "shadow":
            distance = eff.get("distance", 5.0)
            angle = eff.get("angle", 120.0)
            rad = math.radians(angle)
            dx = -distance * math.cos(rad)
            dy = distance * math.sin(rad)
        pad = int(blur * 3) + 5
        sx, sy = int(dx), int(dy)
        processed_effects.append({"type": eff_type, "dx": sx, "dy": sy, "blur": blur, "color": color_data, "opacity": opacity})
        min_x = min(min_x, sx - pad)
        min_y = min(min_y, sy - pad)
        max_x = max(max_x, original_w + sx + pad)
        max_y = max(max_y, original_h + sy + pad)

    new_w = max_x - min_x
    new_h = max_y - min_y
    off_x = -min_x
    off_y = -min_y
    if new_w > 10000 or new_h > 10000:
        return image, 0, 0

    final_img = Image.new("RGBA", (new_w, new_h), (0, 0, 0, 0))
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    src_alpha = image.split()[3]

    processed_effects.sort(key=lambda x: 0 if x["type"] == "shadow" else 1)

    for s in processed_effects:
        shad_canvas = Image.new("L", (new_w, new_h), 0)
        paste_x = int(off_x + s["dx"])
        paste_y = int(off_y + s["dy"])
        try:
            shad_canvas.paste(src_alpha, (paste_x, paste_y))
        except Exception:
            continue
        blur_radius = s["blur"]
        if blur_radius > 0:
            shad_canvas = shad_canvas.filter(ImageFilter.GaussianBlur(blur_radius))
        c_data = s["color"]
        r, g, b = 0, 0, 0
        if isinstance(c_data, dict):
            r = int(c_data.get("Rd  ", c_data.get("Red", 0)))
            g = int(c_data.get("Grn ", c_data.get("Green", 0)))
            b = int(c_data.get("Bl  ", c_data.get("Blue", 0)))
        alpha_scale = s["opacity"] / 100.0
        shad_canvas = shad_canvas.point(lambda i: int(i * alpha_scale))
        effect_rgba = Image.new("RGBA", (new_w, new_h), (r, g, b, 0))
        effect_rgba.putalpha(shad_canvas)
        final_img = Image.alpha_composite(final_img, effect_rgba)

    final_img.paste(image, (int(off_x), int(off_y)), image)
    return final_img, int(off_x), int(off_y)


def get_layer_bbox(layer):
    """图层 bbox 归一化 (left,top,right,bottom)（旧 316-347 一致）。"""
    bbox = getattr(layer, "bbox", None)
    if bbox is not None:
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            left, top, right, bottom = bbox
            return int(left), int(top), int(right), int(bottom)
        for keys in (("x1", "y1", "x2", "y2"), ("left", "top", "right", "bottom")):
            if all(hasattr(bbox, k) for k in keys):
                return (
                    int(getattr(bbox, keys[0])),
                    int(getattr(bbox, keys[1])),
                    int(getattr(bbox, keys[2])),
                    int(getattr(bbox, keys[3])),
                )
        try:
            left, top, right, bottom = bbox
            return int(left), int(top), int(right), int(bottom)
        except Exception:
            pass
    offset = getattr(layer, "offset", None)
    size = getattr(layer, "size", None)
    try:
        if offset is not None and size is not None:
            left, top = offset
            w, h = size
            left, top = int(left), int(top)
            return left, top, left + int(w), top + int(h)
    except Exception:
        pass
    return None


def collect_leaf_layers(root_layer, include_hidden=False):
    """DFS 收集可见叶层（旧 349-365 一致）。"""
    collected = []

    def walk(node):
        if is_group_like(node):
            for child in list(node):
                walk(child)
            return
        if (not include_hidden) and (not getattr(node, "visible", True)):
            return
        collected.append(node)

    if is_group_like(root_layer):
        for child in list(root_layer):
            walk(child)
    else:
        walk(root_layer)
    return collected


_RAW_EFFECT_KEYS = (b"lfx2", b"lrFX", b"dsdw", b"isdw", b"oglw", b"iglw", b"bevl", b"sofi", b"iOpa", b"frFX")


def extract_raw_effects(layer):
    """提取原始 tagged blocks（旧 2746-2782；失败记日志返回空）。"""
    raw_effects = []
    try:
        if hasattr(layer, "_record") and hasattr(layer._record, "tagged_blocks"):
            blocks = layer._record.tagged_blocks
            for key in _RAW_EFFECT_KEYS:
                if key not in blocks:
                    continue
                block = blocks[key]
                import io as _io

                with _io.BytesIO() as f:
                    block.write(f)
                    data = f.getvalue()
                if len(data) > 12 and data[:4] == b"8BIM" and data[4:8] == key:
                    length = struct.unpack(">I", data[8:12])[0]
                    payload = data[12 : 12 + length]
                    raw_effects.append(
                        {
                            "key": base64.b64encode(key).decode("utf-8"),
                            "data": base64.b64encode(payload).decode("utf-8"),
                        }
                    )
    except Exception as exc:
        logger.warning("提取原始效果块失败：%s", exc)
    return raw_effects


def build_layer_info(layer, psd_path: str, final_x: int, final_y: int, layer_img_tensor, effects_data):
    """构造图层信息 dict（旧 2720-2784 键集冻结一致）。"""
    name = getattr(layer, "name", "") or "Layer"
    opacity = int(getattr(layer, "opacity", 255))
    blend_mode = psd_blend_mode_to_name(getattr(layer, "blend_mode", None))
    info = {
        "filename": os.path.basename(psd_path),
        "name": name,
        "opacity": opacity,
        "blend_mode": blend_mode,
        "x": final_x,
        "y": final_y,
        "width": int(layer_img_tensor.shape[2]),
        "height": int(layer_img_tensor.shape[1]),
        "type": "text" if getattr(layer, "kind", "") == "type" else "pixel",
    }
    if info["type"] == "text" and hasattr(layer, "text"):
        info["text_content"] = str(layer.text)
    if effects_data:
        info["effects"] = effects_data
    raw_effects = extract_raw_effects(layer)
    if raw_effects:
        info["raw_effects"] = raw_effects
    return info


def psd_blend_mode_to_name(blend_mode) -> str:
    """与 core.psd_write 同规则；经该模块转发共用同一映射表（读取侧不另维护第二份）。"""
    from .psd_write import psd_blend_mode_to_name as _to_name

    return _to_name(blend_mode)


def extract_layer_payload(layer, layer_output_mode: str, canvas_width: int, canvas_height: int, offset_x: int, offset_y: int, rasterize_styles: bool, bbox):
    """单图层 → (pil, final_x, final_y)（旧 2580-2713 输出模式与栅格化规则冻结一致）。"""
    from PIL import Image

    left, top, right, bottom = bbox
    layer_pil = None
    try:
        if layer_output_mode == "按PSD原位置" and not rasterize_styles:
            viewport = (int(offset_x), int(offset_y), int(offset_x + canvas_width), int(offset_y + canvas_height))
            try:
                layer_pil = layer.composite(viewport=viewport)
            except Exception:
                layer_pil = None
            if layer_pil is None:
                layer_pil = layer.composite()
        else:
            layer_pil = layer.composite()
    except Exception:
        try:
            layer_pil = layer.composite()
        except Exception:
            pass

    if layer_pil is None:
        if hasattr(layer, "topil"):
            try:
                layer_pil = layer.topil()
            except Exception:
                pass
        if layer_pil is None and hasattr(layer, "numpy"):
            try:
                arr = layer.numpy()
                if arr is not None:
                    layer_pil = Image.fromarray(arr)
            except Exception:
                pass
    if layer_pil is None:
        return None, left, top

    effects_data = get_layer_effects(layer)
    if rasterize_styles and effects_data:
        new_pil, off_x, off_y = apply_layer_styles(layer_pil, effects_data)
        if new_pil is not layer_pil:
            layer_pil = new_pil
            left -= off_x
            top -= off_y
            right = left + layer_pil.width
            bottom = top + layer_pil.height

    final_layer_pil = None
    final_x = left
    final_y = top

    if layer_output_mode == "按PSD原位置":
        is_full_canvas = layer_pil.size == (canvas_width, canvas_height)
        if is_full_canvas:
            final_layer_pil = layer_pil
            final_x = 0
            final_y = 0
        else:
            full_img = Image.new("RGBA", (canvas_width, canvas_height), (0, 0, 0, 0))
            paste_x = left - offset_x
            paste_y = top - offset_y
            full_img.paste(layer_pil, (paste_x, paste_y))
            final_layer_pil = full_img
            final_x = 0
            final_y = 0
    else:
        final_layer_pil = layer_pil
        bbox_w = max(0, right - left)
        bbox_h = max(0, bottom - top)
        curr_w, curr_h = final_layer_pil.size
        need_crop = False
        if (curr_w != bbox_w or curr_h != bbox_h):
            if canvas_width > 0 and canvas_height > 0:
                need_crop = True
            elif curr_w > bbox_w and curr_h > bbox_h:
                need_crop = True
        if need_crop:
            c_left = max(0, int(left - offset_x))
            c_top = max(0, int(top - offset_y))
            c_right = min(curr_w, int(c_left + bbox_w))
            c_bottom = min(curr_h, int(c_top + bbox_h))
            if c_right > c_left and c_bottom > c_top:
                final_layer_pil = final_layer_pil.crop((c_left, c_top, c_right, c_bottom))
        final_x = left
        final_y = top

    return final_layer_pil, final_x, final_y
