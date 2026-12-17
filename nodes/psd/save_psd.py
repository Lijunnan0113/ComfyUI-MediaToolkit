"""保存PSD文件节点（旧 HAIGC_SavePSD，haigc_psd.py:1378-2330）。

V3 输出根：Schema(is_output_node=True) + NodeOutput(ui=...)。
图层整理、媒体配对与保存编排在 core/psd_save.py，pytoshop 写入逻辑在 core/psd_write.py。
"""

from comfy_api.latest import io
from comfy_api.latest import ui as comfy_ui

from ...core.psd_layers import PSD_BG_CONFIG, PSD_LAYERS, unwrap_link_input
from ...core.psd_save import save_psd
from ...core.validation import validate_parameters


class SavePSD(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SavePSD",
            display_name="保存PSD文件",
            category="MediaToolkit/PSD",
            description="把图像/遮罩/图层数据组装为PSD并保存到输出目录，同时生成PNG预览；执行完成后可经前端按钮下载。填写输出路径时不生成PNG预览，仅写PSD。图层数据按uid去重、按batch_index分组为「批次 N」组；背景配置决定背景与画布尺寸。图像列表、遮罩列表和多个图层来源都会保留：扁平图层与批次哨兵混合时，扁平图层作为公共层分配给每个输出批次，各文件内独立按uid去重；多来源图像与遮罩按来源配对，批次哨兵按索引逐批分配新增多来源媒体。无法配对的组合在写入前报错。实际PSD文件兼容性与下载按钮待用户宿主验证。",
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
                    tooltip="可选图像；支持单张量批次、图像列表或多图串联输入的图像序列（上游列表会完整保留）。多来源时按来源展开并保持遮罩配对。",
                ),
                io.Mask.Input(
                    "mask",
                    display_name="遮罩",
                    optional=True,
                    tooltip="可选遮罩 [B,H,W]；支持单张量批次或与图像来源对应的遮罩列表。单张掩码广播到所有帧；多来源掩码按来源配对，数量无法配对时写入前报错。",
                ),
                PSD_LAYERS.Input(
                    "layers",
                    display_name="图层数据",
                    optional=True,
                    tooltip="构建PSD图层数据/合并PSD单元的输出；扁平列表或批次哨兵字典。扁平图层与批次哨兵混合时作为公共图层广播到每个输出批次，每个文件内独立去重。",
                ),
                PSD_BG_CONFIG.Input(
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
        bg_val = unwrap_link_input(bg_config)
        output_path_val = str(output_path).strip()

        # 媒体与图层端口保留宿主载荷形态，由保存准备层统一识别来源、配对与分配。
        ui = save_psd(prefix, image, mask, layers, bg_val, output_path_val)
        return io.NodeOutput(ui=comfy_ui.SavedImages(ui["images"]))
