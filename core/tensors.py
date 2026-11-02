import cv2
import numpy as np
import torch


def require_normalized_tensor(tensor, label, dimensions):
    if not isinstance(tensor, torch.Tensor) or not tensor.is_floating_point() or tensor.layout != torch.strided:
        raise ValueError(f"{label}必须是稠密浮点张量。")
    if tensor.ndim not in dimensions or tensor.numel() == 0:
        allowed = "、".join(str(dimension) for dimension in dimensions)
        raise ValueError(f"{label}必须是非空 {allowed} 维张量。")
    if tensor.device.type == "meta":
        raise ValueError(f"{label}必须包含实际像素数据。")
    if not bool(torch.isfinite(tensor).all()):
        raise ValueError(f"{label}只能包含有限数值，不能含 NaN 或 Inf。")
    if bool((tensor < 0).any()) or bool((tensor > 1).any()):
        raise ValueError(f"{label}数值必须在 [0,1] 范围内。")
    return tensor


def first_image_uint8_rgb(tensor):
    array = tensor.cpu().numpy() if hasattr(tensor, "cpu") else tensor.numpy()
    while array.ndim > 3:
        array = array[0]
    if array.size == 0:
        raise ValueError("图像不能为空。")
    if array.dtype != np.uint8:
        array = (np.clip(array, 0.0, 1.0) * 255).astype(np.uint8)
    if array.ndim == 2:
        return cv2.cvtColor(array, cv2.COLOR_GRAY2RGB)
    if array.ndim != 3:
        raise ValueError("图像应为 [B,H,W,C]，或单帧 [H,W,C]。")
    if array.shape[2] == 4:
        return cv2.cvtColor(array, cv2.COLOR_RGBA2RGB)
    if array.shape[2] == 1:
        return cv2.cvtColor(array, cv2.COLOR_GRAY2RGB)
    if array.shape[2] != 3:
        raise ValueError("图像通道数必须为 1、3 或 4。")
    return array


def uint8_rgb_to_image(array):
    return torch.from_numpy(array.astype(np.float32) / 255.0).unsqueeze(0)


def first_image_float32(tensor, *, rgb_only=False):
    array = tensor.cpu().numpy() if hasattr(tensor, "cpu") else tensor.numpy()
    while array.ndim > 3:
        array = array[0]
    if array.ndim != 3 or array.size == 0 or array.shape[2] < 1:
        raise ValueError("图像须为非空 [B,H,W,C] 或 [H,W,C]。")
    if rgb_only:
        array = array[:, :, :3]
    if array.dtype == np.uint8:
        return array.astype(np.float32) / 255.0
    return array.astype(np.float32)


def first_mask_float32(tensor, *, clip=False):
    array = tensor.cpu().numpy() if hasattr(tensor, "cpu") else tensor.numpy()
    while array.ndim > 2:
        array = array[0]
    if array.ndim != 2 or array.size == 0:
        raise ValueError("掩码须为非空 [B,H,W] 或 [H,W]。")
    array = array.astype(np.float32)
    return np.clip(array, 0.0, 1.0) if clip else array


def float32_to_mask(array):
    array = array.astype(np.float32)
    if array.ndim == 2:
        array = array[np.newaxis, ...]
    return torch.from_numpy(array)
