"""合并PSD单元节点（旧 HAIGC_CombineUnits，haigc_psd.py:3179-3436）。

已登记缺陷冻结：单元归一化抹掉单元内 x/y 偏移（旧 3310-3315）、间隔层
batch_index 比名称差一。见 docs/重构方案.md §5。
"""

import torch
from comfy_api.latest import io

from ...core.psd_layers import extract_units, hex_to_rgb, make_spacer_layer, unwrap_link_input
from ...core.validation import validate_parameters

LAYOUT_CHOICES = ["向下", "向上", "向左", "向右"]


class CombinePSDUnits(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_CombinePSDUnits",
            display_name="合并PSD单元",
            category="MediaToolkit/PSD",
            description="把多个PSD单元（批次图层数据）按方向重新排版合并为一份图层数据。输入支持批次哨兵字典、按batch_index分组的扁平列表或多来源嵌套列表；排版方式决定单元间方向，间距为单元间距（负值重叠），间距大于0时插入纯色间隔层。输出扁平图层数据，可直接供保存PSD文件使用。注意：单元内图层相对偏移按旧行为归零（已登记缺陷冻结）。待用户宿主验证合并排版。",
            is_input_list=True,
            inputs=[
                io.Custom("PSD_LAYERS").Input(
                    "layers",
                    display_name="图层数据",
                    tooltip="构建PSD图层数据的输出（批次哨兵或扁平列表），或多个来源的合并输入。",
                ),
                io.Combo.Input(
                    "layout_mode",
                    display_name="排版方式",
                    options=LAYOUT_CHOICES,
                    default="向下",
                    tooltip="单元排布方向：向下/向上=垂直排列，向左/向右=水平排列。",
                ),
                io.Int.Input(
                    "spacing",
                    display_name="间距",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="单元间距像素，-10000～10000；负值产生重叠；大于0时按间距颜色插入间隔层。",
                ),
                io.String.Input(
                    "spacing_color",
                    display_name="间距颜色",
                    default="#FFFFFF",
                    tooltip="间隔层纯色，#RRGGBB；解析失败时不插入间隔层。",
                ),
            ],
            outputs=[
                io.Custom("PSD_LAYERS").Output(
                    "layers",
                    display_name="图层数据",
                    tooltip="合并后的扁平图层数据（batch_index 重写为单元序号），供保存PSD文件使用。",
                ),
            ],
        )

    @classmethod
    def execute(cls, layers, layout_mode, spacing, spacing_color):
        # is_input_list 节点：widget/链输入以 list 包装到达；先解包标量再进入 schema 校验
        # （2026-12-14 宿主缺陷回归：先校验后解包使合法填写误报「排版方式必须从已声明选项中选择」）。
        layout_mode = unwrap_link_input(layout_mode) or "向下"
        spacing = int(unwrap_link_input(spacing) or 0)
        spacing_color = str(unwrap_link_input(spacing_color) or "#FFFFFF")
        validate_parameters(cls, locals())
        layers_val = layers
        if isinstance(layers_val, list) and len(layers_val) == 1:
            layers_val = layers_val[0]

        units_in = extract_units(layers_val)
        if not units_in:
            return io.NodeOutput([])

        prepared_units = []
        for unit_idx, unit_layers in enumerate(units_in):
            from ...core.psd_layers import is_layer_dict, normalize_layer_copy

            norm_layers = []
            for li, layer in enumerate(unit_layers):
                if not is_layer_dict(layer):
                    continue
                ld = normalize_layer_copy(layer)
                img = ld.get("image")
                if not isinstance(img, torch.Tensor) or img.dim() != 3:
                    continue
                ld["batch_index"] = unit_idx
                if "layer_order" not in ld:
                    ld["layer_order"] = li
                norm_layers.append(ld)

            if not norm_layers:
                continue

            # 旧 3310-3315 冻结：单元内 x/y 归零，单元尺寸取最大图层尺寸（bbox 计算为死代码）。
            for ld in norm_layers:
                ld["x"] = 0
                ld["y"] = 0
            unit_w = max(int(ld.get("width", 0) or 0) for ld in norm_layers)
            unit_h = max(int(ld.get("height", 0) or 0) for ld in norm_layers)
            prepared_units.append((norm_layers, unit_w, unit_h))

        if not prepared_units:
            return io.NodeOutput([])

        merged_layers = []
        origin_x = origin_y = 0
        prev_origin_x = prev_origin_y = 0
        prev_w = prev_h = 0
        rgb = hex_to_rgb(spacing_color) if (spacing > 0 and spacing_color) else None
        spacer_device = None

        for unit_i, (unit_layers, unit_w, unit_h) in enumerate(prepared_units):
            if unit_i == 0:
                new_origin_x = new_origin_y = 0
            else:
                new_origin_x, new_origin_y = origin_x, origin_y
                if layout_mode in ["向右", "right"]:
                    new_origin_x = origin_x + prev_w + spacing
                elif layout_mode in ["向左", "left"]:
                    new_origin_x = origin_x - unit_w - spacing
                elif layout_mode in ["向下", "down"]:
                    new_origin_y = origin_y + prev_h + spacing
                elif layout_mode in ["向上", "up"]:
                    new_origin_y = origin_y - unit_h - spacing

                if rgb is not None:
                    if spacer_device is None:
                        for layer in unit_layers:
                            img = layer.get("image") if isinstance(layer, dict) else None
                            if isinstance(img, torch.Tensor):
                                spacer_device = img.device
                                break
                        if spacer_device is None:
                            spacer_device = torch.device("cpu")

                    spacer_x = spacer_y = spacer_w = spacer_h = 0
                    if layout_mode in ["向右", "right"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = prev_origin_x + prev_w, prev_origin_y, spacing, max(prev_h, unit_h)
                    elif layout_mode in ["向左", "left"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = new_origin_x + unit_w, prev_origin_y, spacing, max(prev_h, unit_h)
                    elif layout_mode in ["向下", "down"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = prev_origin_x, prev_origin_y + prev_h, max(prev_w, unit_w), spacing
                    elif layout_mode in ["向上", "up"]:
                        spacer_x, spacer_y, spacer_w, spacer_h = prev_origin_x, new_origin_y + unit_h, max(prev_w, unit_w), spacing

                    if spacer_w > 0 and spacer_h > 0:
                        # 旧 3386-3399 冻结：间隔层 batch_index=unit_i-1（比名称 Spacing {unit_i} 差一）。
                        spacer = make_spacer_layer(f"Spacing {unit_i}", spacer_x, spacer_y, spacer_w, spacer_h, rgb, device=spacer_device)
                        spacer["batch_index"] = int(unit_i - 1)
                        spacer["layer_order"] = -1
                        merged_layers.append(spacer)

                origin_x, origin_y = new_origin_x, new_origin_y

            for ld in unit_layers:
                out = ld.copy()
                out["x"] = int(out.get("x", 0)) + origin_x
                out["y"] = int(out.get("y", 0)) + origin_y
                merged_layers.append(out)

            prev_origin_x, prev_origin_y = origin_x, origin_y
            prev_w, prev_h = unit_w, unit_h

        g_min_x = g_min_y = None
        for ld in merged_layers:
            try:
                x = int(ld.get("x", 0))
                y = int(ld.get("y", 0))
            except Exception:
                continue
            if g_min_x is None or x < g_min_x:
                g_min_x = x
            if g_min_y is None or y < g_min_y:
                g_min_y = y

        if (g_min_x is not None and g_min_x < 0) or (g_min_y is not None and g_min_y < 0):
            sx = -int(g_min_x or 0) if (g_min_x is not None and g_min_x < 0) else 0
            sy = -int(g_min_y or 0) if (g_min_y is not None and g_min_y < 0) else 0
            if sx or sy:
                for ld in merged_layers:
                    ld["x"] = int(ld.get("x", 0)) + sx
                    ld["y"] = int(ld.get("y", 0)) + sy

        return io.NodeOutput(merged_layers)
