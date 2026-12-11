import io as _io
import logging
from pathlib import Path

import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.files import file_identity, input_path
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class LoadRGBAImage(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        import folder_paths

        directory = Path(folder_paths.get_input_directory())
        files = (
            sorted(
                p.name
                for p in directory.iterdir()
                if p.is_file() and p.suffix.lower() in (".png", ".webp", ".tiff", ".tif")
            )
            if directory.is_dir()
            else []
        )
        return io.Schema(
            node_id="MediaToolkit_LoadRGBAImage",
            display_name="加载透明通道图像",
            category="MediaToolkit/输入输出",
            description="从ComfyUI input读取单张PNG/WebP/TIFF；含alpha或灰度保留/生成RGBA，无alpha彩色输出RGB。按实际整数位深统一归一化，CPU float32值域[0,1]。MASK保留不透明度alpha：1不透明、0透明，与官方LoadImage的1-alpha极性不同；不会自动取反。",
            inputs=[
                io.Combo.Input(
                    "image",
                    display_name="图像",
                    options=files or ["(请将图片放入 input 文件夹)"],
                    upload=io.UploadType.image,
                    image_folder=io.FolderType.input,
                    tooltip="input目录中的PNG/WebP/TIFF文件，使用原生图片上传控件；文件选项来自当前目录。",
                )
            ],
            outputs=[
                io.Image.Output("rgba_image", tooltip="单张RGBA或RGB图像，所有通道[0,1]。"),
                io.Mask.Output("mask", tooltip="[1,H,W]不透明度alpha；无alpha图像为全1。"),
            ],
        )

    @classmethod
    def execute(cls, image):
        validate_parameters(cls, locals())
        path = input_path(image)
        data = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        pixels = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
        if pixels is None:
            raise FileNotFoundError(f"无法读取图片：{path}")
        if pixels.ndim == 2:
            pixels = cls._gray_with_alpha_to_rgba(pixels, data)
        elif pixels.shape[2] == 4:
            pixels = cv2.cvtColor(pixels, cv2.COLOR_BGRA2RGBA)
        else:
            pixels = cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB)
        scale = np.iinfo(pixels.dtype).max if np.issubdtype(pixels.dtype, np.integer) else 1.0
        normalized = pixels.astype(np.float32) / scale
        if not np.isfinite(normalized).all() or normalized.min() < 0 or normalized.max() > 1:
            raise ValueError("图像像素必须是有限且可归一化到[0,1]的数值")
        alpha = normalized[:, :, 3] if normalized.shape[2] == 4 else np.ones(normalized.shape[:2], dtype=np.float32)
        logger.debug("已加载透明图像 %s：%s", image, normalized.shape)
        return io.NodeOutput(torch.from_numpy(normalized).unsqueeze(0), torch.from_numpy(alpha.copy()).unsqueeze(0))

    @classmethod
    def _gray_with_alpha_to_rgba(cls, gray, raw_data):
        """OpenCV 把 LA（灰度+alpha）TIFF 解码为二维并丢弃 alpha；用 PIL 后备恢复双通道。"""
        from PIL import Image

        try:
            decoded = Image.open(_io.BytesIO(raw_data.tobytes()))
            if decoded.mode == "LA":
                channels = np.asarray(decoded)
                rgba = np.zeros((channels.shape[0], channels.shape[1], 4), dtype=channels.dtype)
                rgba[..., :3] = channels[..., 0:1]
                rgba[..., 3] = channels[..., 1]
                return rgba
        except (OSError, ValueError) as error:
            logger.debug("LA 后备读取失败，按纯灰度处理：%s", error)
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGBA)

    @classmethod
    def fingerprint_inputs(cls, image):
        return file_identity(input_path(image))
