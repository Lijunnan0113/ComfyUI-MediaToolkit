import uuid

from comfy_api.latest import io

from ...core.validation import validate_parameters
from ...core.video import ConfirmationRequired, confirmation_service, media_version


class SelectVideoWithConfirmation(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_SelectVideoWithConfirmation",
            display_name="视频选择与确认",
            category="MediaToolkit/视频",
            description="从三路 VIDEO 按 selected 选择原对象。首次 Queue 中断，后续不同 Queue 的同选择/同媒体版本确认后放行；第三次及后续可复用确认，改选、换媒体或重启重新确认。每次执行检查输入存在，无文件持久化状态；连接的上游仍 eager 求值。只支持带稳定 extra_pnginfo.workflow.id 的上下文，URL 无可信版本不支持确认。媒体内容身份包含解码后帧、音频、帧率及 alpha，开销待实际视频验收。真实宿主队列/工作流隔离待用户手动验证。",
            not_idempotent=True,
            inputs=[
                io.Combo.Input(
                    "selected",
                    display_name="选择视频",
                    options=["video_1", "video_2", "video_3"],
                    default="video_1",
                    tooltip="video_1 选第 1 路；video_2 选第 2 路；video_3 选第 3 路。选择必须对应已提供的 VIDEO，改选需下一次 Queue 确认。",
                ),
                *[
                    io.Video.Input(
                        f"video_{index}",
                        display_name=f"视频 {index}",
                        optional=True,
                        tooltip=f"可选第 {index} 路原生 VIDEO，透传其对象及音频；未连接时不能选择该路放行。",
                    )
                    for index in range(1, 4)
                ],
            ],
            outputs=[
                io.Video.Output(
                    "video", display_name="所选视频", tooltip="确认后的原 VIDEO 对象，不转换媒体、不改变帧或音频。"
                ),
                io.Int.Output(
                    "selected_index",
                    display_name="选择序号",
                    tooltip="所选输入编号：video_1→1、video_2→2、video_3→3，保留原输出槽顺序。",
                ),
            ],
            hidden=[io.Hidden.unique_id, io.Hidden.extra_pnginfo],
        )

    @classmethod
    def fingerprint_inputs(cls, **kwargs):
        return uuid.uuid4().hex

    @classmethod
    def execute(cls, selected, video_1=None, video_2=None, video_3=None):
        from comfy.model_management import InterruptProcessingException
        from comfy_execution.utils import get_executing_context

        validate_parameters(cls, locals())
        metadata = cls.hidden.extra_pnginfo
        workflow = metadata.get("workflow") if isinstance(metadata, dict) else None
        workflow_id = workflow.get("id") if isinstance(workflow, dict) else None
        context = get_executing_context()
        if not isinstance(workflow_id, str) or not workflow_id.strip() or context is None:
            raise ValueError(
                "当前提交缺少稳定 extra_pnginfo.workflow.id 或可验证 Queue 上下文，不支持视频确认；请使用带工作流 ID 的原生前端或 API 元数据。"
            )
        chosen = {"video_1": video_1, "video_2": video_2, "video_3": video_3}[selected]
        version = media_version(chosen) if chosen is not None else None
        try:
            video, selected_index = confirmation_service.choose(
                workflow_id, context.node_id, context.prompt_id, selected, chosen, version, context.list_index
            )
        except ConfirmationRequired as error:
            raise InterruptProcessingException(str(error)) from error
        return io.NodeOutput(video, selected_index)
