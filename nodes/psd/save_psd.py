"""保存PSD文件节点（旧 HAIGC_SavePSD，haigc_psd.py:1378-2330）。

V3 输出根：Schema(is_output_node=True) + NodeOutput(ui=...)；已登记缺陷
（get_val 静默取首项、多来源合并丢层风险）冻结不改，见 docs/重构方案.md §5。
pytoshop/psd_write 逻辑在 core/psd_write.py。
"""

import logging
import os
import re
import time

import numpy as np
import torch
from comfy_api.latest import io
from comfy_api.latest import ui as comfy_ui

from ...core.psd_layers import LAYER_BATCHES_KEY, unwrap_link_input
from ...core.psd_write import (
    build_background_layer,
    build_nested_image,
    compute_canvas_bounds,
    inject_raw_effects,
    lock_background_layer,
    render_preview,
    save_preview_png,
)
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


def _dedupe_layers(layer_rows):
    """按 uid 去重，无 uid 时按属性组合去重（旧 1567-1603 规则）。"""
    result = []
    seen_uids = set()
    seen_fallback = set()
    for layer in layer_rows:
        if not isinstance(layer, dict):
            continue
        if "image" not in layer or not isinstance(layer.get("image"), torch.Tensor):
            continue
        uid = layer.get("__haigc_layer_uid")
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


def _merge_layer_sources(layer_data_in):
    """多来源 PSD_LAYERS 合并（旧 1424-1509 规则，含缺陷冻结）。

    len==1 盲解包与「单图层扁平列表」形状冲突：list 恰含 1 个 layer-dict 时，
    旧实现把 layer-dict 当整体返回，下游 `_dedupe_layers` 只收 list → 空层
    → pytoshop "No images found"。此处在解包前按协议探测：首项本身是
    layer-dict（含 image 键）时不解包——它就是扁平图层列表；其余形状沿用旧盲解包。
    2026-12-13-savepsd-output-path 实测发现并修正（此前形状不可达，路径功能测试首次触达）。
    """
    if isinstance(layer_data_in, list) and len(layer_data_in) == 1:
        first = layer_data_in[0]
        first_is_layer_dict = isinstance(first, dict) and "image" in first
        if not first_is_layer_dict:
            layer_data_in = first

    if isinstance(layer_data_in, list) and len(layer_data_in) > 0:
        is_layers_list = all(isinstance(x, dict) and ("image" in x) for x in layer_data_in)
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

                    has_item_batch = any(isinstance(layer.get("batch_index"), (int, np.integer)) for layer in item_layers)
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


def _layer_sort_key(layer):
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


def _save_single(psd_write_context):
    """单批次保存：返回 UI dict（旧 1567-2330 主体）。"""
    prefix = psd_write_context["prefix"]
    image = psd_write_context["image"]
    mask = psd_write_context["mask"]
    layer_data = psd_write_context["layer_data"]
    bg_config = psd_write_context["bg_config"]
    output_dir = psd_write_context["output_dir"]
    save_preview = psd_write_context["save_preview"]

    layers_to_process = _dedupe_layers(layer_data) if layer_data is not None else []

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
                l_name = f"图层{len(layers_to_process) + 1}"
            layers_to_process.append(
                {
                    "__haigc_layer_uid": __import__("uuid").uuid4().hex,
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

    bg_config = bg_config if isinstance(bg_config, dict) else None

    # 图层适应背景(居中)：就地改写图层位置/尺寸（旧 1742-1824）
    if bg_config and bg_config.get("image") is not None and bg_config.get("adapt_mode") == "图层适应背景(居中)":
        compute_canvas_bounds(layers_to_process, bg_config)

    min_x, min_y, max_x, max_y = compute_canvas_bounds(layers_to_process, bg_config)
    canvas_width = max_x - min_x
    canvas_height = max_y - min_y

    import folder_paths

    full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
        prefix, output_dir, canvas_width, canvas_height
    )
    file_name = f"{filename}_{counter:05}_.psd"

    output_layers = []
    did_group_batches = False

    if bg_config is not None:
        bg_layer, bg_tensor = build_background_layer(bg_config, canvas_width, canvas_height, min_x, min_y)
        output_layers.append(bg_layer)
    else:
        bg_tensor = None

    layers_with_batch = []
    layers_without_batch = []
    batch_indices = set()
    for layer_data_item in layers_to_process:
        if isinstance(layer_data_item, dict) and isinstance(layer_data_item.get("batch_index"), (int, np.integer)):
            layers_with_batch.append(layer_data_item)
            batch_indices.add(int(layer_data_item.get("batch_index")))
        else:
            layers_without_batch.append(layer_data_item)

    if batch_indices:
        batch_to_layers = {}
        for layer_data_item in layers_with_batch:
            batch_to_layers.setdefault(int(layer_data_item.get("batch_index")), []).append(layer_data_item)

        batch_keys = sorted(batch_to_layers.keys())
        if len(batch_keys) > 1:
            did_group_batches = True
            from ...core.psd_write import _import_pytoshop_enums

            pytoshop_enums = _import_pytoshop_enums()
            from pytoshop.user import nested_layers

            for batch_idx in batch_keys:
                child_layers = [build_nested_image(ld, min_x, min_y) for ld in sorted(batch_to_layers[batch_idx], key=_layer_sort_key)]
                child_layers.reverse()
                output_layers.append(
                    nested_layers.Group(
                        name=f"批次 {batch_idx + 1}".replace("\x00", ""),
                        visible=True,
                        opacity=255,
                        group_id=0,
                        blend_mode=pytoshop_enums.BlendMode.pass_through,
                        layers=child_layers,
                        closed=True,
                    )
                )
        else:
            only_batch_idx = batch_keys[0]
            child_layers = [build_nested_image(ld, min_x, min_y) for ld in sorted(batch_to_layers[only_batch_idx], key=_layer_sort_key)]
            child_layers.reverse()
            output_layers.extend(child_layers)

        for layer_data_item in layers_without_batch:
            output_layers.append(build_nested_image(layer_data_item, min_x, min_y))
    else:
        for layer_data_item in layers_to_process:
            output_layers.append(build_nested_image(layer_data_item, min_x, min_y))

    output_layers.reverse()

    psd = _build_psd_object(output_layers, canvas_width, canvas_height)
    if not did_group_batches:
        inject_raw_effects(psd, layers_to_process)
    lock_background_layer(psd, bg_config)

    file_path = os.path.join(full_output_folder, file_name)
    with open(file_path, "wb") as f:
        psd.write(f)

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


def _build_psd_object(output_layers, canvas_width, canvas_height):
    from ...core.psd_write import _import_pytoshop_enums

    pytoshop_enums = _import_pytoshop_enums()
    from pytoshop.user import nested_layers

    try:
        from pytoshop import codecs as psd_codecs

        packbits_available = hasattr(psd_codecs, "packbits")
    except Exception:
        packbits_available = False
    preferred = pytoshop_enums.Compression.rle if packbits_available else pytoshop_enums.Compression.raw
    try:
        return nested_layers.nested_layers_to_psd(
            output_layers,
            color_mode=pytoshop_enums.ColorMode.rgb,
            depth=8,
            size=(canvas_width, canvas_height),
            compression=preferred,
        )
    except Exception as error:
        message = repr(error)
        if "packbits" in message and isinstance(error, (NameError, ModuleNotFoundError, ImportError)):
            return nested_layers.nested_layers_to_psd(
                output_layers,
                color_mode=pytoshop_enums.ColorMode.rgb,
                depth=8,
                size=(canvas_width, canvas_height),
                compression=pytoshop_enums.Compression.raw,
            )
        raise


def _execute_batched(prefix, image, mask, layer_data, bg_config, output_dir, save_preview):
    """批次哨兵：逐批递归保存（旧 1511-1565 规则）。"""
    batches = layer_data.get(LAYER_BATCHES_KEY) or []
    merged_ui = {"images": [], "psd_filename": [], "subfolder": []}
    for i, batch_layers in enumerate(batches):
        if not isinstance(batch_layers, list):
            continue
        batch_image = None
        if image is not None:
            if hasattr(image, "shape") and len(image.shape) == 4:
                if image.shape[0] == 1:
                    batch_image = image
                elif i < image.shape[0]:
                    batch_image = image[i].unsqueeze(0)
                else:
                    batch_image = image[0].unsqueeze(0)
            elif isinstance(image, list):
                if len(image) == 1:
                    batch_image = image
                elif i < len(image):
                    batch_image = [image[i]]
                else:
                    batch_image = [image[0]]

        batch_mask = None
        if mask is not None:
            if hasattr(mask, "shape") and len(mask.shape) == 3:
                if mask.shape[0] == 1:
                    batch_mask = mask
                elif i < mask.shape[0]:
                    batch_mask = mask[i].unsqueeze(0)
                else:
                    batch_mask = mask[0].unsqueeze(0)

        ui = _save_single(
            {
                "prefix": f"{prefix}_{i + 1}",
                "image": batch_image,
                "mask": batch_mask,
                "layer_data": batch_layers,
                "bg_config": bg_config,
                "output_dir": output_dir,
                "save_preview": save_preview,
            }
        )
        merged_ui["images"].extend(ui.get("images", []) or [])
        merged_ui["psd_filename"].extend(ui.get("psd_filename", []) or [])
        merged_ui["subfolder"].extend(ui.get("subfolder", []) or [])
    return merged_ui


class SavePSD(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SavePSD",
            display_name="保存PSD文件",
            category="MediaToolkit/PSD",
            description="把图像/遮罩/图层数据组装为PSD并保存到输出目录，同时生成PNG预览；执行完成后可经前端按钮下载。填写输出路径时不生成PNG预览，仅写PSD。图层数据按uid去重、按batch_index分组为「批次 N」组；背景配置决定背景与画布尺寸。已登记缺陷（多来源输入静默取首项等）按旧行为冻结。实际PSD文件兼容性与下载按钮待用户宿主验证。",
            is_output_node=True,
            is_input_list=True,
            inputs=[
                io.String.Input(
                    "filename_prefix",
                    display_name="文件名前缀",
                    default="ComfyUI_PSD",
                    tooltip="输出文件名前缀；多批次时按前缀_N 编号输出多个PSD。",
                ),
                io.Image.Input(
                    "image",
                    display_name="图像",
                    optional=True,
                    tooltip="可选图像；支持普通批次或多图串联输入的图像序列（早期输入位于较上层）。",
                ),
                io.Mask.Input(
                    "mask",
                    display_name="遮罩",
                    optional=True,
                    tooltip="可选遮罩 [B,H,W]；与图像按索引对应，多遮罩与图像数量不一致时按旧行为翻转整批。",
                ),
                io.Custom("PSD_LAYERS").Input(
                    "layers",
                    display_name="图层数据",
                    optional=True,
                    tooltip="构建PSD图层数据/合并PSD单元的输出；扁平列表或批次哨兵字典。",
                ),
                io.Custom("HAIGC_BG_CONFIG").Input(
                    "bg_config",
                    display_name="背景配置",
                    optional=True,
                    tooltip="配置PSD背景的输出；决定背景颜色/图像、不透明度、锁定与适应模式。",
                ),
                io.String.Input(
                    "output_path",
                    display_name="输出路径",
                    default="",
                    optional=True,
                    tooltip="自定义输出目录：支持 Windows 盘符（如 D:\\PSD输出）、共享盘（如 \\\\NAS\\share\\psd）与挂载点；留空=保存到 ComfyUI output 目录。目录不存在时自动创建；支持 %date（YYYY-MM-DD）与 %time（HH-MM-SS）变量。填写后不生成PNG预览，仅写PSD。注意：自定义路径下前端下载按钮不可用，请直接到该目录取文件；路径由使用者自担（与加载PSD文件的任意路径读取对称）。",
                ),
            ],
            outputs=[],
        )

    @classmethod
    def execute(cls, filename_prefix, image=None, mask=None, layers=None, bg_config=None, output_path=""):
        # is_input_list 节点：widget/链输入以 list 包装到达；先解包标量再进入 schema 校验
        # （2026-12-14 宿主缺陷回归：先校验后解包使任何前缀填写误报「文件名前缀必须是文本」）。
        filename_prefix = unwrap_link_input(filename_prefix) or "ComfyUI_PSD"
        output_path = unwrap_link_input(output_path) or ""
        validate_parameters(cls, locals())
        prefix = filename_prefix
        image_val = unwrap_link_input(image)
        mask_val = unwrap_link_input(mask)
        layers_val = unwrap_link_input(layers)
        bg_val = unwrap_link_input(bg_config)
        output_path_val = str(output_path).strip()

        if isinstance(image_val, list) and len(image_val) == 1 and isinstance(image_val[0], torch.Tensor):
            image_val = image_val[0]
        if isinstance(mask_val, list) and len(mask_val) == 1 and isinstance(mask_val[0], torch.Tensor):
            mask_val = mask_val[0]

        layers_val = _merge_layer_sources(layers_val)

        if output_path_val:
            # 方案 1（用户 2026-12-13 确认，参照 SaveImagePlus V2 custom_path）：非空即直接使用，
            # 绕过 output 目录约束；目录创建失败中文报错，不静默回退。
            output_path_val = output_path_val.replace("%date", time.strftime("%Y-%m-%d")).replace(
                "%time", time.strftime("%H-%M-%S")
            )
            output_path_val = os.path.normpath(output_path_val)
            try:
                os.makedirs(output_path_val, exist_ok=True)
            except OSError as error:
                raise ValueError(f"输出路径无法创建: {output_path_val}（{error.strerror or error}）") from error
            target_dir = output_path_val
        else:
            import folder_paths

            target_dir = folder_paths.get_output_directory()

        # 自定义路径不生成 PNG 预览（2026-12-14 用户决定：大预览 PNG 累积致前端卡顿）。
        save_preview = not output_path_val
        if isinstance(layers_val, dict) and LAYER_BATCHES_KEY in layers_val:
            ui = _execute_batched(prefix, image_val, mask_val, layers_val, bg_val, target_dir, save_preview)
        else:
            ui = _save_single(
                {
                    "prefix": prefix,
                    "image": image_val,
                    "mask": mask_val,
                    "layer_data": layers_val,
                    "bg_config": bg_val,
                    "output_dir": target_dir,
                    "save_preview": save_preview,
                }
            )

        return io.NodeOutput(ui=comfy_ui.SavedImages(ui["images"]))
