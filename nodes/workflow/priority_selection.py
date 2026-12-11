from comfy_api.latest import io

from ...core.tensors import black_rgb_marker
from ...core.validation import validate_parameters


class SelectImageByPriority(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SelectImageByPriority",
            display_name="按优先级选择图像",
            category="MediaToolkit/流程",
            description="从1～8路有图输入选择最小优先级；同值时取较小路号。整批原样透传，上游eager求值；全缺时输出CPU float32的1×1 RGB黑色标记、0、0，不控制组执行顺序。",
            inputs=[
                io.Image.Input("image_1", display_name="第1路图像", optional=True, tooltip="第1路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_1",
                    display_name="第1路优先级",
                    optional=True,
                    default=10,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第1路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
                io.Image.Input("image_2", display_name="第2路图像", optional=True, tooltip="第2路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_2",
                    display_name="第2路优先级",
                    optional=True,
                    default=20,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第2路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
                io.Image.Input("image_3", display_name="第3路图像", optional=True, tooltip="第3路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_3",
                    display_name="第3路优先级",
                    optional=True,
                    default=30,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第3路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
                io.Image.Input("image_4", display_name="第4路图像", optional=True, tooltip="第4路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_4",
                    display_name="第4路优先级",
                    optional=True,
                    default=40,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第4路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
                io.Image.Input("image_5", display_name="第5路图像", optional=True, tooltip="第5路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_5",
                    display_name="第5路优先级",
                    optional=True,
                    default=50,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第5路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
                io.Image.Input("image_6", display_name="第6路图像", optional=True, tooltip="第6路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_6",
                    display_name="第6路优先级",
                    optional=True,
                    default=60,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第6路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
                io.Image.Input("image_7", display_name="第7路图像", optional=True, tooltip="第7路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_7",
                    display_name="第7路优先级",
                    optional=True,
                    default=70,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第7路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
                io.Image.Input("image_8", display_name="第8路图像", optional=True, tooltip="第8路可选图像，整批透传。"),
                io.Int.Input(
                    "priority_8",
                    display_name="第8路优先级",
                    optional=True,
                    default=80,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="第8路优先级，整数0～9999，越小越优先；相同优先级选择较小路号。",
                ),
            ],
            outputs=[
                io.Image.Output("output", tooltip="选中原图或黑色标记。"),
                io.Int.Output("selected_index", tooltip="选中路号1～8，无图为0。"),
                io.Int.Output("priority", tooltip="选中优先级，无图为0。"),
            ],
        )

    @classmethod
    def execute(
        cls,
        image_1=None,
        priority_1=10,
        image_2=None,
        priority_2=20,
        image_3=None,
        priority_3=30,
        image_4=None,
        priority_4=40,
        image_5=None,
        priority_5=50,
        image_6=None,
        priority_6=60,
        image_7=None,
        priority_7=70,
        image_8=None,
        priority_8=80,
    ):
        values = locals()
        validate_parameters(cls, values)
        candidates = [
            (values[f"priority_{i}"], i, values[f"image_{i}"]) for i in range(1, 9) if values[f"image_{i}"] is not None
        ]
        if not candidates:
            return io.NodeOutput(black_rgb_marker(), 0, 0)
        priority, index, image = min(candidates, key=lambda item: (item[0], item[1]))
        return io.NodeOutput(image, index, priority)
