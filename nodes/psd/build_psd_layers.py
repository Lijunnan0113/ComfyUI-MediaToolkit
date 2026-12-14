"""构建PSD图层数据节点（旧 HAIGC_Layer，haigc_psd.py:548-1376）。

行为逐分支冻结（含 docs/重构方案.md §5 登记的 batch_index/layer_order 两分支互换、
跳号命名、批次展开为图层靠字符串落空等缺陷）；元类防猴补丁与未声明 kwargs
（图层名/批次合成方式/*args）为 V1 运行时自defense，不迁移。
"""

import torch
from comfy_api.latest import io

from ...core.psd_layers import (
    LAYER_BATCHES_KEY,
    LAYER_UID_KEY,
    hex_to_rgb,
    make_spacer_layer,
    new_layer_uid,
    slice_mask_for_index,
)
from ...core.validation import validate_parameters

MODE_ALL_ALIASES = ("所有单元合成", "所有单元合成一个PSD", "所有批次合成一个PSD", "所有批合成")
MODE_EACH_ALIASES = ("单个单元合成", "单个单元合成PSD", "每个批次单独合成PSD", "每批合成")

BLEND_MODES = ["正常", "正片叠底", "滤色", "叠加", "变暗", "变亮", "颜色减淡", "颜色加深", "强光", "柔光", "差值", "排除", "色相", "饱和度", "颜色", "明度"]
LAYOUT_MODES = ["叠加", "向右", "向左", "向下", "向上"]
BATCH_MODES = ["所有单元合成", "批次展开为图层", "单个单元合成"]


def _resize_pair(image_tensor, mask_tensor, target_h, target_w):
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


def _resize_to_prev(image_tensor, mask_tensor, layout_mode, prev_w, prev_h, width, height, aspect_preserving=True):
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
        image_tensor, mask_tensor = _resize_pair(image_tensor, mask_tensor, target_h, target_w)
        width, height = target_w, target_h
    return image_tensor, mask_tensor, width, height


class BuildPSDLayers(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_BuildPSDLayers",
            display_name="构建PSD图层数据",
            category="MediaToolkit/PSD",
            description="把图像转换为PSD图层数据，供合并PSD单元与保存PSD文件使用。每批合成方式决定展开方式；排版方式与间距决定多张图的排布（负间距为重叠），间距大于0时插入纯色间隔层；匹配上一层大小按排版方向缩放到前一层尺寸。遮罩按索引对应图层。多来源与单来源多批次的分组键语义按旧行为冻结（存在互换缺陷，见重构方案§5）。待用户宿主验证排版与分组效果。",
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="输入图像；支持批次张量、图像列表或多图串联输入的图像序列（携带图层名）。",
                ),
                io.Combo.Input(
                    "batch_mode",
                    display_name="每批合成方式",
                    options=BATCH_MODES,
                    default="所有单元合成",
                    tooltip="所有单元合成=全部合成到一个PSD（多批次按排版展开并分组）；批次展开为图层=批次逐个展开为图层；单个单元合成=每个批次单独成组，保存时每个批次输出一个PSD。",
                ),
                io.Int.Input(
                    "opacity",
                    display_name="不透明度",
                    default=100,
                    min=0,
                    max=100,
                    step=1,
                    tooltip="图层不透明度百分比0～100；存储时换算为PSD的0～255（整除截断）。",
                ),
                io.Combo.Input(
                    "blend_mode",
                    display_name="混合模式",
                    options=BLEND_MODES,
                    default="正常",
                    tooltip="PSD图层混合模式，16项与Photoshop同名：正常=不混合；正片叠底=相乘变暗；滤色=相加变亮；叠加=亮暗分区混合；变暗=取暗；变亮=取亮；颜色减淡=提亮高光；颜色加深=压暗暗部；强光=强对比；柔光=柔对比；差值=相减取绝对值；排除=低对比差值；色相=取下层明度饱和+上层色相；饱和度=取下层明度色相+上层饱和；颜色=取下层明度+上层色相饱和；明度=取上层明度+下层色相饱和。",
                ),
                io.Combo.Input(
                    "layout_mode",
                    display_name="排版方式",
                    options=LAYOUT_MODES,
                    default="向下",
                    tooltip="多图层排布方向：叠加=全部位于(0,0)；向右/向左=水平展开；向下/向上=垂直展开。",
                ),
                io.Int.Input(
                    "spacing",
                    display_name="间距",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="相邻图层间距像素，-10000～10000；负值产生重叠；大于0时按间距颜色插入间隔层。",
                ),
                io.String.Input(
                    "spacing_color",
                    display_name="间距颜色",
                    default="#FFFFFF",
                    tooltip="间隔层纯色，#RRGGBB；解析失败时不插入间隔层。",
                ),
                io.Boolean.Input(
                    "match_previous_size",
                    display_name="匹配上一层大小",
                    default=True,
                    tooltip="True=按排版方向缩放到前一层尺寸（向左/向右匹配高、向上/向下匹配宽、叠加精确匹配）；不同输入形态的旧行为差异按冻结保留。",
                ),
                io.Mask.Input(
                    "mask",
                    display_name="遮罩",
                    optional=True,
                    tooltip="可选 [B,H,W] 遮罩，按索引对应图层；批次不足时回退第0项（旧行为）。",
                ),
            ],
            outputs=[
                io.Custom("PSD_LAYERS").Output(
                    "layers",
                    display_name="图层数据",
                    tooltip="PSD图层数据：扁平列表或批次哨兵字典（单个单元合成），供合并PSD单元/保存PSD文件使用。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image, batch_mode, opacity, blend_mode, layout_mode, spacing, spacing_color, match_previous_size, mask=None):
        validate_parameters(cls, locals())

        try:
            opacity = int(opacity)
        except (TypeError, ValueError):
            opacity = 100
        try:
            spacing = int(spacing)
        except (TypeError, ValueError):
            spacing = 0
        try:
            match_previous_size = bool(match_previous_size)
        except (TypeError, ValueError):
            match_previous_size = True
        if isinstance(blend_mode, str):
            blend_mode = blend_mode.strip() or "normal"
        if isinstance(layout_mode, str):
            layout_mode = layout_mode.strip() or "向下"
        if isinstance(spacing_color, str):
            spacing_color = spacing_color.strip() or "#FFFFFF"

        mode_raw = str(batch_mode or "").strip()
        if mode_raw in MODE_ALL_ALIASES:
            mode_norm = "all"
        elif mode_raw in MODE_EACH_ALIASES:
            mode_norm = "each"
        else:
            mode_norm = mode_raw

        use_batch_suffix_in_name = mode_norm != "all"

        layers = []
        selected_images = image
        if isinstance(selected_images, list) and len(selected_images) == 1 and isinstance(selected_images[0], torch.Tensor):
            selected_images = selected_images[0]
        selected_names = None
        if hasattr(selected_images, "names"):
            selected_names = selected_images.names

        if isinstance(selected_images, list) and selected_names is None:
            max_list_batch = 1
            for img in selected_images:
                if hasattr(img, "shape") and len(img.shape) == 4:
                    try:
                        max_list_batch = max(max_list_batch, int(img.shape[0]))
                    except Exception:
                        pass

            if max_list_batch <= 1:
                batch_images = []
                for img in selected_images:
                    if not hasattr(img, "shape"):
                        continue
                    if len(img.shape) == 4:
                        batch_images.append(img[0])
                    elif len(img.shape) == 3:
                        batch_images.append(img)

                batch_count = len(batch_images)
                if batch_count == 0:
                    return io.NodeOutput(layers)

                if mode_norm == "each":
                    batches = []
                    for b in range(batch_count):
                        img_tensor = batch_images[b]
                        height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
                        mask_tensor = slice_mask_for_index(mask, b)
                        l_name = "图层1"
                        if use_batch_suffix_in_name and batch_count > 1:
                            l_name = f"{l_name} {b + 1}"
                        batches.append(
                            [
                                {
                                    LAYER_UID_KEY: new_layer_uid(),
                                    "image": img_tensor,
                                    "mask": mask_tensor,
                                    "name": l_name,
                                    "opacity": int(opacity * 255 / 100),
                                    "blend_mode": blend_mode,
                                    "x": 0,
                                    "y": 0,
                                    "width": width,
                                    "height": height,
                                }
                            ]
                        )
                    return io.NodeOutput({LAYER_BATCHES_KEY: batches})

                if mode_norm == "all" and batch_count > 1:
                    base_x = base_y = 0
                    prev_batch_w = prev_batch_h = 0
                    for b in range(batch_count):
                        img_tensor = batch_images[b]
                        height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
                        mask_tensor = slice_mask_for_index(mask, b)

                        current_x = current_y = 0
                        if b > 0:
                            if layout_mode in ["right", "向右"]:
                                current_x = base_x + prev_batch_w + spacing
                                current_y = base_y
                            elif layout_mode in ["left", "向左"]:
                                current_x = base_x - width - spacing
                                current_y = base_y
                            elif layout_mode in ["down", "向下"]:
                                current_x = base_x
                                current_y = base_y + prev_batch_h + spacing
                            elif layout_mode in ["up", "向上"]:
                                current_x = base_x
                                current_y = base_y - height - spacing
                            elif layout_mode not in ["overlap", "叠加"]:
                                current_x = current_y = 0

                        if b > 0 and spacing > 0 and spacing_color and layout_mode not in ["overlap", "叠加"]:
                            rgb = hex_to_rgb(spacing_color)
                            if rgb:
                                spacer_x, spacer_y, spacer_w, spacer_h = 0, 0, 0, 0
                                if layout_mode in ["right", "向右"]:
                                    spacer_x, spacer_y, spacer_w, spacer_h = base_x + prev_batch_w, base_y, spacing, max(prev_batch_h, height)
                                elif layout_mode in ["left", "向左"]:
                                    spacer_x, spacer_y, spacer_w, spacer_h = current_x + width, base_y, spacing, max(prev_batch_h, height)
                                elif layout_mode in ["down", "向下"]:
                                    spacer_x, spacer_y, spacer_w, spacer_h = base_x, base_y + prev_batch_h, max(prev_batch_w, width), spacing
                                elif layout_mode in ["up", "向上"]:
                                    spacer_x, spacer_y, spacer_w, spacer_h = base_x, current_y + height, max(prev_batch_w, width), spacing
                                if spacer_w > 0 and spacer_h > 0:
                                    layers.append(
                                        make_spacer_layer(f"Spacing {len(layers)}", spacer_x, spacer_y, spacer_w, spacer_h, rgb)
                                    )

                        layers.append(
                            {
                                LAYER_UID_KEY: new_layer_uid(),
                                "image": img_tensor,
                                "mask": mask_tensor,
                                "name": "图层1",
                                "opacity": int(opacity * 255 / 100),
                                "blend_mode": blend_mode,
                                "x": current_x,
                                "y": current_y,
                                "width": width,
                                "height": height,
                                "batch_index": b,
                                "layer_order": 0,
                            }
                        )
                        base_x, base_y = current_x, current_y
                        prev_batch_w, prev_batch_h = width, height
                    return io.NodeOutput(layers)

        sources = []
        if isinstance(selected_images, list):
            for idx, img in enumerate(selected_images):
                base_name = ""
                if selected_names is not None and idx < len(selected_names):
                    base_name = selected_names[idx] or ""
                sources.append((img, base_name))
        else:
            sources.append((selected_images, ""))

        batch_count = 1
        for img, _ in sources:
            if hasattr(img, "shape") and len(img.shape) == 4:
                try:
                    batch_count = max(batch_count, int(img.shape[0]))
                except Exception:
                    pass

        group_batches_in_psd = mode_norm == "all" and batch_count > 1

        if mode_norm == "each":
            batches = []
            for b in range(batch_count):
                batch_layers = []
                for s_idx, (img, base_name) in enumerate(sources):
                    if not hasattr(img, "shape"):
                        continue
                    if len(img.shape) == 4:
                        if int(img.shape[0]) == 1:
                            img_tensor = img[0]
                        elif b < int(img.shape[0]):
                            img_tensor = img[b]
                        else:
                            img_tensor = img[0]
                    elif len(img.shape) == 3:
                        img_tensor = img
                    else:
                        continue

                    height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
                    mask_tensor = slice_mask_for_index(mask, b)

                    if base_name:
                        l_name = base_name
                        if use_batch_suffix_in_name and batch_count > 1:
                            l_name = f"{base_name} {b + 1}"
                    else:
                        l_name = f"图层{s_idx + 1}"

                    batch_layers.append(
                        {
                            LAYER_UID_KEY: new_layer_uid(),
                            "image": img_tensor,
                            "mask": mask_tensor,
                            "name": l_name,
                            "opacity": int(opacity * 255 / 100),
                            "blend_mode": blend_mode,
                            "x": 0,
                            "y": 0,
                            "width": width,
                            "height": height,
                        }
                    )
                batches.append(batch_layers)
            return io.NodeOutput({LAYER_BATCHES_KEY: batches})

        if group_batches_in_psd:
            if len(sources) > 1:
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

                        if base_name:
                            l_name = base_name
                        else:
                            l_name = f"图层{s_idx + 1}"

                        if match_previous_size and prev_layer is not None:
                            img_tensor, mask_tensor, width, height = _resize_to_prev(
                                img_tensor, mask_tensor, layout_mode, prev_layer.get("width", 0), prev_layer.get("height", 0), width, height
                            )

                        current_x = current_y = 0
                        if prev_layer is not None and layout_mode not in ["overlap", "叠加"]:
                            prev_x = prev_layer.get("x", 0)
                            prev_y = prev_layer.get("y", 0)
                            prev_w = prev_layer.get("width", 0)
                            prev_h = prev_layer.get("height", 0)
                            if layout_mode in ["right", "向右"]:
                                current_x = prev_x + prev_w + spacing
                                current_y = prev_y
                            elif layout_mode in ["left", "向左"]:
                                current_x = prev_x - width - spacing
                                current_y = prev_y
                            elif layout_mode in ["down", "向下"]:
                                current_x = prev_x
                                current_y = prev_y + prev_h + spacing
                            elif layout_mode in ["up", "向上"]:
                                current_x = prev_x
                                current_y = prev_y - height - spacing

                        ld = {
                            LAYER_UID_KEY: new_layer_uid(),
                            "image": img_tensor,
                            "mask": mask_tensor,
                            "name": l_name,
                            "opacity": int(opacity * 255 / 100),
                            "blend_mode": blend_mode,
                            "x": current_x,
                            "y": current_y,
                            "width": width,
                            "height": height,
                            "batch_index": s_idx,
                            "layer_order": b,
                        }
                        layers.append(ld)
                        prev_layer = ld
                return io.NodeOutput(layers)

            base_x = base_y = 0
            prev_batch_w = prev_batch_h = 0
            for b in range(batch_count):
                batch_layers = []
                prev_layer = None
                for s_idx, (img, base_name) in enumerate(sources):
                    if not hasattr(img, "shape"):
                        continue
                    if len(img.shape) == 4:
                        if int(img.shape[0]) == 1:
                            img_tensor = img[0]
                        elif b < int(img.shape[0]):
                            img_tensor = img[b]
                        else:
                            img_tensor = img[0]
                    elif len(img.shape) == 3:
                        img_tensor = img
                    else:
                        continue

                    height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
                    mask_tensor = slice_mask_for_index(mask, b)

                    if base_name:
                        l_name = base_name
                    else:
                        l_name = f"图层{s_idx + 1}"

                    if match_previous_size and prev_layer is not None:
                        # 单来源多批分支：精确缩放（旧行为，与多来源分支的等比缩放不一致——冻结）。
                        img_tensor, mask_tensor, width, height = _resize_to_prev(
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
                        {
                            LAYER_UID_KEY: new_layer_uid(),
                            "image": img_tensor,
                            "mask": mask_tensor,
                            "name": l_name,
                            "opacity": int(opacity * 255 / 100),
                            "blend_mode": blend_mode,
                            "x": 0,
                            "y": 0,
                            "width": width,
                            "height": height,
                            "batch_index": b,
                            "layer_order": s_idx,
                        }
                    )
                    prev_layer = batch_layers[-1]

                for ld in batch_layers:
                    ld["x"] = 0
                    ld["y"] = 0

                if batch_layers:
                    batch_min_x = min(int(ld.get("x", 0)) for ld in batch_layers)
                    batch_min_y = min(int(ld.get("y", 0)) for ld in batch_layers)
                    if batch_min_x != 0 or batch_min_y != 0:
                        for ld in batch_layers:
                            ld["x"] = int(ld.get("x", 0)) - batch_min_x
                            ld["y"] = int(ld.get("y", 0)) - batch_min_y
                    batch_w = max(int(ld.get("x", 0)) + int(ld.get("width", 0)) for ld in batch_layers)
                    batch_h = max(int(ld.get("y", 0)) + int(ld.get("height", 0)) for ld in batch_layers)
                else:
                    batch_w = batch_h = 0

                current_x = current_y = 0
                if b > 0:
                    if layout_mode in ["right", "向右"]:
                        current_x = base_x + prev_batch_w + spacing
                        current_y = base_y
                    elif layout_mode in ["left", "向左"]:
                        current_x = base_x - batch_w - spacing
                        current_y = base_y
                    elif layout_mode in ["down", "向下"]:
                        current_x = base_x
                        current_y = base_y + prev_batch_h + spacing
                    elif layout_mode in ["up", "向上"]:
                        current_x = base_x
                        current_y = base_y - batch_h - spacing
                    elif layout_mode not in ["overlap", "叠加"]:
                        current_x = current_y = 0

                if b > 0 and spacing > 0 and spacing_color and layout_mode not in ["overlap", "叠加"]:
                    rgb = hex_to_rgb(spacing_color)
                    if rgb:
                        spacer_x, spacer_y, spacer_w, spacer_h = 0, 0, 0, 0
                        if layout_mode in ["right", "向右"]:
                            spacer_x, spacer_y, spacer_w, spacer_h = base_x + prev_batch_w, base_y, spacing, max(prev_batch_h, batch_h)
                        elif layout_mode in ["left", "向左"]:
                            spacer_x, spacer_y, spacer_w, spacer_h = current_x + batch_w, base_y, spacing, max(prev_batch_h, batch_h)
                        elif layout_mode in ["down", "向下"]:
                            spacer_x, spacer_y, spacer_w, spacer_h = base_x, base_y + prev_batch_h, max(prev_batch_w, batch_w), spacing
                        elif layout_mode in ["up", "向上"]:
                            spacer_x, spacer_y, spacer_w, spacer_h = base_x, current_y + batch_h, max(prev_batch_w, batch_w), spacing
                        if spacer_w > 0 and spacer_h > 0:
                            layers.append(make_spacer_layer(f"Spacing {len(layers)}", spacer_x, spacer_y, spacer_w, spacer_h, rgb))

                for ld in batch_layers:
                    ld["x"] = current_x + int(ld.get("x", 0))
                    ld["y"] = current_y + int(ld.get("y", 0))
                    layers.append(ld)

                base_x, base_y = current_x, current_y
                prev_batch_w, prev_batch_h = batch_w, batch_h

            return io.NodeOutput(layers)

        # 通用路径（批次展开为图层、未知模式、单张量单批）
        input_images = []
        input_names = []
        if isinstance(selected_images, list):
            for idx, img in enumerate(selected_images):
                base_name = ""
                if selected_names is not None and idx < len(selected_names):
                    base_name = selected_names[idx] or ""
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
        elif hasattr(selected_images, "shape"):
            for b in range(selected_images.shape[0]):
                input_images.append(selected_images[b])
                input_names.append("")

        batch_size = len(input_images)
        force_overlap = layout_mode in ["overlap", "叠加"]
        last_layer = layers[-1] if layers else None

        for i in range(batch_size):
            img_tensor = input_images[i]
            height, width = int(img_tensor.shape[0]), int(img_tensor.shape[1])
            mask_tensor = slice_mask_for_index(mask, i)

            if match_previous_size and last_layer:
                img_tensor, mask_tensor, width, height = _resize_to_prev(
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
                prev_x = last_layer.get("x", 0)
                prev_y = last_layer.get("y", 0)
                prev_w = last_layer.get("width", 0)
                prev_h = last_layer.get("height", 0)
                if layout_mode in ["right", "向右"]:
                    current_x = prev_x + prev_w + spacing
                    current_y = prev_y
                elif layout_mode in ["left", "向左"]:
                    current_x = prev_x - width - spacing
                    current_y = prev_y
                elif layout_mode in ["down", "向下"]:
                    current_x = prev_x
                    current_y = prev_y + prev_h + spacing
                elif layout_mode in ["up", "向上"]:
                    current_x = prev_x
                    current_y = prev_y - height - spacing

            if (not force_overlap) and last_layer and spacing > 0 and spacing_color:
                rgb = hex_to_rgb(spacing_color)
                if rgb:
                    prev_x = last_layer.get("x", 0)
                    prev_y = last_layer.get("y", 0)
                    prev_w = last_layer.get("width", 0)
                    prev_h = last_layer.get("height", 0)
                    spacer_x, spacer_y, spacer_w, spacer_h = 0, 0, 0, 0
                    if layout_mode in ["right", "向右"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = prev_x + prev_w, prev_y, spacing, max(prev_h, height)
                    elif layout_mode in ["left", "向左"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = prev_x - spacing, prev_y, spacing, max(prev_h, height)
                    elif layout_mode in ["down", "向下"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = prev_x, prev_y + prev_h, max(prev_w, width), spacing
                    elif layout_mode in ["up", "向上"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = prev_x, prev_y - spacing, max(prev_w, width), spacing
                    if spacer_w > 0 and spacer_h > 0:
                        layers.append(make_spacer_layer(f"Spacing {len(layers)}", spacer_x, spacer_y, spacer_w, spacer_h, rgb))

            stack_name = input_names[i] if i < len(input_names) else ""
            if stack_name:
                l_name = stack_name
            else:
                # 旧 1352-1357：通用路径图层名固定为「图层1」+ 批次后缀；自动跳号命名是 spacer 分支行为。
                l_name = "图层1"
                if use_batch_suffix_in_name and batch_size > 1:
                    l_name = f"{l_name} {i + 1}"

            new_layer = {
                LAYER_UID_KEY: new_layer_uid(),
                "image": img_tensor,
                "mask": mask_tensor,
                "name": l_name,
                "opacity": int(opacity * 255 / 100),
                "blend_mode": blend_mode,
                "x": current_x,
                "y": current_y,
                "width": width,
                "height": height,
                "layer_order": i,
            }
            layers.append(new_layer)
            last_layer = new_layer

        return io.NodeOutput(layers)
