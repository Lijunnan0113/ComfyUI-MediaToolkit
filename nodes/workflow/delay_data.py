from comfy_api.latest import io

from ...core.validation import validate_parameters
from ...core.workflow import wait_after_memory_cleanup


class DelayData(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_DelayData",
            display_name="延迟数据透传",
            category="MediaToolkit/流程",
            description=(
                "实际执行时先回收Python垃圾，并在CUDA可用时清理未使用的CUDA缓存和IPC缓存，再等待指定秒数后返回原始数据对象。"
                "不卸载模型、不重置显存峰值统计，不保证释放仍被引用的活跃显存。等待支持宿主取消；清理失败会记录警告并继续等待。"
                "保留默认缓存：命中缓存时不重新清理或等待。仅延迟依赖本输出的下游，不控制其他节点组的执行顺序。"
                "张量批量完整透传；宿主列表按正常逐项求值处理。"
            ),
            inputs=[
                io.AnyType.Input(
                    "input_data",
                    display_name="输入数据",
                    tooltip="需要延迟传递的数据；输出保留同一个对象及其批量、类型和设备。",
                ),
                io.Int.Input(
                    "delay_seconds",
                    display_name="延迟秒数",
                    default=5,
                    min=1,
                    max=100,
                    step=1,
                    tooltip="本节点实际执行时等待的整数秒数，范围1至100秒；缓存命中时不等待。等待期间可取消。",
                ),
            ],
            outputs=[
                io.AnyType.Output(
                    "output_data", display_name="输出数据", tooltip="等待完成后返回原始输入对象；取消时不产出结果。"
                )
            ],
        )

    @classmethod
    def execute(cls, input_data, delay_seconds):
        validate_parameters(cls, locals())
        wait_after_memory_cleanup(delay_seconds)
        return io.NodeOutput(input_data)
