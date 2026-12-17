"""构建PSD图层数据节点（旧 HAIGC_Layer，haigc_psd.py:548-1376）。

行为逐分支冻结（含 docs/已知问题.md 登记的 batch_index/layer_order 两分支互换、
跳号命名、批次展开为图层靠字符串落空等缺陷）；元类防猴补丁与未声明 kwargs
（图层名/批次合成方式/*args）为 V1 运行时自defense，不迁移。
图层构建、几何缩放与批次组织在 core/psd_build.py。
"""

import torch
from comfy_api.latest import io

from ...core.psd_build import MODE_ALL, MODE_EACH, build_layers
from ...core.validation import validate_parameters

MODE_ALL_ALIASES = ("所有单元合成", "所有单元合成一个PSD", "所有批次合成一个PSD", "所有批合成")
MODE_EACH_ALIASES = ("单个单元合成", "单个单元合成PSD", "每个批次单独合成PSD", "每批合成")

BLEND_MODES = ["正常", "正片叠底", "滤色", "叠加", "变暗", "变亮", "颜色减淡", "颜色加深", "强光", "柔光", "差值", "排除", "色相", "饱和度", "颜色", "明度"]
LAYOUT_MODES = ["叠加", "向右", "向左", "向下", "向上"]
BATCH_MODES = ["所有单元合成", "批次展开为图层", "单个单元合成"]


class BuildPSDLayers(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_BuildPSDLayers",
            display_name="构建PSD图层数据",
            category="MediaToolkit/PSD",
            description="把图像转换为PSD图层数据，供合并PSD单元与保存PSD文件使用。每批合成方式决定展开方式；排版方式与间距决定多张图的排布（负间距为重叠），间距大于0时插入纯色间隔层；匹配上一层大小按排版方向缩放到前一层尺寸。遮罩按索引对应图层。多来源与单来源多批次的分组键语义按旧行为冻结（存在互换缺陷，见《已知问题》中的「构建 PSD 图层」）。待用户宿主验证排版与分组效果。",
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
            mode_norm = MODE_ALL
        elif mode_raw in MODE_EACH_ALIASES:
            mode_norm = MODE_EACH
        else:
            mode_norm = mode_raw

        selected_images = image
        if isinstance(selected_images, list) and len(selected_images) == 1 and isinstance(selected_images[0], torch.Tensor):
            selected_images = selected_images[0]
        selected_names = None
        if hasattr(selected_images, "names"):
            selected_names = selected_images.names

        layers = build_layers(
            selected_images,
            selected_names,
            mask,
            mode=mode_norm,
            opacity=opacity,
            blend_mode=blend_mode,
            layout_mode=layout_mode,
            spacing=spacing,
            spacing_color=spacing_color,
            match_previous_size=match_previous_size,
        )
        return io.NodeOutput(layers)
