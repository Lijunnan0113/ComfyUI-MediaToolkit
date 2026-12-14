"""过滤PSD图层节点（旧 HAIGC_LayerFilter，haigc_layer_filter.py:35-219）。

已登记缺陷冻结：单元素列表包多批次张量被双模启发式误判；裸 except 吞坏 JSON；
空结果返回 1×1 黑图。见 docs/重构方案.md §5。
"""

import json
import re

import torch
from comfy_api.latest import io

from ...core.psd_layers import unwrap_image_dual_mode, unwrap_link_input
from ...core.validation import validate_parameters


class FilterPSDLayers(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_FilterPSDLayers",
            display_name="过滤PSD图层",
            category="MediaToolkit/PSD",
            description="按索引与尺寸条件筛选图层图像，输出过滤后的图像列表与JSON信息。选择索引为1起始的序号/区间（如1, 2, 5-7，为空全选）；宽高条件基于图层信息的真实尺寸，无信息时用张量尺寸；最大宽高0表示不限制。反选在显式索引时反转索引选择，无索引时反转尺寸筛选结果。空结果输出1×1黑图与\"[]\"。待用户宿主验证过滤语义。",
            is_input_list=True,
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图层图像",
                    tooltip="加载PSD文件的图层图像输出，或单个 [B,H,W,C] 批次张量。",
                ),
                io.String.Input(
                    "select_indices",
                    display_name="选择索引",
                    default="",
                    tooltip="1起始的序号，逗号或空格分隔，支持区间5-7（含两端）；中英文逗号均可；留空选择全部。",
                ),
                io.Int.Input(
                    "min_width",
                    display_name="最小宽度",
                    default=0,
                    min=0,
                    max=100000,
                    step=1,
                    tooltip="保留宽度不小于该值的图层；0=不限制。优先用图层信息真实尺寸，无信息用张量宽。",
                ),
                io.Int.Input(
                    "min_height",
                    display_name="最小高度",
                    default=0,
                    min=0,
                    max=100000,
                    step=1,
                    tooltip="保留高度不小于该值的图层；0=不限制。优先用图层信息真实尺寸，无信息用张量高。",
                ),
                io.Int.Input(
                    "max_width",
                    display_name="最大宽度",
                    default=0,
                    min=0,
                    max=100000,
                    step=1,
                    tooltip="保留宽度不超过该值的图层；0=不限制。",
                ),
                io.Int.Input(
                    "max_height",
                    display_name="最大高度",
                    default=0,
                    min=0,
                    max=100000,
                    step=1,
                    tooltip="保留高度不超过该值的图层；0=不限制。",
                ),
                io.Boolean.Input(
                    "invert_selection",
                    display_name="反选",
                    default=False,
                    tooltip="True=反转选择；有显式索引时反转索引集合，索引为空时反转尺寸筛选结果。",
                ),
                io.String.Input(
                    "layer_info",
                    display_name="图层信息",
                    optional=True,
                    tooltip="加载PSD文件的图层信息 JSON 输出，提供真实宽高与裁剪尺寸；损坏JSON按缺失处理。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    "filtered_images",
                    display_name="过滤图像",
                    is_output_list=True,
                    tooltip="过滤后图层图像列表（保留原尺寸）；空结果为单个1×1黑图。",
                ),
                io.String.Output(
                    "filtered_info",
                    display_name="过滤信息",
                    tooltip="过滤后图层信息的 JSON 文本；空结果为\"[]\"。",
                ),
            ],
        )

    @classmethod
    def execute(
        cls,
        image,
        select_indices,
        min_width,
        min_height,
        max_width,
        max_height,
        invert_selection,
        layer_info=None,
    ):
        # is_input_list 节点：widget/链输入以 list 包装到达；先解包标量再进入 schema 校验
        # （2026-12-14 宿主缺陷回归：解包值须赋回原参数名，否则 locals() 校验撞包装形态）。
        select_indices = unwrap_link_input(select_indices) or ""
        min_width = unwrap_link_input(min_width) or 0
        min_height = unwrap_link_input(min_height) or 0
        max_width = unwrap_link_input(max_width) or 0
        max_height = unwrap_link_input(max_height) or 0
        invert_selection = bool(unwrap_link_input(invert_selection) or False)
        layer_info = unwrap_link_input(layer_info) or ""
        validate_parameters(cls, locals())

        images, batch_size, is_list = unwrap_image_dual_mode(image)

        layer_data_list = []
        if layer_info:
            try:
                layer_data_list = json.loads(layer_info)
            except Exception:
                pass

        selected_set = set()
        has_explicit_indices = False
        if select_indices.strip():
            has_explicit_indices = True
            select_indices = select_indices.replace("，", ",")
            parts = re.split(r"[,\s]+", select_indices)
            for part in parts:
                if not part:
                    continue
                if "-" in part:
                    try:
                        start, end = map(int, part.split("-"))
                        for i in range(start, end + 1):
                            selected_set.add(i - 1)
                    except ValueError:
                        pass
                else:
                    try:
                        idx = int(part)
                        selected_set.add(idx - 1)
                    except ValueError:
                        pass
        else:
            selected_set = set(range(batch_size))

        final_indices = []
        for i in range(batch_size):
            is_selected = i in selected_set
            if invert_selection and has_explicit_indices:
                is_selected = not is_selected
            if not is_selected:
                continue

            w, h = 0, 0
            if i < len(layer_data_list):
                info = layer_data_list[i]
                w = int(info.get("width", 0))
                h = int(info.get("height", 0))
            else:
                if is_list:
                    img_item = images[i]
                    if img_item.dim() == 4:
                        h, w = img_item.shape[1], img_item.shape[2]
                    else:
                        h, w = img_item.shape[0], img_item.shape[1]
                else:
                    h, w = images.shape[1], images.shape[2]

            size_pass = True
            if w < min_width or h < min_height:
                size_pass = False
            if max_width > 0 and w > max_width:
                size_pass = False
            if max_height > 0 and h > max_height:
                size_pass = False

            if invert_selection and (not has_explicit_indices):
                size_pass = not size_pass

            if not size_pass:
                continue
            final_indices.append(i)

        if not final_indices:
            empty_img = torch.zeros((1, 1, 1, 3))
            return io.NodeOutput([empty_img], "[]")

        filtered_images_list = []
        filtered_data_list = []
        for i in final_indices:
            if is_list:
                img = images[i]
                if img.dim() == 3:
                    img = img.unsqueeze(0)
            else:
                img = images[i : i + 1]

            if i < len(layer_data_list):
                info = layer_data_list[i]
                real_w = int(info.get("width", 0))
                real_h = int(info.get("height", 0))
                if real_w > 0 and real_h > 0:
                    curr_h, curr_w = img.shape[1], img.shape[2]
                    if real_w < curr_w or real_h < curr_h:
                        img = img[:, :real_h, :real_w, :]
                filtered_data_list.append(info)
            else:
                filtered_data_list.append({})

            filtered_images_list.append(img)

        return io.NodeOutput(filtered_images_list, json.dumps(filtered_data_list, indent=2, ensure_ascii=False))
