"""PSD 图层数据协议：常量、V3 自定义类型与共享解包 helper。

协议与旧 HAIGC-PSD 实现逐键一致（2026-12-13 结构迁移冻结，见 docs/重构方案.md §5 缺陷登记）：
- 图层 dict 固定键：__haigc_layer_uid / image / mask / name / opacity(0-255) /
  blend_mode(原样字符串) / x / y / width / height；分支性可选键 batch_index / layer_order。
- PSD_LAYERS 值为「扁平列表 | 批次哨兵 dict」二形联合，哨兵键 LAYER_BATCHES_KEY。
"""

import uuid

import torch
from comfy_api.latest import io

# 旧包常量原样保留（haigc_psd.py:23-24）：协议键跨节点共享，不随迁移改名。
BG_CONFIG_TYPE = "HAIGC_BG_CONFIG"
LAYER_BATCHES_KEY = "__haigc_psd_layer_batches__"
LAYER_UID_KEY = "__haigc_layer_uid"

# 三个自定义类型的单点定义（V3 io.Custom 按字符串 io_type 匹配，生产/消费共用同一对象）。
PSD_LAYERS = io.Custom("PSD_LAYERS")
PSD_BG_CONFIG = io.Custom("HAIGC_BG_CONFIG")
PSD_IMAGE_STACK = io.Custom("HAIGC_IMAGE_STACK")


def new_layer_uid() -> str:
    return uuid.uuid4().hex


def is_layer_dict(value) -> bool:
    """与旧 CombineUnits.is_layer_dict 一致：dict 且含 image 键。"""
    return isinstance(value, dict) and "image" in value


def extract_units(data, allow_split_by_batch_index=True):
    """从 PSD_LAYERS 值提取「单元」列表（每个单元 = 一个输出 PSD 批次的图层列表）。

    与旧 HAIGC_CombineUnits.extract_units（haigc_psd.py:3214-3241）逐分支一致：
    哨兵 dict 直接给批次；扁平列表按 batch_index 分组或整体一个单元；
    嵌套列表递归（不按 batch_index 再分组）。
    """
    if data is None:
        return []
    if isinstance(data, dict) and LAYER_BATCHES_KEY in data:
        batches = data.get(LAYER_BATCHES_KEY) or []
        return [b for b in batches if isinstance(b, list)]
    if isinstance(data, list):
        if data and all(is_layer_dict(x) for x in data):
            has_batch = False
            for layer in data:
                value = layer.get("batch_index")
                if isinstance(value, int) and not isinstance(value, bool):
                    has_batch = True
                    break
            if allow_split_by_batch_index and has_batch:
                grouped = {}
                for layer in data:
                    value = layer.get("batch_index")
                    key = int(value) if isinstance(value, int) and not isinstance(value, bool) else 0
                    grouped.setdefault(key, []).append(layer)
                return [grouped[k] for k in sorted(grouped.keys())]
            return [data]
        units = []
        for item in data:
            units.extend(extract_units(item, allow_split_by_batch_index=False))
        return units
    return []


def unwrap_link_input(value):
    """解掉 is_input_list 节点收到的 list 包装（取首项），空列表回退默认值。

    与旧 get_val（haigc_psd.py:1406-1411 等）语义一致——包括其「多来源静默取首项」
    的已登记缺陷（docs/重构方案.md §5 SavePSD 行），本轮冻结不改。
    """
    if isinstance(value, list):
        if len(value) > 0:
            return value[0]
        return None
    return value


def unwrap_image_dual_mode(images_in):
    """双模输入解包（旧 LayerFilter/LayerIterator 的启发式，逐行一致）。

    返回 (images, batch_size, is_list)：单元素 4D 多批次张量按张量模式，
    否则按 list 模式。已登记缺陷（单元素列表包多批次张量被误判为张量模式）冻结保留。
    """
    if (
        len(images_in) == 1
        and isinstance(images_in[0], torch.Tensor)
        and images_in[0].dim() == 4
        and images_in[0].shape[0] > 1
    ):
        images = images_in[0]
        return images, int(images.shape[0]), False
    return images_in, len(images_in), True


def slice_mask_for_index(mask, index: int):
    """按图层索引取遮罩 [H,W] 张量或 None（旧逐分支切片规则：haigc_psd.py:688-703 等）。

    批次不足时回退第 0 项（已登记缺陷：静默复用）。
    """
    if mask is None:
        return None
    if isinstance(mask, list):
        if index < len(mask) and isinstance(mask[index], torch.Tensor):
            value = mask[index]
            return value[0] if value.dim() == 3 else value
        return None
    if mask.shape[0] == 1:
        return mask[0]
    if index < mask.shape[0]:
        return mask[index]
    return mask[0]


def normalize_layer_copy(layer: dict) -> dict:
    """浅拷贝图层 dict 并归一化尺寸/坐标（旧 CombineUnits 3263-3288 规则）。"""
    result = dict(layer)
    image = result.get("image")
    if not isinstance(image, torch.Tensor) or image.dim() != 3:
        return result
    try:
        width = int(result.get("width", 0))
        height = int(result.get("height", 0))
    except (TypeError, ValueError):
        width = 0
        height = 0
    if width <= 0 or height <= 0:
        image_height, image_width = int(image.shape[0]), int(image.shape[1])
        if width <= 0:
            width = image_width
        if height <= 0:
            height = image_height
        result["width"] = width
        result["height"] = height
    try:
        result["x"] = int(result.get("x", 0))
        result["y"] = int(result.get("y", 0))
    except (TypeError, ValueError):
        result["x"] = 0
        result["y"] = 0
    return result


def make_spacer_layer(name: str, spacer_x: int, spacer_y: int, spacer_w: int, spacer_h: int, rgb, device=None):
    """构造间隔层 dict（旧 spacer 构造规则：纯色 [H,W,3]、opacity 255、normal、无 batch_index）。"""
    r, g, b = [c / 255.0 for c in rgb]
    tensor = torch.tensor([[[r, g, b]]], dtype=torch.float32, device=device).repeat(spacer_h, spacer_w, 1)
    return {
        LAYER_UID_KEY: new_layer_uid(),
        "image": tensor,
        "mask": None,
        "name": name,
        "opacity": 255,
        "blend_mode": "normal",
        "x": int(spacer_x),
        "y": int(spacer_y),
        "width": int(spacer_w),
        "height": int(spacer_h),
    }


def hex_to_rgb(hex_color):
    """#RRGGBB → (r,g,b) 0-255；解析失败返回 None（旧 hex_to_rgb 逐行一致）。"""
    if not hex_color:
        return None
    text = str(hex_color).lstrip("#")
    if len(text) == 6:
        try:
            return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            return None
    return None
