"""Photoshop 对象选择节点（PS-01）：单图单框接 ps-select，返回原图尺寸软掩码。

仅做宿主解包与一次服务调用；坐标转换、PNG 交接与原库诊断均由
core.photoshop_selection.select_photoshop_mask 负责。
"""

import folder_paths
from comfy_api.latest import io

from ...core.photoshop_selection import select_photoshop_mask
from ...core.validation import validate_parameters
from ...core.workflow import interrupt_check


def _unwrap_single(value, label):
    """解掉 is_input_list 节点收到的一层宿主列表包装；空表与多项均报错（PS-01 拒绝隐式重复调用）。"""
    if not isinstance(value, list):
        raise ValueError(f"{label} 必须以宿主单项列表形式传入，实际为 {type(value).__name__}。")
    if len(value) != 1:
        raise ValueError(f"{label} 仅支持单图单框，宿主列表必须恰好包含一项，实际收到 {len(value)} 项。")
    return value[0]


class PhotoshopObjectSelection(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_PhotoshopObjectSelection",
            display_name="Photoshop 对象选择",
            category="MediaToolkit/分割",
            description=(
                "使用 Photoshop 对象选择工具，根据单张完整 RGB 原图和单个原图像素坐标框 "
                "[x1,y1,x2,y2] 生成原图尺寸的 MASK，白色表示选中区域。"
                "右下端点 x2、y2 不包含在框内。仅支持单图单框。"
                "需要安装 ps-select 的 Windows 专机，执行时会占用前台鼠标，"
                "并在完成选区导出后请求关闭临时文档。"
            ),
            is_input_list=True,
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="单张完整 RGB 原图 [1,H,W,3]，浮点 0～1；不做裁切或缩放，整图写入临时 PNG 交给 Photoshop。",
                ),
                io.Custom("BOX").Input(
                    "crop_box",
                    display_name="选框",
                    tooltip="单个原图像素坐标框 [x1,y1,x2,y2]，四个整数（Python 或 NumPy 整数，非布尔）；"
                    "左上角为框起点，右下端点为半开区间端点，要求 0 ≤ x1 < x2 ≤ 宽、0 ≤ y1 < y2 ≤ 高。",
                ),
            ],
            outputs=[
                io.Mask.Output(
                    id="mask",
                    display_name="掩码",
                    tooltip="原图尺寸 MASK [1,H,W]，CPU float32 连续值 0～1；白色（1）表示选中区域，可能超出选框范围。",
                )
            ],
        )

    @classmethod
    def execute(cls, image, crop_box):
        # is_input_list 节点：先解包再进入参数校验（SavePSD 2026-12-14 宿主缺陷回归先例）。
        image = _unwrap_single(image, "image")
        crop_box = _unwrap_single(crop_box, "crop_box")
        validate_parameters(cls, locals())
        mask = select_photoshop_mask(
            image,
            crop_box,
            temp_root=folder_paths.get_temp_directory(),
            check_interrupt=interrupt_check,
        )
        return io.NodeOutput(mask)
