"""加载PSD文件节点（旧 HAIGC_LoadPSD，haigc_psd.py:2440-2806）。

已登记缺陷冻结：无文件指纹（覆盖文件不触发重执行）；接受任意可读路径。
psd-tools 惰性导入；读取逻辑在 core/psd_read.py。
"""

import json
import os

from comfy_api.latest import io

from ...core.psd_read import (
    build_layer_info,
    collect_leaf_layers,
    extract_layer_payload,
    get_layer_bbox,
    image_list_to_batch,
    import_psd_image,
    pil_to_image_tensor,
)
from ...core.validation import validate_parameters

OUTPUT_MODES = ["按PSD原位置", "完整原图层"]


class LoadPSD(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_LoadPSD",
            display_name="加载PSD文件",
            category="MediaToolkit/PSD",
            description="读取PSD文件或目录，输出合成图像、逐层图像、图层名称与图层信息JSON。PSD文件路径优先；为空时读取目录内全部PSD（按名称排序）。图层输出模式决定图层按PSD原位置铺满画布或裁剪为原图层内容；图层索引-1输出全部可见叶层，≥0输出单层。文本层带text_content，效果带effects与raw_effects。注意：文件变更不触发重执行（无指纹，旧行为冻结）；可读取任意可读路径。依赖psd-tools（可选依赖组psd）。实际读取效果待用户宿主验证。",
            inputs=[
                io.String.Input(
                    "psd_path",
                    display_name="PSD文件路径",
                    default="",
                    tooltip="单个PSD文件路径（绝对或宿主可解析路径），优先于目录路径；两端引号会被去除。",
                ),
                io.String.Input(
                    "directory",
                    display_name="目录路径",
                    default="",
                    tooltip="PSD 目录路径；仅当文件路径为空时使用，读取目录下全部 .psd（非递归，按名称排序）。",
                ),
                io.Combo.Input(
                    "layer_output_mode",
                    display_name="图层输出模式",
                    options=OUTPUT_MODES,
                    default="完整原图层",
                    tooltip="按PSD原位置=每层输出铺满PSD画布的透明图层；完整原图层=输出裁剪到图层内容大小的图像（默认）。",
                ),
                io.Int.Input(
                    "layer_index",
                    display_name="图层索引",
                    default=-1,
                    min=-1,
                    max=999999,
                    step=1,
                    tooltip="-1=输出全部可见叶层；≥0=仅输出该索引的单个叶层（0起始，超出范围报错）。",
                ),
            ],
            outputs=[
                io.Image.Output("composite", display_name="合成图像", tooltip="PSD 合成图像批量（多文件零填充拼批；无结果为1×1黑图）。"),
                io.Image.Output(
                    "layer_images",
                    display_name="图层图像",
                    is_output_list=True,
                    tooltip="逐层图像列表，每项 [1,H,W,C]，尺寸随图层变化。",
                ),
                io.String.Output("layer_names", display_name="图层名称", tooltip="按文件分组的图层名文本，每行「文件名：图层名列表」。"),
                io.String.Output("layer_info", display_name="图层信息", tooltip="图层元数据 JSON 数组（filename/name/opacity/blend_mode/x/y/width/height/type 及可选 text_content/effects/raw_effects）。"),
            ],
        )

    @classmethod
    def execute(cls, psd_path, directory, layer_output_mode, layer_index):
        validate_parameters(cls, locals())
        PSDImage = import_psd_image()

        file_paths = []
        psd_path_clean = (psd_path or "").strip().strip('"')
        directory_clean = (directory or "").strip().strip('"')

        if psd_path_clean:
            if not os.path.isfile(psd_path_clean):
                raise ValueError(f"PSD文件路径无效: {psd_path_clean}")
            file_paths = [psd_path_clean]
        elif directory_clean:
            if not os.path.isdir(directory_clean):
                raise ValueError(f"目录路径无效: {directory_clean}")
            for name in os.listdir(directory_clean):
                if name.lower().endswith(".psd"):
                    file_paths.append(os.path.join(directory_clean, name))
            file_paths.sort()
        else:
            raise ValueError("请提供PSD文件路径或目录路径。")

        if not file_paths:
            raise ValueError("未找到PSD文件。")

        composite_images = []
        layer_images = []
        layer_data_list = []

        for file_path in file_paths:
            psd = PSDImage.open(file_path)
            screens = [psd]

            for screen in screens:
                composite_pil = screen.composite()
                if composite_pil is not None:
                    composite_images.append(pil_to_image_tensor(composite_pil))

                layers = collect_leaf_layers(screen, include_hidden=False)
                if layer_index >= 0:
                    if layer_index >= len(layers):
                        raise IndexError("图层索引超出范围。")
                    layers = [layers[layer_index]]

                canvas_width = canvas_height = 0
                offset_x = offset_y = 0
                if hasattr(screen, "size"):
                    canvas_width, canvas_height = screen.size
                    offset_x, offset_y = 0, 0
                elif hasattr(screen, "bbox"):
                    bbox = screen.bbox
                    offset_x, offset_y = bbox.left, bbox.top
                    canvas_width, canvas_height = bbox.width, bbox.height

                if canvas_width == 0 or canvas_height == 0:
                    if composite_pil:
                        canvas_width, canvas_height = composite_pil.size
                        offset_x, offset_y = 0, 0
                    else:
                        max_r = max_b = 0
                        for layer in layers:
                            bbox = get_layer_bbox(layer)
                            if bbox:
                                max_r = max(max_r, bbox[2])
                                max_b = max(max_b, bbox[3])
                        if max_r > 0 and max_b > 0:
                            canvas_width = max_r
                            canvas_height = max_b

                for layer in layers:
                    bbox = get_layer_bbox(layer)
                    if bbox is None:
                        continue
                    left, top, right, bottom = bbox
                    if max(0, right - left) == 0 or max(0, bottom - top) == 0:
                        continue

                    final_layer_pil, final_x, final_y = extract_layer_payload(
                        layer,
                        layer_output_mode,
                        canvas_width,
                        canvas_height,
                        offset_x,
                        offset_y,
                        rasterize_styles=True,
                        bbox=bbox,
                    )
                    if final_layer_pil is None:
                        continue

                    layer_img_tensor = pil_to_image_tensor(final_layer_pil)
                    layer_images.append(layer_img_tensor)

                    from ...core.psd_read import get_layer_effects

                    effects_data = get_layer_effects(layer)
                    layer_data_list.append(build_layer_info(layer, file_path, final_x, final_y, layer_img_tensor, effects_data))

        composite_batch = image_list_to_batch(composite_images)

        grouped_names = {}
        for entry in layer_data_list:
            fname = entry.get("filename", "Unknown")
            grouped_names.setdefault(fname, []).append(entry.get("name", ""))

        output_lines = []
        for fname, names in grouped_names.items():
            output_lines.append(f"{fname}：{' '.join(names)}")
        layer_names_str = "\n".join(output_lines)
        layer_info_json = json.dumps(layer_data_list, indent=2, ensure_ascii=False)

        return io.NodeOutput(composite_batch, layer_images, layer_names_str, layer_info_json)
