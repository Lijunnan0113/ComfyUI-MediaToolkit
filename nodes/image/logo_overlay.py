import hashlib
import os
from pathlib import Path

import folder_paths
import numpy as np
import torch
from comfy_api.latest import io

from ...core.compositing import compose_logo, load_logo_rgba
from ...core.tensors import first_image_float32
from ...core.validation import validate_parameters


class OverlayLogoFromFile(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        input_dir = folder_paths.get_input_directory()
        logo_files = sorted(
            (
                f
                for f in os.listdir(input_dir)
                if os.path.isfile(os.path.join(input_dir, f)) and f.lower().endswith((".png", ".webp", ".tiff", ".tif"))
            )
        )
        logo_files = logo_files or ["(请将 logo 放入 input 文件夹)"]
        return io.Schema(
            node_id="MediaToolkit_OverlayLogoFromFile",
            display_name="文件 Logo 叠加",
            category="MediaToolkit/图像",
            description="从 ComfyUI input 顶层读取 Logo 文件，按最长边等比缩放并合成到背景首帧。读取 alpha 作为不透明度；无 alpha 和灰度图补全不透明 alpha。使用预乘 alpha 缩放，输出 RGB、CPU float32 [1,H,W,3]。",
            inputs=[
                io.Image.Input("background", tooltip="背景图像，取首帧前 3 通道。", display_name="背景图像"),
                io.Combo.Input(
                    "logo_file",
                    options=logo_files,
                    tooltip="来自 ComfyUI input 顶层的 PNG/WebP/TIFF/TIF 文件；上传由宿主原生控件提供。",
                    upload=io.UploadType.image,
                    image_folder=io.FolderType.input,
                    display_name="Logo文件",
                ),
                io.Int.Input(
                    "target_size",
                    default=0,
                    min=0,
                    max=8192,
                    step=1,
                    tooltip="输出最长边像素数，0=背景原尺寸，范围 0～8192。",
                    optional=True,
                    display_name="输出最长边",
                ),
                io.Combo.Input(
                    "position",
                    options=["top-left", "top-right", "bottom-left", "bottom-right", "center"],
                    default="top-left",
                    tooltip="top-left=左上；top-right=右上；bottom-left=左下；bottom-right=右下；center=居中。",
                    optional=True,
                    display_name="合成位置",
                ),
                io.Int.Input(
                    "offset_x",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="水平偏移像素，正=右，负=左，范围 -10000～10000。",
                    optional=True,
                    display_name="水平偏移",
                ),
                io.Int.Input(
                    "offset_y",
                    default=0,
                    min=-10000,
                    max=10000,
                    step=1,
                    tooltip="垂直偏移像素，正=下，负=上，范围 -10000～10000。",
                    optional=True,
                    display_name="垂直偏移",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="composed", display_name="合成图像", tooltip="RGB Logo 合成结果，仅首帧，CPU float32 [1,H,W,3]。"
                )
            ],
        )

    @classmethod
    def execute(cls, background, logo_file, target_size=0, position="top-left", offset_x=0, offset_y=0):
        validate_parameters(cls, locals())
        logo_path = cls._logo_path(logo_file)
        logo = load_logo_rgba(logo_path)
        background_rgb = first_image_float32(background, rgb_only=True)
        composed, _ = compose_logo(
            background_rgb, logo[:, :, :3], logo[:, :, 3], target_size, position, "fit", offset_x, offset_y
        )
        return io.NodeOutput(torch.from_numpy(composed.astype(np.float32)).unsqueeze(0))

    @classmethod
    def _logo_path(cls, logo_file):
        root = Path(folder_paths.get_input_directory()).resolve()
        path = (root / logo_file).resolve()
        if path.parent != root:
            raise ValueError("Logo 文件必须位于 ComfyUI input 顶层。")
        return path

    @classmethod
    def fingerprint_inputs(cls, logo_file, **kwargs):
        path = cls._logo_path(logo_file)
        if not path.is_file():
            return ("missing", logo_file)
        return hashlib.sha256(path.read_bytes()).hexdigest()
