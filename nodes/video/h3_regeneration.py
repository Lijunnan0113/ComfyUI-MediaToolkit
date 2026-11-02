from comfy_api.latest import io

from ...core.validation import validate_parameters
from ...core.video import POLL_INTERVAL_DEFAULT, h3_client, h3_payload


def _submission_inputs():
    return [
        io.String.Input(
            "api_key",
            display_name="API 密钥",
            default="",
            multiline=False,
            placeholder="留空使用 MINIMAX_API_KEY",
            tooltip="MiniMax API Key；节点非空值优先，留空回退环境变量 MINIMAX_API_KEY；请勿分享含密钥的工作流。",
        ),
        io.String.Input(
            "prompt",
            display_name="原始提示词",
            default="",
            multiline=True,
            placeholder="生成 768P 源视频时实际使用的最终 prompt",
            tooltip="必填；使用生成 768P 源视频时的最终提示词，去除首尾空白后提交。",
        ),
        io.Boolean.Input(
            "aigc_watermark",
            display_name="AIGC 水印",
            default=False,
            label_on="添加",
            label_off="不添加",
            tooltip="True 向 API 请求添加 AIGC 水印；False 请求不添加。",
        ),
    ]


def _base_video_input():
    return io.Video.Input(
        "base_video",
        display_name="源视频",
        tooltip="符合供应商 H3 再生成要求的 768P VIDEO；本地文件与内存流按原字节 base64 上传，URL 原样提交。保留旧实现本地单媒体 64 MiB 限制，未将它宣称为供应商限制。",
    )


def _submission_schema(node_id, display_name, additional_inputs=(), before_video=()):
    return io.Schema(
        node_id="MediaToolkit_" + node_id,
        display_name=display_name,
        category="MediaToolkit/视频",
        description="提交 MiniMax-H3 2K 视频再生成任务，立即输出 task_id，不等待生成完成。POST 属于付费服务；本地开发只做模拟 API 测试。只有提交与全部祖先缓存签名仍有效时才复用任务；清缓存、重启或祖先改变可能新建任务。POST 网络结果未知时不自动重发。供应商素材规格及真实服务效果待用户手动验证。",
        is_output_node=True,
        not_idempotent=True,
        inputs=[*_submission_inputs(), *before_video, _base_video_input(), *additional_inputs],
        outputs=[
            io.String.Output(
                "task_id",
                display_name="任务 ID",
                tooltip="API 返回的 task_id，可保存后接查询节点续查；输出顺序与原节点一致。",
            )
        ],
        hidden=[io.Hidden.prompt, io.Hidden.unique_id],
    )


class SubmitH3TextRegeneration(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return _submission_schema("SubmitH3TextRegeneration", "提交 H3 文本视频再生成")

    @classmethod
    def execute(cls, api_key, prompt, aigc_watermark, base_video):
        validate_parameters(cls, locals())
        payload = h3_payload(prompt, aigc_watermark, base_video)
        return io.NodeOutput(h3_client.submit(api_key, payload))


class SubmitH3FirstFrameRegeneration(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return _submission_schema(
            "SubmitH3FirstFrameRegeneration",
            "提交 H3 首帧视频再生成",
            before_video=[
                io.Image.Input(
                    "first_frame",
                    display_name="首帧图像",
                    tooltip="原始首帧 IMAGE；批次仅取第一张，内部量化 uint8、RGBA 丢弃 alpha 后编码 PNG，素材角色为 first_frame。",
                )
            ],
        )

    @classmethod
    def execute(cls, api_key, prompt, aigc_watermark, first_frame, base_video):
        validate_parameters(cls, locals())
        payload = h3_payload(prompt, aigc_watermark, base_video, first_frame=first_frame)
        return io.NodeOutput(h3_client.submit(api_key, payload))


class SubmitH3ReferenceRegeneration(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return _submission_schema(
            "SubmitH3ReferenceRegeneration",
            "提交 H3 多模态参考视频再生成",
            additional_inputs=[
                io.Audio.Input(
                    "audio",
                    display_name="参考音频",
                    optional=True,
                    tooltip="可选 AUDIO；取第一批 waveform，按 sample_rate 重编码 MP3 192 kb/s，素材角色 reference_audio；需要 PyAV。",
                ),
                *[
                    io.Image.Input(
                        f"image_{index}",
                        display_name=f"参考图像 {index}",
                        optional=True,
                        tooltip=f"可选第 {index} 路 IMAGE；只取该批第一张，编码 PNG；图像依输入 1～4 的顺序追加，角色 reference_image，未连接则跳过。",
                    )
                    for index in range(1, 5)
                ],
            ],
        )

    @classmethod
    def execute(
        cls,
        api_key,
        prompt,
        aigc_watermark,
        base_video,
        audio=None,
        image_1=None,
        image_2=None,
        image_3=None,
        image_4=None,
    ):
        validate_parameters(cls, locals())
        payload = h3_payload(
            prompt, aigc_watermark, base_video, images=(image_1, image_2, image_3, image_4), audio=audio
        )
        return io.NodeOutput(h3_client.submit(api_key, payload))


class FetchH3Regeneration(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_FetchH3Regeneration",
            display_name="查询并下载 H3 视频",
            category="MediaToolkit/视频",
            description="按已有 task_id 查询 H3 视频，成功后下载到宿主 output。返回真实 SDK VIDEO、原 task_id、状态 JSON；不创建新任务。查询网络故障最多连续重试 10 次，总时限 1800 秒；本地中断不代表远端取消。下载经长度、解码与校验记录检查后原子发布，同任务在本进程串行下载；无有效完成记录的已有文件重新获取。缓存不保证跨进程去重或供应商素材完全性。真实 API/宿主输出目录效果待用户手动验证。",
            is_output_node=True,
            not_idempotent=True,
            inputs=[
                _submission_inputs()[0],
                io.String.Input(
                    "task_id",
                    display_name="任务 ID",
                    default="",
                    multiline=False,
                    placeholder="连接提交输出，或粘贴已有任务 ID",
                    tooltip="非空 task_id；可用于重启后主动续查，仍受供应商查询窗口约束。",
                ),
                io.Int.Input(
                    "poll_interval",
                    display_name="查询间隔",
                    default=POLL_INTERVAL_DEFAULT,
                    min=1,
                    max=60,
                    step=1,
                    tooltip="正常状态查询间隔，单位秒，1～60；网络故障重试间隔最多 3 秒，总时限 1800 秒。",
                ),
            ],
            outputs=[
                io.Video.Output(
                    "video",
                    display_name="视频",
                    tooltip="下载文件包装为 SDK InputImpl.VideoFromFile，保留 VIDEO 类型，可接宿主保存视频节点。",
                ),
                io.String.Output(
                    "task_id", display_name="任务 ID", tooltip="去除首尾空白后的原 task_id；用于保存与继续查询。"
                ),
                io.String.Output(
                    "status_json",
                    display_name="状态 JSON",
                    tooltip="成功任务的原始 task 状态 JSON；只作为状态输出，不写入日志。",
                ),
            ],
        )

    @classmethod
    def execute(cls, api_key, task_id, poll_interval):
        validate_parameters(cls, locals())
        return io.NodeOutput(*h3_client.fetch(api_key, task_id, poll_interval))
