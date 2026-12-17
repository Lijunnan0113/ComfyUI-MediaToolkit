"""SavePSD 保存准备与写入编排。

图层来源合并、UID 去重、图像/掩码配对、层序与批次分组等纯数据整理可独立测试，
不访问文件系统或构造 PSD 编码器；保存服务负责目录、计数器、编码/预览调用与产物信息。
可观察行为与旧 nodes/psd/save_psd.py 实现逐分支一致（见 docs/架构与开发规范.md 与
openspec/changes/archive/2026-12-16-refactor-node-responsibilities/design.md §4）。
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


def merge_layer_sources(layer_data_in):
    """多来源 PSD_LAYERS 合并（旧 1424-1509 规则，含缺陷冻结）。

    len==1 盲解包与「单图层扁平列表」形状冲突：list 恰含 1 个 layer-dict 时，
    旧实现把 layer-dict 当整体返回，下游 `dedupe_layers` 只收 list → 空层
    → pytoshop "No images found"。此处在解包前按协议探测：首项本身是
    layer-dict（含 image 键）时不解包——它就是扁平图层列表；其余形状沿用旧盲解包。
    2026-12-13-savepsd-output-path 实测发现并修正（此前形状不可达，路径功能测试首次触达）。
    """
    if isinstance(layer_data_in, list) and len(layer_data_in) == 1:
        first = layer_data_in[0]
        first_is_layer_dict = is_layer_dict(first)
        if not first_is_layer_dict:
            layer_data_in = first

    if isinstance(layer_data_in, list) and len(layer_data_in) > 0:
        is_layers_list = all(is_layer_dict(x) for x in layer_data_in)
        if not is_layers_list:
            combined_batches = []
            combined_layers = []
            has_batches = False
            for item_idx, item in enumerate(layer_data_in):
                if isinstance(item, dict) and LAYER_BATCHES_KEY in item:
                    has_batches = True
                    item_batches = item.get(LAYER_BATCHES_KEY) or []
                    if isinstance(item_batches, list):
                        for batch_idx, batch_layers in enumerate(item_batches):
                            if not isinstance(batch_layers, list):
                                continue
                            while len(combined_batches) <= batch_idx:
                                combined_batches.append([])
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
                elif isinstance(item, list):
                    item_layers = [layer for layer in item if isinstance(layer, dict)]
                    min_x = min_y = max_x = max_y = None
                    for layer in item_layers:
                        try:
                            lx = int(layer.get("x", 0))
                            ly = int(layer.get("y", 0))
                            lw = int(layer.get("width", 0))
                            lh = int(layer.get("height", 0))
                        except Exception:
                            continue
                        if min_x is None or lx < min_x:
                            min_x = lx
                        if min_y is None or ly < min_y:
                            min_y = ly
                        if max_x is None or (lx + lw) > max_x:
                            max_x = lx + lw
                        if max_y is None or (ly + lh) > max_y:
                            max_y = ly + lh
                    shift_x = -min_x if min_x is not None else 0
                    shift_y = -min_y if min_y is not None else 0

                    has_item_batch = any(
                        isinstance(layer.get("batch_index"), (int, np.integer)) for layer in item_layers
                    )
                    for layer in item_layers:
                        ld = layer.copy()
                        ld["x"] = int(ld.get("x", 0)) + shift_x
                        ld["y"] = int(ld.get("y", 0)) + shift_y
                        existing_order = ld.get("layer_order")
                        if isinstance(existing_order, int):
                            ld["layer_order"] = int(item_idx) * 10000 + int(existing_order)
                        elif has_item_batch:
                            ld["layer_order"] = int(item_idx) * 10000
                        combined_layers.append(ld)

            if has_batches:
                return {LAYER_BATCHES_KEY: combined_batches}
            return combined_layers
    return layer_data_in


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


def collect_image_frames(image):
    """展开 image 输入为 (final_images, final_names)，保留列表/张量与命名分支。"""
    images_to_process = []
    names_to_process = []
    if image is not None:
        images_to_process = image
        if hasattr(image, "names"):
            names_to_process = image.names

    final_images = []
    final_names = []
    if isinstance(images_to_process, list):
        for idx, img_batch in enumerate(images_to_process):
            batch_name = names_to_process[idx] if idx < len(names_to_process) else ""
            if hasattr(img_batch, "shape"):
                if len(img_batch.shape) == 4:
                    for b in range(img_batch.shape[0]):
                        final_images.append(img_batch[b])
                        if batch_name:
                            final_names.append(f"{batch_name} {b + 1}" if img_batch.shape[0] > 1 else batch_name)
                        else:
                            final_names.append("")
                elif len(img_batch.shape) == 3:
                    final_images.append(img_batch)
                    final_names.append(batch_name)
    elif images_to_process is not None and hasattr(images_to_process, "shape"):
        for b in range(images_to_process.shape[0]):
            final_images.append(images_to_process[b])
            final_names.append(names_to_process[b] if b < len(names_to_process) else "")
    return final_images, final_names


def append_image_layers(layers_to_process, image, mask):
    """按现有逆序/掩码翻转规则追加图像派生图层，保留原张量引用。"""
    final_images, final_names = collect_image_frames(image)
    layers = list(layers_to_process)
    if final_images:
        final_images.reverse()
        final_names.reverse()
        if mask is not None and mask.shape[0] > 1:
            mask = torch.flip(mask, [0])

        for i, img_tensor in enumerate(final_images):
            h, w, c = img_tensor.shape
            mask_tensor = None
            if mask is not None:
                if mask.shape[0] == 1:
                    mask_tensor = mask[0]
                elif i < mask.shape[0]:
                    mask_tensor = mask[i]
                else:
                    mask_tensor = mask[0]
            l_name = final_names[i] if i < len(final_names) else ""
            if not l_name:
                l_name = f"图层{len(layers) + 1}"
            layers.append(
                {
                    LAYER_UID_KEY: new_layer_uid(),
                    "image": img_tensor,
                    "mask": mask_tensor,
                    "name": l_name,
                    "opacity": 255,
                    "blend_mode": "normal",
                    "x": 0,
                    "y": 0,
                    "width": w,
                    "height": h,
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


def save_single(prefix, image, mask, layer_data, bg_config, output_dir, save_preview):
    """单批次保存：准备图层/画布，编码并写 PSD，按需生成预览并返回 UI dict。"""
    layers_to_process = prepare_layers(layer_data, image, mask)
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


def save_batched(prefix, image, mask, layer_data, bg_config, output_dir, save_preview):
    """批次哨兵：逐批选择媒体输入并保存，按原顺序合并产物信息。"""
    batches = layer_data.get(LAYER_BATCHES_KEY) or []
    merged_ui = {"images": [], "psd_filename": [], "subfolder": []}
    for i, batch_layers in enumerate(batches):
        if not isinstance(batch_layers, list):
            continue
        batch_image, batch_mask = select_batch_inputs(image, mask, i)
        ui = save_single(f"{prefix}_{i + 1}", batch_image, batch_mask, batch_layers, bg_config, output_dir, save_preview)
        merged_ui["images"].extend(ui.get("images", []) or [])
        merged_ui["psd_filename"].extend(ui.get("psd_filename", []) or [])
        merged_ui["subfolder"].extend(ui.get("subfolder", []) or [])
    return merged_ui


def save_psd(prefix, image, mask, layers, bg_config, output_path):
    """保存服务入口：合并来源，解析目录并按哨兵/单批次分派。"""
    layers_val = merge_layer_sources(layers)
    target_dir = _resolve_output_directory(output_path)
    save_preview = not output_path
    if isinstance(layers_val, dict) and LAYER_BATCHES_KEY in layers_val:
        return save_batched(prefix, image, mask, layers_val, bg_config, target_dir, save_preview)
    return save_single(prefix, image, mask, layers_val, bg_config, target_dir, save_preview)
