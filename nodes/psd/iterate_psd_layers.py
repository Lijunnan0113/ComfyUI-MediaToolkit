"""迭代PSD图层节点（旧 HAIGC_LayerIterator，haigc_psd.py:2809-2888）。

2026-12-16 认可契约：入参先经 unwrap_link_input 解包再解析（cb2f7cc 迁入实现即如此）；
有效 JSON 数组元数据按 width/height 裁剪小于尺寸的图层，JSON 对象、损坏 JSON 与缺失
元数据不裁剪；损坏 JSON 仍由裸 except 静默忽略（旧行为冻结）。限制见
docs/已知问题.md，裁剪契约见 openspec/specs/node-package/spec.md。
"""

import json

from comfy_api.latest import io

from ...core.psd_layers import unwrap_image_dual_mode, unwrap_link_input
from ...core.validation import validate_parameters


class IteratePSDLayers(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_IteratePSDLayers",
            display_name="迭代PSD图层",
            category="MediaToolkit/PSD",
            description="把加载PSD文件输出的图层图像按张拆成列表输出，供逐层处理。批次张量或多张列表输入均可；图层信息为可选的JSON元数据。有效 JSON 数组中的宽高小于图像尺寸时会裁剪图层图像；JSON 对象、损坏 JSON 或缺少元数据时不裁剪。待用户宿主验证迭代顺序。",
            is_input_list=True,
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图层图像",
                    tooltip="加载PSD文件的图层图像输出，或单个 [B,H,W,C] 批次张量。",
                ),
                io.String.Input(
                    "layer_info",
                    display_name="图层信息",
                    optional=True,
                    tooltip="加载PSD文件的图层信息 JSON 输出（JSON 数组形态）；有效数组中的宽高较小时会裁剪图像，JSON 对象、损坏或留空不裁剪。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    "image",
                    display_name="图像",
                    is_output_list=True,
                    tooltip="逐张图层图像列表，每项 [1,H,W,C]。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image, layer_info=None):
        # is_input_list 节点：widget/链输入以 list 包装到达；先解包标量再进入 schema 校验。
        layer_info = unwrap_link_input(layer_info) or ""
        validate_parameters(cls, locals())
        images, batch_size, is_list = unwrap_image_dual_mode(image)

        # 2026-12-16 认可契约：解包后解析；有效 JSON 数组元数据按 width/height 裁剪，
        # JSON 对象/损坏/缺失不裁剪。裸 except 静默忽略损坏 JSON（旧行为冻结，见 docs/已知问题.md）。
        meta_data_list = []
        if layer_info:
            try:
                parsed = json.loads(layer_info)
                if isinstance(parsed, list):
                    meta_data_list = parsed
            except Exception:
                pass

        image_list = []
        for i in range(batch_size):
            if is_list:
                current_img = images[i]
                if current_img.dim() == 3:
                    current_img = current_img.unsqueeze(0)
            else:
                current_img = images[i : i + 1]

            if i < len(meta_data_list):
                meta = meta_data_list[i]
                orig_w = meta.get("width", 0)
                orig_h = meta.get("height", 0)
                current_h, current_w = current_img.shape[1], current_img.shape[2]
                if orig_w > 0 and orig_h > 0 and (orig_w < current_w or orig_h < current_h):
                    current_img = current_img[:, :orig_h, :orig_w, :]

            image_list.append(current_img)

        return io.NodeOutput(image_list)
