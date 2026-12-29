"""Gemini 图像尺寸适配（GR-01 至 GR-06）与局部重绘目标尺寸（GA-04、GA-05）。

核心分辨率选档、对数比例/面积匹配、主画布几何、补边与源尺度逻辑参考并改写自：
ComfyUI-1hewNodes@cf7e3d5465365f93d05afd82553aedefddf7db2f (Apache-2.0 License)
- nodes/image_resize/image_resize_gemini_31_flash_image.py
- nodes/image_resize/image_resize_gemini_30_pro_image.py
- utils/_image_ops.py

与上游的改写与差异范围：
1. 以单一有序表 ``GEMINI_RESOLUTIONS`` 同时提供固定选项与自动匹配候选，去掉子类继承、
   单档匹配后再拼回预设字符串的往返及 ``PRESET_ALIASES`` 旧别名映射。
2. 按 GR-02 采用暂定的 4 项 512 档尺寸（632x424、600x448、448x600、424x632），
   未沿用上游 16 倍数对齐值（624x416、592x448、448x592、416x624）。
3. 面积距离利用 ``abs(ln(A) - ln(B)) = ln(max(A, B) / min(A, B))`` 的单调等价关系，
   以精确有理数比值比较替代浮点对数差，避免几何中点因浮点误差破坏并列顺序。
4. 图像与掩码共用按精确比例取整的 ``ResizeGeometry``。掩码在像素中心采样，避免往返缩放错位。
   仅图像裁切时主掩码覆盖目标画布，仅掩码输入时配套图像保留完整批量。
5. 改写 ``utils/_image_ops.py`` 的颜色解析与补边：去掉单字母别名、短模式缩写、括号包装与
   静默回退白色，仅在实际消费颜色时解析并校验范围；用周期三角形反射索引替代 ``while`` 循环，
   解决单像素反射轴步长为 0 的死循环问题；双三次插值后立即截断到 ``[0,1]`` 再计算均值和补边。
6. 直接从尺寸计算参考面积和源尺度宽高，避免分配临时源尺寸图像与掩码；``crop``/``pad`` 的参考尺寸
   使用整数运算，``stretch`` 和最终比例倍数按规格使用平方根与取整。源尺度两路均从完成后的
   主输出缩放并保留张量设备与 ``float32``。
7. 使用 PyTorch 张量运算并复用 ``core.tensors`` 归一化张量约定，保持无 ComfyUI 宿主依赖；
   入口统一校验参数，非法输入直接抛出 ``ValueError``，不静默回退。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from numbers import Integral

import torch
import torch.nn.functional as F

from .tensors import require_normalized_tensor


@dataclass(frozen=True)
class GeminiResolution:
    """单个 Gemini 3.1 Flash Image 固定输出尺寸条目。"""

    tier: str
    ratio: str
    width: int
    height: int

    @property
    def label(self) -> str:
        return f"[{self.tier}] {self.width}x{self.height} ({self.ratio})"


TIER_TARGET_PIXELS: dict[str, int] = {
    "0.5k": 512 * 512,
    "1k": 1024 * 1024,
    "2k": 2048 * 2048,
    "4k": 4096 * 4096,
}

ASPECT_RATIO_TOLERANCE = 0.02
DEFAULT_PRESET_SIZE = "auto (2k | 4k)"

# GR-02 有序 56 项尺寸表：按 0.5k -> 1k -> 2k -> 4k，每档按 8:1 -> 1:8 行序排列。
GEMINI_RESOLUTIONS: tuple[GeminiResolution, ...] = (
    # 0.5k (512)
    GeminiResolution("0.5k", "8:1", 1456, 176),
    GeminiResolution("0.5k", "4:1", 1024, 256),
    GeminiResolution("0.5k", "21:9", 784, 336),
    GeminiResolution("0.5k", "16:9", 688, 384),
    GeminiResolution("0.5k", "3:2", 632, 424),
    GeminiResolution("0.5k", "4:3", 600, 448),
    GeminiResolution("0.5k", "5:4", 576, 464),
    GeminiResolution("0.5k", "1:1", 512, 512),
    GeminiResolution("0.5k", "4:5", 464, 576),
    GeminiResolution("0.5k", "3:4", 448, 600),
    GeminiResolution("0.5k", "2:3", 424, 632),
    GeminiResolution("0.5k", "9:16", 384, 688),
    GeminiResolution("0.5k", "1:4", 256, 1024),
    GeminiResolution("0.5k", "1:8", 176, 1456),
    # 1k
    GeminiResolution("1k", "8:1", 2928, 352),
    GeminiResolution("1k", "4:1", 2064, 512),
    GeminiResolution("1k", "21:9", 1584, 672),
    GeminiResolution("1k", "16:9", 1376, 768),
    GeminiResolution("1k", "3:2", 1264, 848),
    GeminiResolution("1k", "4:3", 1200, 896),
    GeminiResolution("1k", "5:4", 1152, 928),
    GeminiResolution("1k", "1:1", 1024, 1024),
    GeminiResolution("1k", "4:5", 928, 1152),
    GeminiResolution("1k", "3:4", 896, 1200),
    GeminiResolution("1k", "2:3", 848, 1264),
    GeminiResolution("1k", "9:16", 768, 1376),
    GeminiResolution("1k", "1:4", 512, 2064),
    GeminiResolution("1k", "1:8", 352, 2928),
    # 2k
    GeminiResolution("2k", "8:1", 5856, 704),
    GeminiResolution("2k", "4:1", 4128, 1024),
    GeminiResolution("2k", "21:9", 3168, 1344),
    GeminiResolution("2k", "16:9", 2752, 1536),
    GeminiResolution("2k", "3:2", 2528, 1696),
    GeminiResolution("2k", "4:3", 2400, 1792),
    GeminiResolution("2k", "5:4", 2304, 1856),
    GeminiResolution("2k", "1:1", 2048, 2048),
    GeminiResolution("2k", "4:5", 1856, 2304),
    GeminiResolution("2k", "3:4", 1792, 2400),
    GeminiResolution("2k", "2:3", 1696, 2528),
    GeminiResolution("2k", "9:16", 1536, 2752),
    GeminiResolution("2k", "1:4", 1024, 4128),
    GeminiResolution("2k", "1:8", 704, 5856),
    # 4k
    GeminiResolution("4k", "8:1", 11712, 1408),
    GeminiResolution("4k", "4:1", 8256, 2048),
    GeminiResolution("4k", "21:9", 6336, 2688),
    GeminiResolution("4k", "16:9", 5504, 3072),
    GeminiResolution("4k", "3:2", 5056, 3392),
    GeminiResolution("4k", "4:3", 4800, 3584),
    GeminiResolution("4k", "5:4", 4608, 3712),
    GeminiResolution("4k", "1:1", 4096, 4096),
    GeminiResolution("4k", "4:5", 3712, 4608),
    GeminiResolution("4k", "3:4", 3584, 4800),
    GeminiResolution("4k", "2:3", 3392, 5056),
    GeminiResolution("4k", "9:16", 3072, 5504),
    GeminiResolution("4k", "1:4", 2048, 8256),
    GeminiResolution("4k", "1:8", 1408, 11712),
)

AUTO_PRESET_TIERS: dict[str, tuple[str, ...]] = {
    "auto (0.5k)": ("0.5k",),
    "auto (1k)": ("1k",),
    "auto (2k)": ("2k",),
    "auto (4k)": ("4k",),
    "auto (1k | 2k)": ("1k", "2k"),
    "auto (2k | 4k)": ("2k", "4k"),
}

AUTO_PRESET_OPTIONS: tuple[str, ...] = ("auto", *AUTO_PRESET_TIERS.keys())
_PRESETS_BY_LABEL: dict[str, GeminiResolution] = {entry.label: entry for entry in GEMINI_RESOLUTIONS}
PRESET_OPTIONS: tuple[str, ...] = AUTO_PRESET_OPTIONS + tuple(entry.label for entry in GEMINI_RESOLUTIONS)


# GA-05 按已匹配的比例查表。8K 仅供裁剪使用，不加入 Flash 尺寸适配的候选集。
GEMINI_CROP_SIZES = {
    (entry.tier.upper(), entry.ratio): (entry.width, entry.height)
    for entry in GEMINI_RESOLUTIONS if entry.tier != "0.5k"
}
GEMINI_CROP_SIZES.update({
    ("8K", "1:1"): (8192, 8192), ("8K", "21:9"): (12244, 5248),
    ("8K", "2:3"): (6656, 9984), ("8K", "3:2"): (9984, 6656),
    ("8K", "3:4"): (7008, 9344), ("8K", "4:3"): (9344, 7008),
    ("8K", "4:5"): (7268, 9088), ("8K", "5:4"): (9088, 7268),
    ("8K", "9:16"): (6120, 10880), ("8K", "16:9"): (10880, 6120),
    ("8K", "1:4"): (4096, 16384), ("8K", "4:1"): (16384, 4096),
    ("8K", "1:8"): (2816, 22528), ("8K", "8:1"): (22528, 2816),
})
GEMINI_CROP_RESOLUTIONS = tuple(dict.fromkeys(tier for tier, _ in GEMINI_CROP_SIZES))


def validate_gemini_mask_shape(mask_shape: torch.Size, image_shape: torch.Size) -> None:
    batch, height, width, _ = image_shape
    if mask_shape not in ((height, width), (1, height, width), (batch, height, width)):
        raise ValueError("遮罩宽高须与基准图相同，批量须为 1 或与基准图批量一致。")


def gemini_mask_region_size(mask: torch.Tensor, image_shape: torch.Size) -> tuple[int, int]:
    """返回整批遮罩正值并集的包围框宽高。全零遮罩使用原图尺寸。"""
    if isinstance(mask, torch.Tensor) and mask.is_nested:
        raise ValueError("遮罩须为稠密浮点张量。")
    require_normalized_tensor(mask, "遮罩", (2, 3))
    validate_gemini_mask_shape(mask.shape, image_shape)

    covered = mask > 0
    if covered.ndim == 3:
        covered = covered.any(dim=0)
    # 只取非空行列的索引，避免为大面积遮罩列出每个像素的坐标。
    rows, = covered.any(dim=1).nonzero(as_tuple=True)
    if rows.numel() == 0:
        return image_shape[2], image_shape[1]
    cols, = covered.any(dim=0).nonzero(as_tuple=True)
    return int(cols[-1] - cols[0]) + 1, int(rows[-1] - rows[0]) + 1


def _require_positive_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or int(value) < 1:
        raise ValueError(f"{label}必须是大于 0 的整数，实际为 {value!r}。")
    return int(value)


def _area_ratio(area_a: int, area_b: int) -> Fraction:
    # ln 单调递增，比较 max(A, B) / min(A, B) 与比较 |ln(A) - ln(B)| 严格等价且无浮点误差。
    return Fraction(max(area_a, area_b), min(area_a, area_b))


def _select_auto_tier(source_area: int) -> str:
    return min(
        TIER_TARGET_PIXELS,
        key=lambda tier: _area_ratio(source_area, TIER_TARGET_PIXELS[tier]),
    )


def _auto_candidates(preset_size: str, source_area: int) -> tuple[GeminiResolution, ...]:
    if preset_size == "auto":
        tiers: tuple[str, ...] = (_select_auto_tier(source_area),)
    elif preset_size in AUTO_PRESET_TIERS:
        tiers = AUTO_PRESET_TIERS[preset_size]
    else:
        raise ValueError(f"不支持的 preset_size：{preset_size!r}")
    return tuple(entry for entry in GEMINI_RESOLUTIONS if entry.tier in tiers)


def _match_resolution(
    source_width: int,
    source_height: int,
    candidates: Sequence[GeminiResolution],
) -> tuple[int, int]:
    source_ar = source_width / source_height
    source_area = source_width * source_height
    scored = [
        (abs(math.log(source_ar) - math.log(entry.width / entry.height)), entry)
        for entry in candidates
    ]
    min_ar_diff = min(ar_diff for ar_diff, _ in scored)
    within_tolerance = [
        entry for ar_diff, entry in scored if ar_diff <= min_ar_diff + ASPECT_RATIO_TOLERANCE
    ]
    winner = min(
        within_tolerance,
        key=lambda entry: _area_ratio(source_area, entry.width * entry.height),
    )
    return (winner.width, winner.height)


def _resolve_target_size_validated(preset_size: str, width: int, height: int) -> tuple[int, int]:
    fixed = _PRESETS_BY_LABEL.get(preset_size)
    if fixed is not None:
        return (fixed.width, fixed.height)
    candidates = _auto_candidates(preset_size, width * height)
    return _match_resolution(width, height, candidates)


def resolve_target_size(preset_size: str, source_width: int, source_height: int) -> tuple[int, int]:
    """解析固定预设或按 GR-03 自动匹配目标像素尺寸 `(width, height)`。"""
    if not isinstance(preset_size, str):
        raise ValueError(f"不支持的 preset_size：{preset_size!r}")
    width = _require_positive_int(source_width, "source_width")
    height = _require_positive_int(source_height, "source_height")
    return _resolve_target_size_validated(preset_size, width, height)


FIT_OPTIONS: tuple[str, ...] = ("crop", "pad", "stretch")
DEFAULT_FIT = "crop"
DEFAULT_PAD_COLOR = "1.0"
_HEX_DIGITS = frozenset("0123456789abcdef")

PadSpec = str | tuple[float, float, float]


def _parse_finite_channel(text: str) -> float:
    if not text or "_" in text:
        raise ValueError("invalid channel value")
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite channel value")
    return 0.0 if value == 0.0 else value


def parse_pad_color(pad_color: str) -> PadSpec:
    """解析 GR-05 补边颜色或特殊模式字符串，无法识别或数值越界时抛出 ``ValueError``。"""
    if not isinstance(pad_color, str):
        raise ValueError(f"不支持的 pad_color：{pad_color!r}")
    text = pad_color.strip()
    lower = text.lower()
    if lower in ("", "transparent"):
        return "transparent"
    if lower in ("edge", "average", "extend", "mirror"):
        return lower

    if lower.startswith("#"):
        hex_body = lower[1:]
        if len(hex_body) not in (3, 6) or any(ch not in _HEX_DIGITS for ch in hex_body):
            raise ValueError(f"不支持的 pad_color：{pad_color!r}")
        if len(hex_body) == 3:
            hex_body = "".join(ch * 2 for ch in hex_body)
        return (
            int(hex_body[0:2], 16) / 255.0,
            int(hex_body[2:4], 16) / 255.0,
            int(hex_body[4:6], 16) / 255.0,
        )

    if "," in text:
        parts = [part.strip() for part in text.split(",")]
        if len(parts) != 3:
            raise ValueError(f"不支持的 pad_color：{pad_color!r}")
        try:
            channels = [_parse_finite_channel(part) for part in parts]
        except ValueError as exc:
            raise ValueError(f"不支持的 pad_color：{pad_color!r}") from exc
        if any(ch < 0.0 or ch > 255.0 for ch in channels):
            raise ValueError(f"pad_color RGB 数值必须在 [0,255] 范围内：{pad_color!r}")
        if max(channels) <= 1.0:
            return (channels[0], channels[1], channels[2])
        return (channels[0] / 255.0, channels[1] / 255.0, channels[2] / 255.0)

    try:
        gray = _parse_finite_channel(text)
    except ValueError:
        gray = None
    if gray is not None:
        if 0.0 <= gray <= 1.0:
            return (gray, gray, gray)
        raise ValueError(f"pad_color 灰度值必须在 [0,1] 范围内：{pad_color!r}")

    from PIL import ImageColor

    if lower in ImageColor.colormap:
        rgb = ImageColor.getrgb(lower)
        return (rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)

    raise ValueError(f"不支持的 pad_color：{pad_color!r}")


@dataclass(frozen=True)
class ResizeGeometry:
    """主画布共用几何参数：源裁剪框、缩放内容尺寸与画布偏移。"""

    fit: str
    target_width: int
    target_height: int
    crop_left: int
    crop_top: int
    crop_width: int
    crop_height: int
    content_width: int
    content_height: int
    pad_left: int
    pad_top: int


def _compute_resize_geometry(
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
    fit: str,
) -> ResizeGeometry:
    if fit == "crop":
        target_aspect = Fraction(target_width, target_height)
        source_aspect = Fraction(source_width, source_height)
        if source_aspect > target_aspect:
            crop_width = max(1, round(source_height * target_aspect))
            crop_height = source_height
        else:
            crop_width = source_width
            crop_height = max(1, round(source_width / target_aspect))
        return ResizeGeometry(
            fit=fit,
            target_width=target_width,
            target_height=target_height,
            crop_left=(source_width - crop_width) // 2,
            crop_top=(source_height - crop_height) // 2,
            crop_width=crop_width,
            crop_height=crop_height,
            content_width=target_width,
            content_height=target_height,
            pad_left=0,
            pad_top=0,
        )
    if fit == "pad":
        scale = min(Fraction(target_width, source_width), Fraction(target_height, source_height))
        content_width = max(1, round(source_width * scale))
        content_height = max(1, round(source_height * scale))
        return ResizeGeometry(
            fit=fit,
            target_width=target_width,
            target_height=target_height,
            crop_left=0,
            crop_top=0,
            crop_width=source_width,
            crop_height=source_height,
            content_width=content_width,
            content_height=content_height,
            pad_left=(target_width - content_width) // 2,
            pad_top=(target_height - content_height) // 2,
        )
    return ResizeGeometry(
        fit=fit,
        target_width=target_width,
        target_height=target_height,
        crop_left=0,
        crop_top=0,
        crop_width=source_width,
        crop_height=source_height,
        content_width=target_width,
        content_height=target_height,
        pad_left=0,
        pad_top=0,
    )


def compute_resize_geometry(
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
    fit: str,
) -> ResizeGeometry:
    """计算图像与掩码共用的主画布裁剪、缩放与补边整数参数。"""
    if not isinstance(fit, str) or fit not in FIT_OPTIONS:
        raise ValueError(f"不支持的 fit：{fit!r}")
    src_w = _require_positive_int(source_width, "source_width")
    src_h = _require_positive_int(source_height, "source_height")
    dst_w = _require_positive_int(target_width, "target_width")
    dst_h = _require_positive_int(target_height, "target_height")
    return _compute_resize_geometry(src_w, src_h, dst_w, dst_h, fit)


def _validate_media_inputs(
    image: torch.Tensor | None,
    mask: torch.Tensor | None,
) -> tuple[int, int, int]:
    if image is not None:
        require_normalized_tensor(image, "图像", (4,))
        if image.shape[3] not in (3, 4):
            raise ValueError(f"图像通道数必须为 3（RGB）或 4（RGBA），实际为 {image.shape[3]}。")
        img_b, img_h, img_w = image.shape[:3]
        if mask is not None:
            require_normalized_tensor(mask, "掩码", (3,))
            msk_b, msk_h, msk_w = mask.shape
            if (img_b, img_h, img_w) != (msk_b, msk_h, msk_w):
                raise ValueError(
                    f"图像与掩码维度不一致：image={img_b}x{img_w}x{img_h}，mask={msk_b}x{msk_w}x{msk_h}。"
                )
        return (img_b, img_h, img_w)
    if mask is not None:
        require_normalized_tensor(mask, "掩码", (3,))
        return tuple(mask.shape)
    raise ValueError("必须至少提供图像或掩码之一。")


def _crop_region(tensor: torch.Tensor, geometry: ResizeGeometry) -> torch.Tensor:
    if geometry.crop_width == tensor.shape[2] and geometry.crop_height == tensor.shape[1]:
        return tensor
    return tensor[
        :,
        geometry.crop_top : geometry.crop_top + geometry.crop_height,
        geometry.crop_left : geometry.crop_left + geometry.crop_width,
    ]


def _place_mask_on_canvas(content: torch.Tensor, geometry: ResizeGeometry) -> torch.Tensor:
    if geometry.content_width == geometry.target_width and geometry.content_height == geometry.target_height:
        return content
    canvas = torch.zeros(
        (content.shape[0], geometry.target_height, geometry.target_width),
        dtype=torch.float32,
        device=content.device,
    )
    canvas[
        :,
        geometry.pad_top : geometry.pad_top + geometry.content_height,
        geometry.pad_left : geometry.pad_left + geometry.content_width,
    ] = content
    return canvas


def _resize_image_bicubic(image: torch.Tensor, target_height: int, target_width: int) -> torch.Tensor:
    nchw = image.to(dtype=torch.float32).permute(0, 3, 1, 2)
    resized = F.interpolate(
        nchw,
        size=(target_height, target_width),
        mode="bicubic",
        align_corners=False,
    ).permute(0, 2, 3, 1)
    return torch.clamp(resized, 0.0, 1.0)


def _resize_mask_nearest(mask: torch.Tensor, target_height: int, target_width: int) -> torch.Tensor:
    def center_indices(source: int, target: int) -> torch.Tensor:
        # 直接求像素中心所在的源区间，避免浮点比例在边界选错相邻像素。
        i = torch.arange(target, device=mask.device)
        return ((2 * i + 1) * source) // (2 * target)

    rows = center_indices(mask.shape[1], target_height)
    cols = center_indices(mask.shape[2], target_width)
    return mask.float()[:, rows[:, None], cols]


def _mirror_indices(length: int, pad_before: int, pad_after: int, device: torch.device) -> torch.Tensor:
    if length == 1:
        return torch.zeros(pad_before + 1 + pad_after, dtype=torch.long, device=device)
    coords = torch.arange(-pad_before, length + pad_after, dtype=torch.long, device=device)
    period = 2 * (length - 1)
    mod = torch.remainder(coords, period)
    return torch.where(mod < length, mod, period - mod)


def _pad_mirror(
    content: torch.Tensor,
    pad_top: int,
    pad_bottom: int,
    pad_left: int,
    pad_right: int,
) -> torch.Tensor:
    result = content
    if pad_top > 0 or pad_bottom > 0:
        row_idx = _mirror_indices(result.shape[1], pad_top, pad_bottom, result.device)
        result = result.index_select(1, row_idx)
    if pad_left > 0 or pad_right > 0:
        col_idx = _mirror_indices(result.shape[2], pad_left, pad_right, result.device)
        result = result.index_select(2, col_idx)
    return result


def _pad_image_content(
    content: torch.Tensor,
    geometry: ResizeGeometry,
    pad_spec: PadSpec,
) -> torch.Tensor:
    if pad_spec == "transparent" and content.shape[3] == 3:
        alpha = torch.ones(
            (content.shape[0], content.shape[1], content.shape[2], 1),
            dtype=torch.float32,
            device=content.device,
        )
        content = torch.cat((content, alpha), dim=3)

    pad_top = geometry.pad_top
    pad_bottom = geometry.target_height - geometry.pad_top - geometry.content_height
    pad_left = geometry.pad_left
    pad_right = geometry.target_width - geometry.pad_left - geometry.content_width
    if pad_top == 0 and pad_bottom == 0 and pad_left == 0 and pad_right == 0:
        return content

    if pad_spec == "extend":
        nchw = content.permute(0, 3, 1, 2)
        return F.pad(nchw, (pad_left, pad_right, pad_top, pad_bottom), mode="replicate").permute(0, 2, 3, 1)
    if pad_spec == "mirror":
        return _pad_mirror(content, pad_top, pad_bottom, pad_left, pad_right)

    batch, content_h, content_w, channels = content.shape
    target_h, target_w = geometry.target_height, geometry.target_width
    if pad_spec == "average":
        avg = content.mean(dim=(1, 2), keepdim=True)
        canvas = avg.expand(batch, target_h, target_w, channels).clone()
    elif pad_spec == "edge":
        canvas = torch.zeros((batch, target_h, target_w, channels), dtype=torch.float32, device=content.device)
        if pad_top > 0:
            canvas[:, :pad_top, :, :] = content[:, 0, :, :].mean(dim=1).view(batch, 1, 1, channels)
        if pad_bottom > 0:
            canvas[:, pad_top + content_h :, :, :] = content[:, -1, :, :].mean(dim=1).view(batch, 1, 1, channels)
        if pad_left > 0:
            canvas[:, :, :pad_left, :] = content[:, :, 0, :].mean(dim=1).view(batch, 1, 1, channels)
        if pad_right > 0:
            canvas[:, :, pad_left + content_w :, :] = content[:, :, -1, :].mean(dim=1).view(batch, 1, 1, channels)
    else:
        fill = (0.0, 0.0, 0.0, 0.0) if pad_spec == "transparent" else (
            (*pad_spec, 1.0) if channels == 4 else pad_spec
        )
        canvas = torch.empty((batch, target_h, target_w, channels), dtype=torch.float32, device=content.device)
        canvas[:] = torch.tensor(fill, dtype=torch.float32, device=content.device)

    canvas[:, pad_top : pad_top + content_h, pad_left : pad_left + content_w, :] = content
    return canvas


def _transform_image(image: torch.Tensor, geometry: ResizeGeometry, pad_spec: PadSpec | None) -> torch.Tensor:
    region = _crop_region(image, geometry)
    content = _resize_image_bicubic(region, geometry.content_height, geometry.content_width)
    if geometry.fit == "pad":
        if pad_spec is None:
            raise ValueError("pad 模式必须提供有效补边颜色。")
        return _pad_image_content(content, geometry, pad_spec)
    return content


def _transform_mask(mask: torch.Tensor, geometry: ResizeGeometry) -> torch.Tensor:
    region = _crop_region(mask, geometry)
    content = _resize_mask_nearest(region, geometry.content_height, geometry.content_width)
    return _place_mask_on_canvas(content, geometry)


def _build_paired_image(
    batch: int,
    geometry: ResizeGeometry,
    pad_spec: PadSpec,
    device: torch.device,
) -> torch.Tensor:
    rgb = (1.0, 1.0, 1.0) if isinstance(pad_spec, str) else pad_spec
    canvas = torch.empty(
        (batch, geometry.target_height, geometry.target_width, 3),
        dtype=torch.float32,
        device=device,
    )
    canvas[:] = torch.tensor(rgb, dtype=torch.float32, device=device)
    return canvas


def _build_paired_mask(batch: int, geometry: ResizeGeometry, device: torch.device) -> torch.Tensor:
    if geometry.content_width == geometry.target_width and geometry.content_height == geometry.target_height:
        return torch.ones(
            (batch, geometry.target_height, geometry.target_width),
            dtype=torch.float32,
            device=device,
        )
    mask = torch.zeros(
        (batch, geometry.target_height, geometry.target_width),
        dtype=torch.float32,
        device=device,
    )
    mask[
        :,
        geometry.pad_top : geometry.pad_top + geometry.content_height,
        geometry.pad_left : geometry.pad_left + geometry.content_width,
    ] = 1.0
    return mask


def _compute_native_size(
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
    fit: str,
) -> tuple[int, int]:
    if fit == "crop":
        if source_width * target_height > target_width * source_height:
            ref_width = max(1, (source_height * target_width) // target_height)
            ref_height = source_height
        else:
            ref_width = source_width
            ref_height = max(1, (source_width * target_height) // target_width)
    elif fit == "pad":
        if source_width * target_height > target_width * source_height:
            ref_width = source_width
            ref_height = max(1, (source_width * target_height + target_width - 1) // target_width)
        else:
            ref_width = max(1, (source_height * target_width + target_height - 1) // target_height)
            ref_height = source_height
    else:
        ref_width = max(1, round(math.sqrt((source_width * source_height * target_width) / target_height)))
        ref_height = max(1, round(math.sqrt((source_width * source_height * target_height) / target_width)))

    ref_area = ref_width * ref_height
    divisor = math.gcd(target_width, target_height)
    ratio_w = target_width // divisor
    ratio_h = target_height // divisor
    scale = max(1, round(math.sqrt(ref_area / (ratio_w * ratio_h))))
    return (ratio_w * scale, ratio_h * scale)


def compute_native_size(
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
    fit: str,
) -> tuple[int, int]:
    """按 GR-06 保持主画布实际整数比例计算源尺度副本尺寸 ``(width, height)``。"""
    if not isinstance(fit, str) or fit not in FIT_OPTIONS:
        raise ValueError(f"不支持的 fit：{fit!r}")
    src_w = _require_positive_int(source_width, "source_width")
    src_h = _require_positive_int(source_height, "source_height")
    dst_w = _require_positive_int(target_width, "target_width")
    dst_h = _require_positive_int(target_height, "target_height")
    return _compute_native_size(src_w, src_h, dst_w, dst_h, fit)


def resize_image_for_gemini(
    preset_size: str = DEFAULT_PRESET_SIZE,
    fit: str = DEFAULT_FIT,
    pad_color: str = DEFAULT_PAD_COLOR,
    image: torch.Tensor | None = None,
    mask: torch.Tensor | None = None,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """计算 Gemini 主画布图像/掩码及其源尺度同构图副本，返回 ``(image, mask, native_image, native_mask)``。"""
    if not isinstance(preset_size, str):
        raise ValueError(f"不支持的 preset_size：{preset_size!r}")
    if not isinstance(fit, str) or fit not in FIT_OPTIONS:
        raise ValueError(f"不支持的 fit：{fit!r}")

    batch, source_height, source_width = _validate_media_inputs(image, mask)
    target_width, target_height = _resolve_target_size_validated(preset_size, source_width, source_height)
    pad_spec = parse_pad_color(pad_color) if (image is None or fit == "pad") else None
    geometry = _compute_resize_geometry(source_width, source_height, target_width, target_height, fit)

    out_image = (
        _transform_image(image, geometry, pad_spec)
        if image is not None
        else _build_paired_image(batch, geometry, pad_spec, mask.device)
    )
    out_mask = (
        _transform_mask(mask, geometry)
        if mask is not None
        else _build_paired_mask(batch, geometry, image.device)
    )

    native_width, native_height = _compute_native_size(
        source_width, source_height, target_width, target_height, fit
    )
    native_image = _resize_image_bicubic(out_image, native_height, native_width)
    native_mask = _resize_mask_nearest(out_mask, native_height, native_width)
    return (out_image, out_mask, native_image, native_mask)
