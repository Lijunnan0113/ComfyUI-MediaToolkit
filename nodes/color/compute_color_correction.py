from comfy_api.latest import io

from ...core.color import compute_color_matrix
from ...core.validation import validate_parameters


class ComputeColorCorrection(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ComputeColorCorrection",
            display_name="计算色卡校正矩阵",
            category="MediaToolkit/色彩",
            description="以首帧色卡的网格采样拟合 Finlayson 2015 根多项式矩阵。沿用内部 uint8 量化、sRGB 编码空间及 colour-science 优先/NumPy SVD 后备路径；矩阵记录实际求解来源。输出依次为版本矩阵、采样 RGB、误差和调试图，不处理整批。",
            inputs=[
                io.Image.Input(
                    "source_image",
                    display_name="色卡图像",
                    tooltip="色卡 IMAGE；仅取首帧，RGBA 丢弃 alpha，内部按 uint8 RGB 计算。",
                ),
                io.Int.Input(
                    "poly_order",
                    display_name="多项式阶数",
                    default=2,
                    min=1,
                    max=4,
                    step=1,
                    tooltip="1 至 4 阶：分别使用 3、6、13、22 个有序根多项式基函数；阶数越高需要更多有效色块。",
                ),
                io.Int.Input(
                    "chart_rows",
                    display_name="色卡行数",
                    default=4,
                    min=1,
                    max=10,
                    step=1,
                    tooltip="网格行数，1 至 10；默认 ColorChecker 为 4 行。",
                ),
                io.Int.Input(
                    "chart_cols",
                    display_name="色卡列数",
                    default=6,
                    min=1,
                    max=10,
                    step=1,
                    tooltip="网格列数，1 至 10；默认 ColorChecker 为 6 列。",
                ),
                io.Int.Input(
                    "sample_radius",
                    display_name="采样半径",
                    default=10,
                    min=1,
                    max=50,
                    step=1,
                    tooltip="色块中心方形采样半径，单位像素，1 至 50；越界部分截到图像边缘。",
                ),
                io.Boolean.Input(
                    "use_preset",
                    display_name="使用预设",
                    default=True,
                    tooltip="开启：自定义目标值为空时用包内 CC24 标准；关闭：为空时输出空矩阵和状态，不改用其他标准。",
                ),
                io.Boolean.Input(
                    "detect_chart",
                    display_name="检测色卡",
                    default=True,
                    tooltip="开启：尝试四边形检测及透视校正，失败回退全图网格；关闭：直接按全图网格采样。",
                ),
                io.String.Input(
                    "target_values",
                    display_name="目标 RGB",
                    default="",
                    multiline=True,
                    optional=True,
                    tooltip="每行至少三个RGB数值，可用空格、逗号或制表符。保留旧解释：全部目标值的最大值大于10才除255，否则直接视为规范化值；[1,1,1]代表白色。最大值在1至10之间时目标会超出通常0至1范围，请使用规范化0至1或最大值大于10的0至255标准。非空时优先于预设。",
                ),
                io.String.Input(
                    "reverse_rows",
                    display_name="倒序行",
                    default="",
                    optional=True,
                    tooltip="逗号分隔零起始行号，如1,3；这些完整采样行从右向左与目标值对齐，空串保持从左向右。",
                ),
            ],
            outputs=[
                io.String.Output(
                    id="correction_matrix",
                    display_name="校正矩阵",
                    tooltip="带协议版本、sRGB编码空间、实际求解路径和有序基函数的 JSON STRING；只交给对应应用节点。",
                ),
                io.String.Output(
                    id="sample_rgb",
                    display_name="采样 RGB",
                    tooltip="按色块顺序输出真实uint8 RGB均值的JSON，范围0至255；已按倒序行选项调整。",
                ),
                io.String.Output(
                    id="fit_error",
                    display_name="拟合误差",
                    tooltip="每块及每通道的拟合绝对误差 JSON；百分数表示 0至1 量程比例；不足色块时为状态文字。",
                ),
                io.Image.Output(
                    id="debug_grid",
                    display_name="采样调试图",
                    tooltip="首帧 CPU float32 RGB 图；网格采样点及检测边界可视化，范围0至1。",
                ),
            ],
        )

    @classmethod
    def execute(
        cls,
        source_image,
        poly_order=2,
        chart_rows=4,
        chart_cols=6,
        sample_radius=10,
        use_preset=True,
        detect_chart=True,
        target_values="",
        reverse_rows="",
    ):
        validate_parameters(cls, locals())
        return io.NodeOutput(
            *compute_color_matrix(
                source_image,
                poly_order,
                chart_rows,
                chart_cols,
                sample_radius,
                use_preset,
                detect_chart,
                target_values,
                reverse_rows,
            )
        )
