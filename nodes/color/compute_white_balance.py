from comfy_api.latest import io

from ...core.color import compute_white_balance
from ...core.validation import validate_parameters


class ComputeWhiteBalance(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ComputeWhiteBalance",
            display_name="计算白平衡矩阵",
            category="MediaToolkit/色彩",
            description="检测首帧底部灰阶条，失败时使用原底部网格规则；以亮度加权对角增益在线性 sRGB 空间求解，按 BT.709 归一化亮度。内部 uint8 采样，保持首帧行为；输出版本矩阵、RGB采样、误差、调试图。",
            inputs=[
                io.Image.Input(
                    "source_image",
                    display_name="灰阶卡图像",
                    tooltip="灰阶卡 IMAGE；仅首帧，RGBA 丢弃 alpha，内部 uint8 RGB 采样。",
                ),
                io.Int.Input(
                    "num_patches",
                    display_name="灰阶数量",
                    default=6,
                    min=3,
                    max=12,
                    step=1,
                    tooltip="期望检测3至12个灰阶；内置标准只有6个，实际求解取采样和目标数量的较小者。",
                ),
                io.Float.Input(
                    "sample_shrink",
                    display_name="采样收缩比例",
                    default=0.15,
                    min=0.02,
                    max=0.4,
                    step=0.01,
                    tooltip="0.02至0.40的比例，用于避开灰阶分隔条及边界；保留原检测和网格采样规则。",
                ),
                io.Boolean.Input(
                    "use_preset",
                    display_name="使用预设",
                    default=True,
                    tooltip="开启：自定义值为空时用内置灰阶；关闭：自定义值为空仍按原有效行为回退同一内置灰阶。非空自定义值优先。",
                ),
                io.Boolean.Input(
                    "reverse_patches",
                    display_name="倒序灰阶",
                    default=False,
                    optional=True,
                    tooltip="开启：将采样灰阶顺序反转再匹配目标；关闭：保持从左到右的检测顺序。",
                ),
                io.String.Input(
                    "custom_ref_values",
                    display_name="自定义标准 RGB",
                    default="",
                    multiline=True,
                    optional=True,
                    tooltip="每行三个0至255的 RGB 标准值，最多取灰阶数量；空串用内置6阶标准，无法提取三元组时沿用预设回退。",
                ),
            ],
            outputs=[
                io.String.Output(
                    id="white_balance_matrix",
                    display_name="白平衡矩阵",
                    tooltip="线性 sRGB 空间的3×3对角增益 JSON，含版本和有序 RGB 基函数。",
                ),
                io.String.Output(
                    id="sample_rgb",
                    display_name="采样 RGB",
                    tooltip="首帧灰阶样本的0至255 RGB均值 JSON；已按倒序选项排列。",
                ),
                io.String.Output(
                    id="fit_error",
                    display_name="拟合误差",
                    tooltip="线性空间绝对误差及百分数 JSON；百分数相对于0至1量程。",
                ),
                io.Image.Output(
                    id="debug_grid",
                    display_name="采样调试图",
                    tooltip="首帧 CPU float32 RGB 图，标注灰阶 ROI及检测卡片带；范围0至1。",
                ),
            ],
        )

    @classmethod
    def execute(
        cls,
        source_image,
        num_patches=6,
        sample_shrink=0.15,
        use_preset=True,
        reverse_patches=False,
        custom_ref_values="",
    ):
        validate_parameters(cls, locals())
        return io.NodeOutput(
            *compute_white_balance(
                source_image,
                num_patches,
                sample_shrink,
                use_preset,
                reverse_patches,
                custom_ref_values,
            )
        )
