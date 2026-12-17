"""SavePSD 保存准备与写入编排。

图层来源合并、UID 去重、图像/掩码配对、层序与批次分组等纯数据整理可独立测试，
不访问文件系统或构造 PSD 编码器；保存服务负责目录、计数器、编码/预览调用与产物信息。
行为以 openspec/specs/node-package/spec.md（NB-04/NB-05）为准：保留多来源并按已确认
方案广播公共层，其余已登记冻结行为保持兼容。
"""

import os
import re
import time

import numpy as np
import torch

from .psd_layers import LAYER_BATCHES_KEY, LAYER_UID_KEY, is_layer_dict, new_layer_uid
from .psd_write import (
    build_background_layer,
    build_batch_group,
    build_nested_image,
    build_psd_object,
    compute_canvas_bounds,
    inject_raw_effects,
    lock_background_layer,
    render_preview,
    save_preview_png,
    write_psd_file,
)


def dedupe_layers(layer_rows):
    """按 uid 去重，无 uid 时按对象身份与属性组合去重（旧 1567-1603 规则）。"""
    result = []
    seen_uids = set()
    seen_fallback = set()
    for layer in layer_rows:
        if not is_layer_dict(layer) or not isinstance(layer.get("image"), torch.Tensor):
            continue
        uid = layer.get(LAYER_UID_KEY)
        if isinstance(uid, str) and uid:
            if uid in seen_uids:
                continue
            seen_uids.add(uid)
            result.append(layer.copy())
            continue
        img = layer.get("image")
        m = layer.get("mask")
        key = (
            id(img),
            id(m),
            layer.get("name"),
            layer.get("x"),
            layer.get("y"),
            layer.get("width"),
            layer.get("height"),
            layer.get("opacity"),
            layer.get("blend_mode"),
            layer.get("batch_index"),
            layer.get("layer_order"),
        )
        if key in seen_fallback:
            continue
        seen_fallback.add(key)
        result.append(layer.copy())
    return result


def _flat_source_layers(item):
    """返回扁平来源项的图层列表；不是扁平来源时返回 None。"""
    if is_layer_dict(item):
        return [item]
    if isinstance(item, list):
        return [layer for layer in item if is_layer_dict(layer)]
    return None


def _transform_flat_source_layers(item_idx, item_layers):
    """按既有规则平移扁平来源并偏移层序，返回独立图层字典副本。"""
    min_x = min_y = None
    for layer in item_layers:
        try:
            lx = int(layer.get("x", 0))
            ly = int(layer.get("y", 0))
        except Exception:
            continue
        if min_x is None or lx < min_x:
            min_x = lx
        if min_y is None or ly < min_y:
            min_y = ly
    shift_x = -min_x if min_x is not None else 0
    shift_y = -min_y if min_y is not None else 0

    has_item_batch = any(isinstance(layer.get("batch_index"), (int, np.integer)) for layer in item_layers)
    transformed = []
    for layer in item_layers:
        ld = layer.copy()
        ld["x"] = int(ld.get("x", 0)) + shift_x
        ld["y"] = int(ld.get("y", 0)) + shift_y
        existing_order = ld.get("layer_order")
        if isinstance(existing_order, int):
            ld["layer_order"] = int(item_idx) * 10000 + int(existing_order)
        elif has_item_batch:
            ld["layer_order"] = int(item_idx) * 10000
        transformed.append(ld)
    return transformed


def merge_layer_sources(layer_data_in):
    """合并 PSD_LAYERS 来源，扁平图层与批次哨兵混合时逐批广播公共层。

    标量/单来源宿主管包装沿用原有单层探测；混合来源中的扁平项按来源顺序与
    坐标/层序规则处理，并复制到每个输出批次。每批字典互相独立，后续去重只在
    单个文件内进行。
    """
    if isinstance(layer_data_in, list) and len(layer_data_in) == 1:
        first = layer_data_in[0]
        first_is_layer_dict = is_layer_dict(first)
        if not first_is_layer_dict:
            layer_data_in = first

    if not isinstance(layer_data_in, list) or len(layer_data_in) == 0:
        return layer_data_in

    if all(is_layer_dict(x) for x in layer_data_in):
        return layer_data_in

    parsed = []
    has_batches = False
    batch_count = 0
    for item_idx, item in enumerate(layer_data_in):
        if isinstance(item, dict) and LAYER_BATCHES_KEY in item:
            has_batches = True
            item_batches = item.get(LAYER_BATCHES_KEY) or []
            if not isinstance(item_batches, list):
                item_batches = []
            parsed.append((item_idx, "sentinel", item_batches))
            for batch_idx, batch_layers in enumerate(item_batches):
                if isinstance(batch_layers, list) and batch_idx + 1 > batch_count:
                    batch_count = batch_idx + 1
        else:
            item_layers = _flat_source_layers(item)
            if item_layers is None:
                parsed.append((item_idx, "ignored", None))
            else:
                parsed.append((item_idx, "flat", item_layers))

    if not has_batches:
        combined_layers = []
        for item_idx, kind, item_layers in parsed:
            if kind == "flat":
                combined_layers.extend(_transform_flat_source_layers(item_idx, item_layers))
        return combined_layers

    combined_batches = [[] for _ in range(batch_count)]
    for item_idx, kind, payload in parsed:
        if kind == "sentinel":
            for batch_idx, batch_layers in enumerate(payload):
                if not isinstance(batch_layers, list) or batch_idx >= batch_count:
                    continue
                for layer in batch_layers:
                    if not isinstance(layer, dict):
                        continue
                    ld = layer.copy()
                    existing_order = ld.get("layer_order")
                    if isinstance(existing_order, int):
                        ld["layer_order"] = int(item_idx) * 10000 + int(existing_order)
                    else:
                        ld["layer_order"] = int(item_idx) * 10000
                    combined_batches[batch_idx].append(ld)
        elif kind == "flat":
            transformed = _transform_flat_source_layers(item_idx, payload)
            for batch_idx in range(batch_count):
                combined_batches[batch_idx].extend(layer.copy() for layer in transformed)
    return {LAYER_BATCHES_KEY: combined_batches}


def _to_int(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        return None
    if isinstance(value, str):
        s = value.strip()
        if s and (s.isdigit() or (s.startswith("-") and s[1:].isdigit())):
            try:
                return int(s)
            except Exception:
                return None
    return None


def layer_sort_key(layer):
    value = _to_int(layer.get("layer_order"))
    if value is not None:
        return value
    name = layer.get("name")
    if isinstance(name, str):
        match = re.search(r"\d+", name)
        if match:
            try:
                return int(match.group(0))
            except Exception:
                return 0
    return 0


def _validate_image_tensor(tensor, *, count=None, index=None):
    if tensor.dim() in (3, 4):
        return
    if count is not None and index is not None:
        raise ValueError(
            f"图像端口：来源张量维度必须为 3 或 4（共 {count} 项，第 {index + 1} 项为 {tensor.dim()} 维）"
        )
    raise ValueError(f"图像端口：输入张量维度必须为 3 或 4（实际 {tensor.dim()} 维）")


def _validate_mask_tensor(tensor, *, count=None, index=None):
    if tensor.dim() in (2, 3):
        return
    if count is not None and index is not None:
        raise ValueError(
            f"遮罩端口：来源张量维度必须为 2 或 3（共 {count} 项，第 {index + 1} 项为 {tensor.dim()} 维）"
        )
    raise ValueError(f"遮罩端口：掩码张量维度必须为 2 或 3（实际 {tensor.dim()} 维）")


def _classify_image_source_list(items):
    count = len(items)
    if count == 0:
        return "none", None
    for index, item in enumerate(items):
        if not isinstance(item, torch.Tensor):
            raise ValueError(f"图像端口：多来源条目必须为张量（共 {count} 项）")
        _validate_image_tensor(item, count=count, index=index)
    return "sources", list(items)


def _classify_image_payload(image):
    if image is None:
        return "none", None
    if isinstance(image, list):
        if hasattr(image, "names"):
            for index, item in enumerate(image):
                if not isinstance(item, torch.Tensor):
                    raise ValueError(f"图像端口：多来源条目必须为张量（共 {len(image)} 项）")
                _validate_image_tensor(item, count=len(image), index=index)
            return "named", image
        if len(image) == 0:
            return "none", None
        if len(image) == 1:
            item = image[0]
            if item is None:
                return "none", None
            if isinstance(item, torch.Tensor):
                _validate_image_tensor(item)
                return "tensor", item
            if isinstance(item, list):
                if hasattr(item, "names"):
                    for index, seq_item in enumerate(item):
                        if not isinstance(seq_item, torch.Tensor):
                            raise ValueError(f"图像端口：多来源条目必须为张量（共 {len(item)} 项）")
                        _validate_image_tensor(seq_item, count=len(item), index=index)
                    return "named", item
                return _classify_image_source_list(item)
            raise ValueError("图像端口：无法识别的输入形态（共 1 项）")
        return _classify_image_source_list(image)
    if isinstance(image, torch.Tensor):
        _validate_image_tensor(image)
        return "tensor", image
    raise ValueError("图像端口：输入必须为张量或张量列表")


def _classify_mask_source_list(items):
    count = len(items)
    if count == 0:
        return "none", None
    for index, item in enumerate(items):
        if not isinstance(item, torch.Tensor):
            raise ValueError(f"遮罩端口：多来源条目必须为张量（共 {count} 项）")
        _validate_mask_tensor(item, count=count, index=index)
    return "sources", list(items)


def _classify_mask_payload(mask):
    if mask is None:
        return "none", None
    if isinstance(mask, torch.Tensor):
        _validate_mask_tensor(mask)
        return "tensor", mask
    if isinstance(mask, list):
        if len(mask) == 0:
            return "none", None
        if len(mask) == 1:
            item = mask[0]
            if item is None:
                return "none", None
            if isinstance(item, torch.Tensor):
                _validate_mask_tensor(item)
                return "tensor", item
            if isinstance(item, list):
                if len(item) == 1 and isinstance(item[0], torch.Tensor):
                    _validate_mask_tensor(item[0])
                    return "tensor", item[0]
                return _classify_mask_source_list(item)
            raise ValueError("遮罩端口：无法识别的输入形态（共 1 项）")
        return _classify_mask_source_list(mask)
    raise ValueError("遮罩端口：输入必须为张量或张量列表")


def _frames_for_list_item(tensor, base_name, *, count=None, index=None):
    if tensor.dim() == 4:
        batch_count = int(tensor.shape[0])
        frames = [tensor[batch] for batch in range(batch_count)]
        if base_name:
            names = [f"{base_name} {batch + 1}" if batch_count > 1 else base_name for batch in range(batch_count)]
        else:
            names = ["" for _ in range(batch_count)]
        return frames, names
    if tensor.dim() == 3:
        return [tensor], [base_name]
    _validate_image_tensor(tensor, count=count, index=index)
    raise AssertionError("unreachable")


def _image_groups_from_payload(kind, payload):
    if kind == "none":
        return []
    if kind == "tensor":
        if payload.dim() == 3:
            return [([payload], [""])]
        batch_count = int(payload.shape[0])
        frames = [payload[batch] for batch in range(batch_count)]
        names_attr = getattr(payload, "names", None)
        if names_attr is None:
            names_list = []
        else:
            try:
                names_list = list(names_attr)
            except TypeError:
                names_list = []
        names = [
            names_list[index] if index < len(names_list) and names_list[index] is not None else ""
            for index in range(batch_count)
        ]
        return [(frames, names)]
    if kind == "named":
        names_attr = getattr(payload, "names", None) or []
        groups = []
        for index, item in enumerate(payload):
            base_name = str(names_attr[index]) if index < len(names_attr) and names_attr[index] else ""
            groups.append(_frames_for_list_item(item, base_name, count=len(payload), index=index))
        return groups
    groups = []
    for index, item in enumerate(payload):
        groups.append(_frames_for_list_item(item, "", count=len(payload), index=index))
    return groups


def collect_image_frames(image):
    """展开 image 输入为 (final_images, final_names)，保留列表/张量与命名分支。"""
    kind, payload = _classify_image_payload(image)
    final_images = []
    final_names = []
    for frames, names in _image_groups_from_payload(kind, payload):
        final_images.extend(frames)
        final_names.extend(names)
    return final_images, final_names


def _masks_for_global_tensor(mask_tensor, frame_count):
    if mask_tensor.dim() == 2:
        mask_tensor = mask_tensor.unsqueeze(0)
    batch_count = int(mask_tensor.shape[0])
    if frame_count == 0:
        return []
    if batch_count <= 0:
        raise ValueError("遮罩端口：掩码批次为空，无法配对图像帧")
    flipped = torch.flip(mask_tensor, [0]) if batch_count > 1 else mask_tensor
    masks = []
    for frame_index in range(frame_count):
        if batch_count == 1:
            masks.append(flipped[0])
        elif frame_index < batch_count:
            masks.append(flipped[frame_index])
        else:
            masks.append(flipped[0])
    return masks


def _masks_for_single_source(mask_tensor, frame_count):
    if mask_tensor.dim() == 2:
        mask_tensor = mask_tensor.unsqueeze(0)
    batch_count = int(mask_tensor.shape[0])
    if frame_count == 0:
        return []
    if batch_count <= 0:
        raise ValueError("遮罩端口：掩码批次为空，无法配对图像帧")
    if batch_count == 1:
        return [mask_tensor[0]] * frame_count
    flipped = torch.flip(mask_tensor, [0])
    masks = []
    for frame_index in range(frame_count):
        reverse_index = frame_count - 1 - frame_index
        if reverse_index < batch_count:
            masks.append(flipped[reverse_index])
        else:
            masks.append(flipped[0])
    return masks


def _build_image_entries(image, mask):
    image_kind, image_payload = _classify_image_payload(image)
    mask_kind, mask_payload = _classify_mask_payload(mask)
    groups = _image_groups_from_payload(image_kind, image_payload)
    total_frames = sum(len(frames) for frames, _names in groups)
    if total_frames == 0:
        if mask_kind == "sources":
            raise ValueError(f"遮罩端口：多来源遮罩数量 {len(mask_payload)} 缺少可配对的图像来源")
        return []
    if mask_kind == "none":
        entries = []
        for frames, names in groups:
            for frame, name in zip(frames, names):
                entries.append((frame, None, name))
        entries.reverse()
        return entries
    if mask_kind == "tensor":
        layer_masks = _masks_for_global_tensor(mask_payload, total_frames)
        flat_frames = []
        flat_names = []
        for frames, names in groups:
            flat_frames.extend(frames)
            flat_names.extend(names)
        flat_frames.reverse()
        flat_names.reverse()
        return list(zip(flat_frames, layer_masks, flat_names))
    if len(mask_payload) != len(groups):
        raise ValueError(f"遮罩端口：多来源遮罩数量 {len(mask_payload)} 与图像来源数量 {len(groups)} 无法配对")
    entries = []
    for (frames, names), mask_tensor in zip(groups, mask_payload):
        masks = _masks_for_single_source(mask_tensor, len(frames))
        for frame, mask_frame, name in zip(frames, masks, names):
            entries.append((frame, mask_frame, name))
    entries.reverse()
    return entries


def append_image_layers(layers_to_process, image, mask):
    """按现有逆序/掩码翻转规则追加图像派生图层，保留原张量引用。"""
    entries = _build_image_entries(image, mask)
    layers = list(layers_to_process)
    for img_tensor, mask_tensor, layer_name in entries:
        h, w, _c = img_tensor.shape
        if not layer_name:
            layer_name = f"图层{len(layers) + 1}"
        layers.append(
            {
                LAYER_UID_KEY: new_layer_uid(),
                "image": img_tensor,
                "mask": mask_tensor,
                "name": layer_name,
                "opacity": 255,
                "blend_mode": "normal",
                "x": 0,
                "y": 0,
                "width": int(w),
                "height": int(h),
            }
        )
    return layers


def prepare_layers(layer_data, image, mask):
    """保存准备：UID 去重并追加图像派生图层（不访问文件系统与编码器）。"""
    layers_to_process = dedupe_layers(layer_data) if layer_data is not None else []
    return append_image_layers(layers_to_process, image, mask)


def prepare_save_canvas(layers_to_process, bg_config):
    """规范化背景配置并计算画布；保留背景适配的两次 compute_canvas_bounds 顺序。"""
    bg_config = bg_config if isinstance(bg_config, dict) else None
    if bg_config and bg_config.get("image") is not None and bg_config.get("adapt_mode") == "图层适应背景(居中)":
        compute_canvas_bounds(layers_to_process, bg_config)
    min_x, min_y, max_x, max_y = compute_canvas_bounds(layers_to_process, bg_config)
    return bg_config, min_x, min_y, max_x - min_x, max_y - min_y


def group_layers_by_batch(layers):
    """按 batch_index（int/np.integer）分出批次层与无批次层，保持各自输入顺序。"""
    batch_to_layers = {}
    layers_without_batch = []
    for layer in layers:
        if isinstance(layer, dict) and isinstance(layer.get("batch_index"), (int, np.integer)):
            batch_to_layers.setdefault(int(layer.get("batch_index")), []).append(layer)
        else:
            layers_without_batch.append(layer)
    return batch_to_layers, layers_without_batch


def order_batch_layers(layers):
    """批次层按 layer_sort_key 升序排列，保留随后编码的调用顺序。"""
    return sorted(layers, key=layer_sort_key)


def encode_batch_layers(layers, min_x, min_y):
    """按升序调用编码器，再反转已编码子层（单批次/多批次共用）。"""
    ordered = order_batch_layers(layers)
    child_layers = [build_nested_image(layer, min_x, min_y) for layer in ordered]
    child_layers.reverse()
    return child_layers


def build_encoded_layers(layers_to_process, bg_layer, min_x, min_y):
    """按背景、批次分组/无批次层顺序构造 nested_layers 列表并整体反转。"""
    output_layers = []
    if bg_layer is not None:
        output_layers.append(bg_layer)
    did_group_batches = False
    batch_to_layers, layers_without_batch = group_layers_by_batch(layers_to_process)
    if batch_to_layers:
        batch_keys = sorted(batch_to_layers.keys())
        if len(batch_keys) > 1:
            did_group_batches = True
            for batch_idx in batch_keys:
                child_layers = encode_batch_layers(batch_to_layers[batch_idx], min_x, min_y)
                output_layers.append(build_batch_group(f"批次 {batch_idx + 1}", child_layers))
        else:
            only_batch_idx = batch_keys[0]
            output_layers.extend(encode_batch_layers(batch_to_layers[only_batch_idx], min_x, min_y))
        for layer in layers_without_batch:
            output_layers.append(build_nested_image(layer, min_x, min_y))
    else:
        for layer in layers_to_process:
            output_layers.append(build_nested_image(layer, min_x, min_y))
    output_layers.reverse()
    return output_layers, did_group_batches


def select_batch_inputs(image, mask, batch_index):
    """为哨兵字典的第 batch_index 批选择图像/掩码切片（含首项回退规则）。"""
    batch_image = None
    if image is not None:
        if hasattr(image, "shape") and len(image.shape) == 4:
            if image.shape[0] == 1:
                batch_image = image
            elif batch_index < image.shape[0]:
                batch_image = image[batch_index].unsqueeze(0)
            else:
                batch_image = image[0].unsqueeze(0)
        elif isinstance(image, list):
            if len(image) == 1:
                batch_image = image
            elif batch_index < len(image):
                batch_image = [image[batch_index]]
            else:
                batch_image = [image[0]]

    batch_mask = None
    if mask is not None:
        if hasattr(mask, "shape") and len(mask.shape) == 3:
            if mask.shape[0] == 1:
                batch_mask = mask
            elif batch_index < mask.shape[0]:
                batch_mask = mask[batch_index].unsqueeze(0)
            else:
                batch_mask = mask[0].unsqueeze(0)
    return batch_image, batch_mask


def _normalize_batch_mask(mask_tensor):
    if mask_tensor.dim() == 2:
        return mask_tensor.unsqueeze(0)
    return mask_tensor


def _select_legacy_batch_image(image, batch_index):
    if hasattr(image, "shape") and len(image.shape) == 4:
        if image.shape[0] == 1:
            return image
        if batch_index < image.shape[0]:
            return image[batch_index].unsqueeze(0)
        return image[0].unsqueeze(0)
    if hasattr(image, "shape") and len(image.shape) == 3:
        return image
    return None


def _select_legacy_batch_mask(mask, batch_index):
    if hasattr(mask, "shape") and len(mask.shape) == 3:
        if mask.shape[0] == 1:
            return mask
        if batch_index < mask.shape[0]:
            return mask[batch_index].unsqueeze(0)
        return mask[0].unsqueeze(0)
    if hasattr(mask, "shape") and len(mask.shape) == 2:
        return mask.unsqueeze(0)
    return None


def _select_named_batch_image(sequence, batch_index):
    if len(sequence) == 1:
        return sequence[0]
    if batch_index < len(sequence):
        return [sequence[batch_index]]
    return [sequence[0]]


def plan_batch_media(image, mask, batch_count):
    """为哨兵批次分配媒体：保留旧切片/回退，并按规则分配新增多来源。"""
    image_kind, image_payload = _classify_image_payload(image)
    mask_kind, mask_payload = _classify_mask_payload(mask)
    if image_kind == "none" and mask_kind == "sources":
        raise ValueError(f"遮罩端口：多来源遮罩数量 {len(mask_payload)} 缺少可配对的图像来源")

    if image_kind == "none":
        batch_images = [None for _ in range(batch_count)]
    elif image_kind == "tensor":
        batch_images = [_select_legacy_batch_image(image_payload, index) for index in range(batch_count)]
    elif image_kind == "named":
        batch_images = [_select_named_batch_image(image_payload, index) for index in range(batch_count)]
    else:
        source_count = len(image_payload)
        if batch_count <= 0 or (source_count != 1 and source_count != batch_count):
            raise ValueError(f"图像端口：多来源数量 {source_count} 与输出批次数 {batch_count} 无法配对")
        if source_count == 1:
            batch_images = [image_payload[0] for _ in range(batch_count)]
        else:
            batch_images = list(image_payload)

    if mask_kind == "none":
        batch_masks = [None for _ in range(batch_count)]
    elif mask_kind == "tensor":
        batch_masks = []
        for index in range(batch_count):
            selected = _select_legacy_batch_mask(mask_payload, index)
            batch_masks.append(None if selected is None else _normalize_batch_mask(selected))
    else:
        source_count = len(mask_payload)
        if batch_count <= 0 or (source_count != 1 and source_count != batch_count):
            raise ValueError(f"遮罩端口：多来源数量 {source_count} 与输出批次数 {batch_count} 无法配对")
        if source_count == 1:
            batch_masks = [_normalize_batch_mask(mask_payload[0]) for _ in range(batch_count)]
        else:
            batch_masks = [_normalize_batch_mask(item) for item in mask_payload]

    return list(zip(batch_images, batch_masks))


def _resolve_output_directory(output_path):
    if output_path:
        output_path_val = output_path.replace("%date", time.strftime("%Y-%m-%d")).replace(
            "%time", time.strftime("%H-%M-%S")
        )
        output_path_val = os.path.normpath(output_path_val)
        try:
            os.makedirs(output_path_val, exist_ok=True)
        except OSError as error:
            raise ValueError(f"输出路径无法创建: {output_path_val}（{error.strerror or error}）") from error
        return output_path_val
    import folder_paths

    return folder_paths.get_output_directory()


def _save_prepared_single(prefix, layers_to_process, bg_config, output_dir, save_preview):
    """已准备图层的单批次保存：画布、编码、写盘与预览编排。"""
    bg_config, min_x, min_y, canvas_width, canvas_height = prepare_save_canvas(layers_to_process, bg_config)

    import folder_paths

    full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
        prefix, output_dir, canvas_width, canvas_height
    )
    file_name = f"{filename}_{counter:05}_.psd"

    if bg_config is not None:
        bg_layer, bg_tensor = build_background_layer(bg_config, canvas_width, canvas_height, min_x, min_y)
    else:
        bg_layer, bg_tensor = None, None

    output_layers, did_group_batches = build_encoded_layers(layers_to_process, bg_layer, min_x, min_y)
    psd = build_psd_object(output_layers, canvas_width, canvas_height)
    if not did_group_batches:
        inject_raw_effects(psd, layers_to_process)
    lock_background_layer(psd, bg_config)

    file_path = os.path.join(full_output_folder, file_name)
    write_psd_file(psd, file_path)

    images = []
    if save_preview:
        preview_np = render_preview(layers_to_process, bg_config, bg_tensor, canvas_width, canvas_height, min_x, min_y)
        preview_filename = f"{filename}_{counter:05}_.png"
        save_preview_png(preview_np, full_output_folder, preview_filename)
        images.append({"filename": preview_filename, "subfolder": subfolder, "type": "output"})
    images.append({"filename": file_name, "subfolder": subfolder, "type": "output"})

    return {
        "images": images,
        "psd_filename": [file_name],
        "subfolder": [subfolder],
    }


def save_single(prefix, image, mask, layer_data, bg_config, output_dir, save_preview):
    """单批次保存：准备图层/画布，编码并写 PSD，按需生成预览并返回 UI dict。"""
    layers_to_process = prepare_layers(layer_data, image, mask)
    return _save_prepared_single(prefix, layers_to_process, bg_config, output_dir, save_preview)


def save_batched(prefix, image, mask, layer_data, bg_config, output_dir, save_preview, batch_media=None):
    """批次哨兵：逐批选择媒体输入并保存，按原顺序合并产物信息。"""
    batches = layer_data.get(LAYER_BATCHES_KEY) or []
    batch_count = len(batches) if isinstance(batches, list) else 0
    if batch_media is None:
        batch_media = plan_batch_media(image, mask, batch_count)
    merged_ui = {"images": [], "psd_filename": [], "subfolder": []}
    for i, batch_layers in enumerate(batches):
        if not isinstance(batch_layers, list):
            continue
        batch_image, batch_mask = batch_media[i] if i < len(batch_media) else (None, None)
        ui = save_single(f"{prefix}_{i + 1}", batch_image, batch_mask, batch_layers, bg_config, output_dir, save_preview)
        merged_ui["images"].extend(ui.get("images", []) or [])
        merged_ui["psd_filename"].extend(ui.get("psd_filename", []) or [])
        merged_ui["subfolder"].extend(ui.get("subfolder", []) or [])
    return merged_ui


def save_psd(prefix, image, mask, layers, bg_config, output_path):
    """保存服务入口：合并来源、准备并校验媒体，再解析目录写入。"""
    layers_val = merge_layer_sources(layers)
    if isinstance(layers_val, dict) and LAYER_BATCHES_KEY in layers_val:
        batches = layers_val.get(LAYER_BATCHES_KEY) or []
        batch_count = len(batches) if isinstance(batches, list) else 0
        batch_media = plan_batch_media(image, mask, batch_count)
        target_dir = _resolve_output_directory(output_path)
        save_preview = not output_path
        return save_batched(
            prefix,
            image,
            mask,
            layers_val,
            bg_config,
            target_dir,
            save_preview,
            batch_media=batch_media,
        )
    prepared_layers = prepare_layers(layers_val, image, mask)
    target_dir = _resolve_output_directory(output_path)
    save_preview = not output_path
    return _save_prepared_single(prefix, prepared_layers, bg_config, target_dir, save_preview)
