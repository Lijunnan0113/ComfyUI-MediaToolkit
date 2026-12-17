"""PSD 图层构建：来源分支、几何排版、缩放与间隔层。

行为逐分支对齐旧 BuildPSDLayers（haigc_psd.py:548-1376，冻结规则见
docs/重构方案.md §5）；只依赖张量与普通数据，不访问宿主目录、不写文件、
不依赖节点类。来源识别（宿主列表包装与名称提取）由节点层完成。
"""

from __future__ import annotations

import torch

from .psd_layers import (
    LAYER_BATCHES_KEY,
    LAYER_UID_KEY,
    hex_to_rgb,
    make_spacer_layer,
    new_layer_uid,
    slice_mask_for_index,
)

MODE_ALL = "all"
MODE_EACH = "each"

_OVERLAP_LAYOUTS = ("overlap", "叠加")


def resize_pair(image_tensor, mask_tensor, target_h, target_w):
    resized = torch.nn.functional.interpolate(
        image_tensor.unsqueeze(0).permute(0, 3, 1, 2), size=(target_h, target_w), mode="bilinear", align_corners=False
    )
    image_tensor = resized.permute(0, 2, 3, 1).squeeze(0)
    if mask_tensor is not None:
        mask_resized = torch.nn.functional.interpolate(
            mask_tensor.unsqueeze(0).unsqueeze(0), size=(target_h, target_w), mode="bilinear", align_corners=False
        )
        mask_tensor = mask_resized.squeeze(0).squeeze(0)
    return image_tensor, mask_tensor


def resize_to_previous(image_tensor, mask_tensor, layout_mode, prev_w, prev_h, width, height, aspect_preserving=True):
    """匹配上一层大小（旧分支差异：aspect_preserving=False 为单来源多批分支的精确缩放）。"""
    target_w, target_h = width, height
    if aspect_preserving:
        if layout_mode in ("left", "right", "向左", "向右"):
            if prev_h > 0 and height > 0:
                scale = prev_h / height
                target_h = prev_h
                target_w = int(width * scale)
        elif layout_mode in ("up", "down", "向上", "向下"):
            if prev_w > 0 and width > 0:
                scale = prev_w / width
                target_w = prev_w
                target_h = int(height * scale)
        elif layout_mode in ("overlap", "叠加"):
            if prev_w > 0 and prev_h > 0:
                target_w = prev_w
                target_h = prev_h
    else:
        if prev_w > 0 and prev_h > 0:
            target_w = prev_w
            target_h = prev_h
    if target_w != width or target_h != height:
        image_tensor, mask_tensor = resize_pair(image_tensor, mask_tensor, target_h, target_w)
        width, height = target_w, target_h
    return image_tensor, mask_tensor, width, height


def layout_position(layout_mode, prev_x, prev_y, prev_w, prev_h, width, height, spacing):
    """按排列方向计算当前元素位置；叠加与未知模式保持 (0, 0)。"""
    if layout_mode in ("right", "向右"):
        return prev_x + prev_w + spacing, prev_y
    if layout_mode in ("left", "向左"):
        return prev_x - width - spacing, prev_y
    if layout_mode in ("down", "向下"):
        return prev_x, prev_y + prev_h + spacing
    if layout_mode in ("up", "向上"):
        return prev_x, prev_y - height - spacing
    return 0, 0


def spacer_geometry(layout_mode, prev_x, prev_y, prev_w, prev_h, width, height, spacing):
    """间隔层 (x, y, w, h)；批次路径与通用路径的坐标代数等价，统一在此计算。"""
    if layout_mode in ("right", "向右"):
        return prev_x + prev_w, prev_y, spacing, max(prev_h, height)
    if layout_mode in ("left", "向左"):
        return prev_x - spacing, prev_y, spacing, max(prev_h, height)
    if layout_mode in ("down", "向下"):
        return prev_x, prev_y + prev_h, max(prev_w, width), spacing
    if layout_mode in ("up", "向上"):
        return prev_x, prev_y - spacing, max(prev_w, width), spacing
    return 0, 0, 0, 0


def _append_spacer(layers, layout_mode, spacing, spacing_color, prev_x, prev_y, prev_w, prev_h, width, height):
    if spacing <= 0 or not spacing_color or layout_mode in _OVERLAP_LAYOUTS:
        return
    rgb = hex_to_rgb(spacing_color)
    if not rgb:
        return
    spacer_x, spacer_y, spacer_w, spacer_h = spacer_geometry(
        layout_mode, prev_x, prev_y, prev_w, prev_h, width, height, spacing
    )
    if spacer_w > 0 and spacer_h > 0:
        layers.append(make_spacer_layer(f"Spacing {len(layers)}", spacer_x, spacer_y, spacer_w, spacer_h, rgb))


def _make_layer(
    name,
    image_tensor,
    mask_tensor,
    x,
    y,
    width,
    height,
    pixel_opacity,
    blend_mode,
    *,
    batch_index=None,
    layer_order=None,
    include_batch_index=True,
    include_layer_order=True,
):
    layer = {
        LAYER_UID_KEY: new_layer_uid(),
        "image": image_tensor,
        "mask": mask_tensor,
        "name": name,
        "opacity": pixel_opacity,
        "blend_mode": blend_mode,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }
    if include_batch_index:
        layer["batch_index"] = batch_index
    if include_layer_order:
        layer["layer_order"] = layer_order
    return layer


def _plain_list_batch_images(images):
    """普通列表的 max_list_batch<=1 分支：扁平帧列表；不满足时返回 None。"""
    max_list_batch = 1
    for img in images:
        if hasattr(img, "shape") and len(img.shape) == 4:
            try:
                max_list_batch = max(max_list_batch, int(img.shape[0]))
            except Exception:
                pass
    if max_list_batch > 1:
        return None
    batch_images = []
    for img in images:
        if not hasattr(img, "shape"):
            continue
        if len(img.shape) == 4:
            batch_images.append(img[0])
        elif len(img.shape) == 3:
            batch_images.append(img)
    return batch_images


def _collect_sources(images, names):
    sources = []
    if isinstance(images, list):
        for idx, img in enumerate(images):
            base_name = ""
            if names is not None and idx < len(names):
                base_name = names[idx] or ""
            sources.append((img, base_name))
    else:
        sources.append((images, ""))
    batch_count = 1
    for img, _ in sources:
        if hasattr(img, "shape") and len(img.shape) == 4:
            try:
                batch_count = max(batch_count, int(img.shape[0]))
            except Exception:
                pass
    return sources, batch_count


def _select_source_frame(img, index):
    """单来源帧选择：4D 按索引（不足回退第 0 帧），3D 原样；其他维度跳过。"""
    if not hasattr(img, "shape"):
        return None
    if len(img.shape) == 4:
        if int(img.shape[0]) == 1:
            return img[0]
        if index < int(img.shape[0]):
            return img[index]
        return img[0]
    if len(img.shape) == 3:
        return img
    return None


def _build_plain_list_each_layers(batch_images, mask, pixel_opacity, blend_mode):
    batch_count = len(batch_images)
    batches = []
    for b in range(batch_count):
        img_tensor = batch_images[b]
        height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
        l_name = "图层1"
        if batch_count > 1:
            l_name = f"{l_name} {b + 1}"
        batches.append(
            [
                _make_layer(
                    l_name,
                    img_tensor,
                    slice_mask_for_index(mask, b),
                    0,
                    0,
                    width,
                    height,
                    pixel_opacity,
                    blend_mode,
                    include_batch_index=False,
                    include_layer_order=False,
                )
            ]
        )
    return {LAYER_BATCHES_KEY: batches}


def _build_plain_list_all_layers(batch_images, mask, pixel_opacity, blend_mode, layout_mode, spacing, spacing_color):
    batch_count = len(batch_images)
    layers = []
    base_x = base_y = 0
    prev_batch_w = prev_batch_h = 0
    for b in range(batch_count):
        img_tensor = batch_images[b]
        height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
        mask_tensor = slice_mask_for_index(mask, b)
        current_x = current_y = 0
        if b > 0:
            current_x, current_y = layout_position(
                layout_mode, base_x, base_y, prev_batch_w, prev_batch_h, width, height, spacing
            )
            _append_spacer(
                layers, layout_mode, spacing, spacing_color, base_x, base_y, prev_batch_w, prev_batch_h, width, height
            )
        layers.append(
            _make_layer(
                "图层1",
                img_tensor,
                mask_tensor,
                current_x,
                current_y,
                width,
                height,
                pixel_opacity,
                blend_mode,
                batch_index=b,
                layer_order=0,
            )
        )
        base_x, base_y = current_x, current_y
        prev_batch_w, prev_batch_h = width, height
    return layers


def _build_each_layers(sources, batch_count, mask, pixel_opacity, blend_mode):
    batches = []
    for b in range(batch_count):
        batch_layers = []
        for s_idx, (img, base_name) in enumerate(sources):
            img_tensor = _select_source_frame(img, b)
            if img_tensor is None:
                continue
            height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
            mask_tensor = slice_mask_for_index(mask, b)
            if base_name:
                l_name = base_name
                if batch_count > 1:
                    l_name = f"{base_name} {b + 1}"
            else:
                l_name = f"图层{s_idx + 1}"
            batch_layers.append(
                _make_layer(
                    l_name,
                    img_tensor,
                    mask_tensor,
                    0,
                    0,
                    width,
                    height,
                    pixel_opacity,
                    blend_mode,
                    include_batch_index=False,
                    include_layer_order=False,
                )
            )
        batches.append(batch_layers)
    return {LAYER_BATCHES_KEY: batches}


def _build_grouped_multi_source_layers(
    sources, mask, pixel_opacity, blend_mode, layout_mode, spacing, match_previous_size
):
    layers = []
    for s_idx, (img, base_name) in enumerate(sources):
        if not hasattr(img, "shape"):
            continue
        local_batch = int(img.shape[0]) if len(img.shape) == 4 else 1
        prev_layer = None
        for b in range(local_batch):
            if len(img.shape) == 4:
                if local_batch == 1:
                    img_tensor = img[0]
                elif b < local_batch:
                    img_tensor = img[b]
                else:
                    img_tensor = img[0]
            else:
                img_tensor = img
            height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
            mask_tensor = slice_mask_for_index(mask, b)
            l_name = base_name if base_name else f"图层{s_idx + 1}"
            if match_previous_size and prev_layer is not None:
                img_tensor, mask_tensor, width, height = resize_to_previous(
                    img_tensor,
                    mask_tensor,
                    layout_mode,
                    prev_layer.get("width", 0),
                    prev_layer.get("height", 0),
                    width,
                    height,
                )
            current_x = current_y = 0
            if prev_layer is not None and layout_mode not in _OVERLAP_LAYOUTS:
                current_x, current_y = layout_position(
                    layout_mode,
                    prev_layer.get("x", 0),
                    prev_layer.get("y", 0),
                    prev_layer.get("width", 0),
                    prev_layer.get("height", 0),
                    width,
                    height,
                    spacing,
                )
            ld = _make_layer(
                l_name,
                img_tensor,
                mask_tensor,
                current_x,
                current_y,
                width,
                height,
                pixel_opacity,
                blend_mode,
                batch_index=s_idx,
                layer_order=b,
            )
            layers.append(ld)
            prev_layer = ld
    return layers


def _build_grouped_single_source_layers(
    sources,
    batch_count,
    mask,
    pixel_opacity,
    blend_mode,
    layout_mode,
    spacing,
    spacing_color,
    match_previous_size,
):
    layers = []
    base_x = base_y = 0
    prev_batch_w = prev_batch_h = 0
    for b in range(batch_count):
        batch_layers = []
        prev_layer = None
        for s_idx, (img, base_name) in enumerate(sources):
            img_tensor = _select_source_frame(img, b)
            if img_tensor is None:
                continue
            height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
            mask_tensor = slice_mask_for_index(mask, b)
            l_name = base_name if base_name else f"图层{s_idx + 1}"
            if match_previous_size and prev_layer is not None:
                # 单来源多批分支：精确缩放（旧行为，冻结保留调用位置）。
                img_tensor, mask_tensor, width, height = resize_to_previous(
                    img_tensor,
                    mask_tensor,
                    layout_mode,
                    prev_layer.get("width", 0),
                    prev_layer.get("height", 0),
                    width,
                    height,
                    aspect_preserving=False,
                )
            batch_layers.append(
                _make_layer(
                    l_name,
                    img_tensor,
                    mask_tensor,
                    0,
                    0,
                    width,
                    height,
                    pixel_opacity,
                    blend_mode,
                    batch_index=b,
                    layer_order=s_idx,
                )
            )
            prev_layer = batch_layers[-1]

        if batch_layers:
            batch_w = max(int(ld.get("x", 0)) + int(ld.get("width", 0)) for ld in batch_layers)
            batch_h = max(int(ld.get("y", 0)) + int(ld.get("height", 0)) for ld in batch_layers)
        else:
            batch_w = batch_h = 0

        current_x = current_y = 0
        if b > 0:
            current_x, current_y = layout_position(
                layout_mode, base_x, base_y, prev_batch_w, prev_batch_h, batch_w, batch_h, spacing
            )
            _append_spacer(
                layers, layout_mode, spacing, spacing_color, base_x, base_y, prev_batch_w, prev_batch_h, batch_w, batch_h
            )
        for ld in batch_layers:
            ld["x"] = current_x + int(ld.get("x", 0))
            ld["y"] = current_y + int(ld.get("y", 0))
            layers.append(ld)
        base_x, base_y = current_x, current_y
        prev_batch_w, prev_batch_h = batch_w, batch_h
    return layers


def _build_generic_layers(
    images,
    names,
    mask,
    use_batch_suffix_in_name,
    pixel_opacity,
    blend_mode,
    layout_mode,
    spacing,
    spacing_color,
    match_previous_size,
):
    input_images = []
    input_names = []
    if isinstance(images, list):
        for idx, img in enumerate(images):
            base_name = ""
            if names is not None and idx < len(names):
                base_name = names[idx] or ""
            if hasattr(img, "shape"):
                if len(img.shape) == 4:
                    for b in range(img.shape[0]):
                        input_images.append(img[b])
                        if base_name:
                            if use_batch_suffix_in_name and img.shape[0] > 1:
                                input_names.append(f"{base_name} {b + 1}")
                            else:
                                input_names.append(base_name)
                        else:
                            input_names.append("")
                elif len(img.shape) == 3:
                    input_images.append(img)
                    input_names.append(base_name or "")
    elif hasattr(images, "shape"):
        for b in range(images.shape[0]):
            input_images.append(images[b])
            input_names.append("")

    layers = []
    batch_size = len(input_images)
    force_overlap = layout_mode in _OVERLAP_LAYOUTS
    last_layer = None
    for i in range(batch_size):
        img_tensor = input_images[i]
        height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
        mask_tensor = slice_mask_for_index(mask, i)
        if match_previous_size and last_layer:
            img_tensor, mask_tensor, width, height = resize_to_previous(
                img_tensor,
                mask_tensor,
                layout_mode,
                last_layer.get("width", 0),
                last_layer.get("height", 0),
                width,
                height,
            )
        current_x = current_y = 0
        if not force_overlap and last_layer:
            current_x, current_y = layout_position(
                layout_mode,
                last_layer.get("x", 0),
                last_layer.get("y", 0),
                last_layer.get("width", 0),
                last_layer.get("height", 0),
                width,
                height,
                spacing,
            )
        if (not force_overlap) and last_layer and spacing > 0 and spacing_color:
            _append_spacer(
                layers,
                layout_mode,
                spacing,
                spacing_color,
                last_layer.get("x", 0),
                last_layer.get("y", 0),
                last_layer.get("width", 0),
                last_layer.get("height", 0),
                width,
                height,
            )
        stack_name = input_names[i] if i < len(input_names) else ""
        if stack_name:
            l_name = stack_name
        else:
            # 通用路径：图层名固定为「图层1」+ 批次后缀；跳号命名属于间隔层。
            l_name = "图层1"
            if use_batch_suffix_in_name and batch_size > 1:
                l_name = f"{l_name} {i + 1}"
        new_layer = _make_layer(
            l_name,
            img_tensor,
            mask_tensor,
            current_x,
            current_y,
            width,
            height,
            pixel_opacity,
            blend_mode,
            layer_order=i,
            include_batch_index=False,
        )
        layers.append(new_layer)
        last_layer = new_layer
    return layers


def build_layers(
    images,
    names,
    mask,
    *,
    mode,
    opacity,
    blend_mode,
    layout_mode,
    spacing,
    spacing_color,
    match_previous_size,
):
    """按来源形态与模式返回扁平图层列表或批次哨兵字典。"""
    pixel_opacity = int(opacity * 255 / 100)
    if isinstance(images, list) and names is None:
        batch_images = _plain_list_batch_images(images)
        if batch_images is not None:
            batch_count = len(batch_images)
            if batch_count == 0:
                return []
            if mode == MODE_EACH:
                return _build_plain_list_each_layers(batch_images, mask, pixel_opacity, blend_mode)
            if mode == MODE_ALL and batch_count > 1:
                return _build_plain_list_all_layers(
                    batch_images, mask, pixel_opacity, blend_mode, layout_mode, spacing, spacing_color
                )

    sources, batch_count = _collect_sources(images, names)
    if mode == MODE_EACH:
        return _build_each_layers(sources, batch_count, mask, pixel_opacity, blend_mode)
    if mode == MODE_ALL and batch_count > 1:
        if len(sources) > 1:
            return _build_grouped_multi_source_layers(
                sources, mask, pixel_opacity, blend_mode, layout_mode, spacing, match_previous_size
            )
        return _build_grouped_single_source_layers(
            sources,
            batch_count,
            mask,
            pixel_opacity,
            blend_mode,
            layout_mode,
            spacing,
            spacing_color,
            match_previous_size,
        )
    return _build_generic_layers(
        images,
        names,
        mask,
        mode != MODE_ALL,
        pixel_opacity,
        blend_mode,
        layout_mode,
        spacing,
        spacing_color,
        match_previous_size,
    )
