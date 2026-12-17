"""提示词批量队列节点（旧 PromptBatchQueue，advanced_features.py:10-105）。

稳定指纹覆盖全部十个输入并按字段顺序与类型区分；洗牌使用局部 random.Random(seed)，
不改变进程级随机状态；空结果保留哨兵「无有效提示词」。IS_CHANGED → V3 fingerprint_inputs。
"""

import hashlib
import json
import random

from comfy_api.latest import io

from ...core.validation import validate_parameters

SPLIT_MODES = ["按行分割", "按段落分割", "按分隔符分割"]


def _fingerprint_value(value):
    if value is None:
        return ["none", None]
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, int):
        return ["int", value]
    if isinstance(value, str):
        return ["str", value]
    return [type(value).__name__, repr(value)]


class PromptBatchQueue(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_PromptBatchQueue",
            display_name="提示词批量队列",
            category="MediaToolkit/流程",
            description="把多段提示词分割为列表，工作流按列表数量自动运行多次。分割方式支持按行/按段落（双换行）/自定义分隔符；可选跳过空白、去除首尾空格、最少字符数过滤、随机顺序（种子控制）与前后缀拼接。提示词输出为列表驱动逐项运行；总数量与队列信息说明本次运行。缓存指纹按固定字段顺序与类型覆盖全部十个输入；随机顺序使用局部种子，不改变进程级随机状态；空结果输出哨兵文本「无有效提示词」。待用户宿主验证队列运行。",
            inputs=[
                io.String.Input(
                    "prompt_text",
                    display_name="提示词文本",
                    default="",
                    multiline=True,
                    tooltip="多段提示词文本；按分割方式拆成列表，每段驱动一次工作流运行。",
                ),
                io.Combo.Input(
                    "split_mode",
                    display_name="分割方式",
                    options=SPLIT_MODES,
                    default="按行分割",
                    tooltip="按行分割=每一行一段；按段落分割=双换行分段；按分隔符分割=按自定义分隔符拆分。",
                ),
                io.String.Input(
                    "custom_separator",
                    display_name="自定义分隔符",
                    default="---",
                    optional=True,
                    tooltip="按分隔符分割时使用的分隔字符串；为空时按行分割会报错（Python split 行为）。",
                ),
                io.Boolean.Input(
                    "skip_blank",
                    display_name="跳过空白",
                    default=True,
                    optional=True,
                    tooltip="True=过滤全空白段；False=保留空白段。",
                ),
                io.Boolean.Input(
                    "strip_whitespace",
                    display_name="去除首尾空格",
                    default=True,
                    optional=True,
                    tooltip="True=对每段去除首尾空格；False=保留原样。",
                ),
                io.Boolean.Input(
                    "shuffle",
                    display_name="随机顺序",
                    default=False,
                    optional=True,
                    tooltip="True=按随机种子打乱顺序；False=保持原顺序。",
                ),
                io.Int.Input(
                    "seed",
                    display_name="随机种子",
                    default=0,
                    min=0,
                    max=0xFFFFFFFFFFFFFFFF,
                    step=1,
                    control_after_generate=True,
                    optional=True,
                    tooltip="随机顺序使用的种子，0～2^64-1；相同种子打乱结果一致。",
                ),
                io.String.Input(
                    "prefix",
                    display_name="添加前缀",
                    default="",
                    optional=True,
                    tooltip="拼接到每段开头的文本；空字符串不拼接。",
                ),
                io.String.Input(
                    "suffix",
                    display_name="添加后缀",
                    default="",
                    optional=True,
                    tooltip="拼接到每段结尾的文本；空字符串不拼接。",
                ),
                io.Int.Input(
                    "min_chars",
                    display_name="最少字符数",
                    default=0,
                    min=0,
                    max=9999,
                    step=1,
                    optional=True,
                    tooltip="过滤字符数少于该值的段落（去除首尾空格后统计）；0=不过滤。",
                ),
            ],
            outputs=[
                io.String.Output(
                    "prompt",
                    display_name="提示词",
                    is_output_list=True,
                    tooltip="提示词列表，每项驱动一次运行；空结果为哨兵文本「无有效提示词」。",
                ),
                io.Int.Output("total", display_name="总数量", tooltip="有效提示词数量；空结果为0。"),
                io.String.Output("queue_info", display_name="队列信息", tooltip="本次队列的多行说明文本。"),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, prompt_text, split_mode, custom_separator="---", skip_blank=True, strip_whitespace=True, shuffle=False, seed=0, prefix="", suffix="", min_chars=0):
        """按固定字段顺序和值类型计算稳定指纹；未求值链接的 None 作为独立类型值处理。"""
        fields = (
            ("prompt_text", prompt_text),
            ("split_mode", split_mode),
            ("custom_separator", custom_separator),
            ("skip_blank", skip_blank),
            ("strip_whitespace", strip_whitespace),
            ("shuffle", shuffle),
            ("seed", seed),
            ("prefix", prefix),
            ("suffix", suffix),
            ("min_chars", min_chars),
        )
        payload = json.dumps(
            [[name, *_fingerprint_value(value)] for name, value in fields],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @classmethod
    def execute(cls, prompt_text, split_mode, custom_separator="---", skip_blank=True, strip_whitespace=True, shuffle=False, seed=0, prefix="", suffix="", min_chars=0):
        validate_parameters(cls, locals())

        if split_mode == "按行分割":
            prompts = prompt_text.splitlines()
        elif split_mode == "按段落分割":
            prompts = prompt_text.split("\n\n")
        else:
            prompts = prompt_text.split(custom_separator)

        if skip_blank:
            prompts = [p for p in prompts if p.strip()]
        if strip_whitespace:
            prompts = [p.strip() for p in prompts]
        if min_chars > 0:
            prompts = [p for p in prompts if len(p) >= min_chars]

        if not prompts:
            return io.NodeOutput(["无有效提示词"], 0, "提示词列表为空")

        if prefix or suffix:
            prompts = [f"{prefix}{p}{suffix}" for p in prompts]

        if shuffle:
            random.Random(seed).shuffle(prompts)

        count = len(prompts)

        info = "=== 提示词批量队列 ===\n"
        info += f"分割方式: {split_mode}\n"
        info += f"提示词数量: {count}\n"
        info += f"随机顺序: {'是' if shuffle else '否'}\n"
        if min_chars > 0:
            info += f"最少字符数: {min_chars}\n"
        if shuffle:
            info += f"随机种子: {seed}\n"
        if prefix:
            info += f"前缀: {prefix}\n"
        if suffix:
            info += f"后缀: {suffix}\n"
        info += "✨ 工作流将自动运行 " + str(count) + " 次\n"
        info += "每次运行使用一个提示词"

        return io.NodeOutput(prompts, count, info)
