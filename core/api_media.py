"""API 图像生成的原尺寸参考图展开、量化与成图解码。"""

import io
import re
from dataclasses import dataclass

import numpy as np
import torch
from PIL import Image

from .api_diagnostics import PreparationError, ProtocolError

REFERENCE_PORTS = 16
DECODE_MAX_PIXELS = 100_000_000


@dataclass(frozen=True)
class ReferenceImage:
    """展开后的单张参考图，按输入位置编号，保留重复引用。"""

    index: int  # 1 起的展示编号
    pixels: np.ndarray  # uint8 RGB 或 RGBA


def frame_uint8_rgb(tensor, label):
    """单帧张量 → uint8 RGB 或 RGBA；批次与列表由调用方展开，本函数只收 3 维。

    先判形状、通道与有限性，再按需转 CPU float32 编码（IMG-09）：
    BF16/FP16/FP32 同色块得到相同 RGB；1 通道复制、3 通道保留、4 通道保留有效透明度；
    其他通道数、非浮点、非有限颜色值在进入 Pillow 前拒绝，不修改原张量。
    """
    if isinstance(tensor, torch.Tensor) and tensor.dim() == 4:
        # 宿主批次可能以 [B,H,W,C] 整体到达（未逐帧展开的 IMAGE 批次）：
        # 多帧在这里是重复展开的职责错误，单帧 4D 降为 3 维。
        if tensor.shape[0] != 1:
            raise ValueError(f"{label}收到 {tensor.shape[0]} 帧批次；批次应由展开逻辑逐帧处理，不直接进入单帧编码")
        tensor = tensor[0]
    if not isinstance(tensor, torch.Tensor):
        raise ValueError(f"{label}必须是稠密浮点张量。")
    if tensor.dim() != 3:
        raise ValueError(f"{label}必须是非空 3 维张量。")
    channels = tensor.shape[2]
    if channels not in (1, 3, 4):
        raise ValueError(f"{label}有 {channels} 个通道；仅支持 1（灰度）、3（RGB）或 4（RGBA）通道")
    if not tensor.is_floating_point() or tensor.layout != torch.strided:
        raise ValueError(f"{label}必须是稠密浮点张量。")
    if tensor.device.type == "meta":
        raise ValueError(f"{label}必须包含实际像素数据。")
    if tensor.numel() == 0:
        raise ValueError(f"{label}必须是非空 3 维张量。")
    if not bool(torch.isfinite(tensor[..., :3]).all()):
        raise ValueError(f"{label}只能包含有限数值，不能含 NaN 或 Inf。")
    array = tensor.detach().to(device="cpu", dtype=torch.float32).numpy()
    if channels == 4 and not np.isfinite(array[..., 3]).all():
        array = array[..., :3]
    elif channels == 1:
        array = np.repeat(array, 3, axis=-1)
    # 量化沿用节点原始行为（85aaa35/0965545）：clip 到 [0,1] 后乘 255 截断为 uint8，不四舍五入。
    return (np.clip(array, 0.0, 1.0) * 255).astype(np.uint8)


def collect_reference_images(images_nesting, *, limit=None, cancel_check=None):
    """把 Autogrow 嵌套 dict 展开为有序 ReferenceImage 组。

    - 端口键必须形如 image_N（N 为 1 起整数），按 N 升序排列（到达序不保证数字序）；
    - 每端口值为宿主 list 包装（单张或多帧批次张量），逐帧展开、保留重复；
    - 未连接端口缺失即跳过（宿主 build_nested_inputs 已剔除）；
    - 混合组跳过空项，已提供的整组为空时防止误发文生图。
    """
    if images_nesting is None:
        images_nesting = {}
    if not isinstance(images_nesting, dict):
        raise ValueError("参考图输入形态不符合预期，请检查连线（须为图像端口或批次）")
    rows = []
    for key, value in images_nesting.items():
        match = re.fullmatch(r"image_([0-9]+)", str(key))
        if not match:
            raise ValueError(f"参考图端口名 {key!r} 不符合 image_N 形态；请连接参考图端口而不是其他输入")
        port = int(match.group(1))
        if not 1 <= port <= REFERENCE_PORTS:
            raise ValueError(f"参考图端口编号 {port} 超出本节点上限 1～{REFERENCE_PORTS} 范围")
        if value is None:
            continue
        rows.append((port, value))
    rows.sort(key=lambda item: item[0])

    references = []

    def expand_frames(value):
        if value is None:
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                yield from expand_frames(item)
        elif isinstance(value, torch.Tensor) and value.dim() == 4:
            for position in range(value.shape[0]):
                yield value[position]
        else:
            yield value

    for port, value in rows:
        for position, frame in enumerate(expand_frames(value), start=1):
            if cancel_check is not None:
                cancel_check()
            if limit is not None and len(references) >= limit:
                raise ValueError(f"参考图超出本节点上限 {limit} 张，请减少输入")
            pixels = frame_uint8_rgb(frame, f"参考图端口 {port} 第 {position} 张")
            references.append(ReferenceImage(len(references) + 1, pixels))
    if images_nesting and not references:
        raise ValueError("已连接的参考图全部为空，未提交请求。请检查上游，或断开参考图以使用文生图。")
    return tuple(references)


def encode_png(pixels):
    stream = io.BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG")
    return stream.getvalue()


def encode_reference(reference):
    try:
        return encode_png(reference.pixels)
    except Exception:
        raise PreparationError(f"参考图 {reference.index}编码失败，请检查素材和分辨率") from None


def decode_image_bytes(data, label):
    """字节 → float32 RGB 张量 [1,H,W,3]；像素上限在读取头部尺寸后、格式转换与像素分配前检查。"""
    try:
        image = Image.open(io.BytesIO(data))
        width, height = image.size
    except Exception:
        raise ProtocolError(f"{label}不是可解码图片；已放弃（不回显内容）。") from None
    if width * height > DECODE_MAX_PIXELS:
        # 先拒绝再 convert：超限图不执行格式转换，不分配完整像素（IMG-14）。
        raise ProtocolError(f"{label}像素数超过本地解码上限；请降低分辨率。")
    try:
        image = image.convert("RGB")
    except Exception:
        raise ProtocolError(f"{label}不是可解码图片；已放弃（不回显内容）。") from None
    array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)
