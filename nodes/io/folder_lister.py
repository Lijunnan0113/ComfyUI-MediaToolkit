from comfy_api.latest import io

from ...core.files import user_folder
from ...core.validation import validate_parameters


class ListSubfolders(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ListSubfolders",
            display_name="列出子文件夹",
            category="MediaToolkit/输入输出",
            description="读取任意用户父路径，按名称字典序输出最多4个直属子文件夹名称。缺少的端口为空字符串；不递归、不返回完整路径。目录列表变化更新指纹。",
            inputs=[
                io.String.Input(
                    "folder_path",
                    default="",
                    multiline=False,
                    tooltip="任意用户父文件夹路径；留空或不存在时四个端口均为空字符串。",
                )
            ],
            outputs=[
                io.String.Output(f"sub_{i}", tooltip=f"字典序第{i}个子文件夹名称，不存在时为空字符串。")
                for i in range(1, 5)
            ],
        )

    @classmethod
    def execute(cls, folder_path):
        validate_parameters(cls, locals())
        names = cls.fingerprint_inputs(folder_path)
        return io.NodeOutput(*(list(names[:4]) + [""] * max(0, 4 - len(names))))

    @classmethod
    def fingerprint_inputs(cls, folder_path):
        folder = user_folder(folder_path)
        return (
            tuple(sorted(p.name for p in folder.iterdir() if p.is_dir()))
            if folder is not None and folder.is_dir()
            else ()
        )
