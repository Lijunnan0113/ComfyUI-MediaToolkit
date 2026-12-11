import logging

import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.files import file_identity, folder_images, user_folder
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class LoadImageByFolderIndex(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_LoadImageByFolderIndex",
            display_name="按文件夹索引加载图像",
            category="MediaToolkit/输入输出",
            description="读取任意用户文件夹中的图片，按含数字的自然文件名排序；索引超出数量时使用最后一张。读取单张CPU float32 RGB图像，内部8位解码，忽略alpha。路径空/无效/无图时返回None、0、空文本；解码失败保留数量和文件名。文件内容与列表变化会更新指纹。",
            inputs=[
                io.String.Input(
                    "folder_path",
                    display_name="文件夹路径",
                    default="",
                    multiline=False,
                    tooltip="任意用户图片文件夹，留空不加载；支持PNG/JPG/JPEG/BMP/WEBP/TIFF。",
                ),
                io.Int.Input(
                    "index",
                    display_name="索引",
                    default=0,
                    min=0,
                    max=9999,
                    step=1,
                    tooltip="自然排序索引，整数0～9999，从0开始；超过数量选择末张。",
                ),
            ],
            outputs=[
                io.Image.Output("image", tooltip="单张RGB图像，范围[0,1]；缺图或解码失败为None。"),
                io.Int.Output("total", tooltip="支持扩展名的图片数量，包括解码失败文件。"),
                io.String.Output("filename", tooltip="所选文件名，无图时为空文本。"),
            ],
        )

    @classmethod
    def execute(cls, folder_path, index):
        validate_parameters(cls, locals())
        files = folder_images(user_folder(folder_path))
        if not files:
            return io.NodeOutput(None, 0, "")
        path = files[min(index, len(files) - 1)]
        try:
            payload = path.read_bytes()
        except OSError as error:
            # 审查 M13：枚举后文件读取失败保留数量与文件名（契约），不吞掉异常假报成功。
            logger.warning("图片文件读取失败，按缺图处理：%s（%s）", path, error)
            return io.NodeOutput(None, len(files), path.name)
        image = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return io.NodeOutput(None, len(files), path.name)
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        return io.NodeOutput(torch.from_numpy(rgb).unsqueeze(0), len(files), path.name)

    @classmethod
    def fingerprint_inputs(cls, folder_path, index):
        files = folder_images(user_folder(folder_path))
        names = tuple(p.name for p in files)
        chosen = file_identity(files[min(max(index, 0), len(files) - 1)]) if files else "missing"
        return (folder_path, names, index, chosen)
