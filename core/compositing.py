import logging
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)


def canvas_dimensions(height, width, target_size):
    if height < 1 or width < 1:
        raise ValueError("背景尺寸必须大于零。")
    longest = target_size if target_size > 0 else max(height, width)
    aspect = width / float(height)
    if height >= width:
        return (longest, max(1, round(longest * aspect)))
    return (max(1, round(longest / aspect)), longest)


def resize_logo(rgb, alpha, width, height, scale):
    if alpha.shape != rgb.shape[:2]:
        raise ValueError("Logo 掩码尺寸必须与 Logo 图像一致。")
    if (height, width) == rgb.shape[:2]:
        return (rgb, alpha)
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
    premultiplied = np.dstack([rgb * alpha[:, :, np.newaxis], alpha])
    resized = cv2.resize(premultiplied, (width, height), interpolation=interpolation)
    interpolated_alpha = resized[:, :, 3]
    with np.errstate(divide="ignore", invalid="ignore"):
        rgb = resized[:, :, :3] / np.maximum(interpolated_alpha[:, :, np.newaxis], 1e-10)
    rgb = np.nan_to_num(rgb, nan=0.0, posinf=0.0, neginf=0.0)
    return (np.clip(rgb, 0.0, 1.0), np.clip(interpolated_alpha, 0.0, 1.0))


def logo_position(position, canvas_width, canvas_height, logo_width, logo_height):
    right = canvas_width - logo_width
    bottom = canvas_height - logo_height
    positions = {
        "top-left": (0, 0),
        "top-right": (right, 0),
        "bottom-left": (0, bottom),
        "bottom-right": (right, bottom),
        "center": (right // 2, bottom // 2),
        "top-center": (right // 2, 0),
        "bottom-center": (right // 2, bottom),
    }
    if position not in positions:
        raise ValueError("无效的 Logo 合成位置。")
    return positions[position]


def compose_logo(background_rgb, logo_rgb, alpha, target_size, position, scale_mode, offset_x, offset_y):
    background_height, background_width = background_rgb.shape[:2]
    canvas_height, canvas_width = canvas_dimensions(background_height, background_width, target_size)
    longest = max(canvas_height, canvas_width)
    logo_height, logo_width = logo_rgb.shape[:2]
    if scale_mode == "fit":
        scale = longest / float(max(logo_height, logo_width))
    elif scale_mode == "fill":
        scale = min(canvas_width / float(logo_width), canvas_height / float(logo_height))
    else:
        raise ValueError("scale_mode 仅支持 fit 或 fill。")
    scaled_width = max(1, round(logo_width * scale))
    scaled_height = max(1, round(logo_height * scale))
    logo_rgb, alpha = resize_logo(logo_rgb, alpha, scaled_width, scaled_height, scale)
    if (canvas_height, canvas_width) != (background_height, background_width):
        interpolation = cv2.INTER_AREA if canvas_width < background_width else cv2.INTER_LANCZOS4
        canvas = cv2.resize(background_rgb, (canvas_width, canvas_height), interpolation=interpolation)
    else:
        canvas = background_rgb.copy()
    x, y = logo_position(position, canvas_width, canvas_height, scaled_width, scaled_height)
    x += offset_x
    y += offset_y
    canvas_x, canvas_y = (max(0, x), max(0, y))
    logo_x, logo_y = (max(0, -x), max(0, -y))
    paste_width = min(scaled_width - logo_x, canvas_width - canvas_x)
    paste_height = min(scaled_height - logo_y, canvas_height - canvas_y)
    if paste_width > 0 and paste_height > 0:
        logo_patch = logo_rgb[logo_y : logo_y + paste_height, logo_x : logo_x + paste_width]
        opacity = alpha[logo_y : logo_y + paste_height, logo_x : logo_x + paste_width].astype(np.float32)[
            :, :, np.newaxis
        ]
        background_patch = canvas[canvas_y : canvas_y + paste_height, canvas_x : canvas_x + paste_width]
        canvas[canvas_y : canvas_y + paste_height, canvas_x : canvas_x + paste_width] = (
            logo_patch * opacity + background_patch * (1 - opacity)
        )
    logger.debug(
        "背景 %dx%d；画布 %dx%d；Logo %dx%d；位置 (%d,%d)",
        background_width,
        background_height,
        canvas_width,
        canvas_height,
        scaled_width,
        scaled_height,
        x,
        y,
    )
    return (np.clip(canvas, 0.0, 1.0), np.dstack([logo_rgb, alpha]))


def load_logo_rgba(path):
    raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if raw is None:
        raise FileNotFoundError(f"无法读取 Logo：{path}")
    if np.issubdtype(raw.dtype, np.integer):
        divisor = float(np.iinfo(raw.dtype).max)
    elif np.issubdtype(raw.dtype, np.floating):
        divisor = 1.0
    else:
        raise ValueError("Logo 图像位深不受支持。")
    if raw.ndim == 2:
        raw = _gray_with_alpha_to_bgra(raw, path)
    elif raw.shape[2] == 3:
        raw = cv2.cvtColor(raw, cv2.COLOR_BGR2BGRA)
    rgba = cv2.cvtColor(raw, cv2.COLOR_BGRA2RGBA).astype(np.float32) / divisor
    if not np.isfinite(rgba).all() or (rgba < 0).any() or (rgba > 1).any():
        raise ValueError("浮点 Logo 文件应使用 [0,1] 通道值。")
    return rgba


def _gray_with_alpha_to_bgra(gray, path):
    """OpenCV 把 LA（灰度+alpha）TIFF 解码为二维并丢弃 alpha；用 PIL 后备恢复双通道。"""
    import io

    from PIL import Image

    try:
        decoded = Image.open(io.BytesIO(Path(path).read_bytes()))
        if decoded.mode == "LA":
            channels = np.asarray(decoded)
            bgra = np.zeros((channels.shape[0], channels.shape[1], 4), dtype=channels.dtype)
            bgra[..., :3] = channels[..., 0:1]
            bgra[..., 3] = channels[..., 1]
            return bgra
    except (OSError, ValueError) as error:
        logger.debug("LA 后备读取失败，按纯灰度处理：%s", error)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGRA)
