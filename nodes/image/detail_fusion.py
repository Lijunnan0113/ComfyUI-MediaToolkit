import logging

import cv2
import numpy as np
from comfy_api.latest import io

from ...core.tensors import first_image_uint8_rgb, float32_to_mask, uint8_rgb_to_image
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class FuseImageDetails(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_FuseImageDetails",
            display_name="金字塔图像融合",
            category="MediaToolkit/图像",
            description="将参考图与目标图的拉普拉斯金字塔各层按掩码融合，包含最低频层。仅处理首帧，内部使用 8 位 RGB 量化；参考图尺寸调整为目标尺寸。依次返回 CPU float32 RGB 图像和融合掩码。",
            inputs=[
                io.Image.Input(
                    "reference",
                    tooltip="参考图首帧，量化为 8 位 RGB，尺寸不同时线性缩放到目标图。",
                    display_name="参考图像",
                ),
                io.Image.Input(
                    "target", tooltip="目标图首帧，量化为 8 位 RGB，决定输出尺寸。", display_name="目标图像"
                ),
                io.Float.Input(
                    "blend_strength",
                    default=0.8,
                    min=0.0,
                    max=2.0,
                    step=0.05,
                    tooltip="各金字塔层参考权重倍率，0=目标，1=参考，1～2 允许外推后裁剪，范围 0～2。",
                    display_name="融合强度",
                ),
                io.Int.Input(
                    "pyramid_levels",
                    default=4,
                    min=1,
                    max=8,
                    step=1,
                    tooltip="请求金字塔层数，1～8；小图自动限制到可用层数，至少 1 层。",
                    display_name="金字塔层数",
                ),
                io.Combo.Input(
                    "mask_source",
                    options=["auto_white_bg", "full_image", "from_input"],
                    tooltip="auto_white_bg=从参考图白底提取主体，主体占比超过 95% 时改用全图；full_image=全图；from_input=外接掩码，未连接时全图。",
                    default="auto_white_bg",
                    display_name="掩码来源",
                ),
                io.Float.Input(
                    "mask_threshold",
                    default=240.0,
                    min=100.0,
                    max=254.0,
                    step=1.0,
                    tooltip="白底灰度阈值，8 位灰度单位，100～254；小于等于阈值为主体。",
                    display_name="白底阈值",
                ),
                io.Int.Input(
                    "mask_feather",
                    default=15,
                    min=0,
                    max=50,
                    step=1,
                    tooltip="自动白底掩码高斯羽化半径，像素，0=不羽化，范围 0～50。",
                    display_name="掩码羽化半径",
                ),
                io.Mask.Input(
                    "mask",
                    tooltip="外接融合掩码，仅 from_input 使用；取首张，尺寸不同线性缩放，最大值超过 1 时按 255 归一化。",
                    optional=True,
                    display_name="掩码",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="fused_image",
                    display_name="融合图像",
                    tooltip="融合 RGB 图像，CPU float32 [1,H,W,3]，保留 8 位量化。",
                ),
                io.Mask.Output(
                    id="detail_mask",
                    display_name="融合掩码",
                    tooltip="融合权重掩码，1=参考，0=目标，CPU float32 [1,H,W]。",
                ),
            ],
        )

    @classmethod
    def _input_mask_to_cv(cls, mask_tensor, h, w):
        if mask_tensor is None:
            return None
        if hasattr(mask_tensor, "cpu"):
            mask_tensor = mask_tensor.cpu()
        arr = mask_tensor.numpy()
        while len(arr.shape) > 2:
            arr = arr[0]
        if arr.dtype != np.float32:
            arr = arr.astype(np.float32)
        if arr.max() > 1.0:
            arr = arr / 255.0
        if arr.shape[0] != h or arr.shape[1] != w:
            arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_LINEAR)
        return arr

    @classmethod
    def _extract_white_bg_mask(cls, img, threshold, feather):
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        _, binary = cv2.threshold(gray, int(threshold), 255, cv2.THRESH_BINARY_INV)
        mask = binary.astype(np.float32) / 255.0
        kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_close)
        kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_open)
        if feather > 0:
            ksize = feather * 2 + 1
            mask = cv2.GaussianBlur(mask, (ksize, ksize), 0)
        return mask

    @classmethod
    def _build_gaussian_pyramid(cls, img, levels):
        gp = [img]
        for _ in range(1, levels):
            img = cv2.pyrDown(img)
            gp.append(img)
        return gp

    @classmethod
    def _build_laplacian_pyramid(cls, img, levels):
        gp = cls._build_gaussian_pyramid(img, levels)
        lp = []
        for i in range(levels - 1):
            up = cv2.pyrUp(gp[i + 1], dstsize=(gp[i].shape[1], gp[i].shape[0]))
            lap = gp[i].astype(np.float32) - up.astype(np.float32)
            lp.append(lap)
        lp.append(gp[-1].astype(np.float32))
        return lp

    @classmethod
    def _reconstruct_from_laplacian(cls, lp):
        img = lp[-1]
        for i in range(len(lp) - 2, -1, -1):
            img = cv2.pyrUp(img, dstsize=(lp[i].shape[1], lp[i].shape[0]))
            img = img + lp[i]
        return img

    @classmethod
    def execute(
        cls,
        reference,
        target,
        blend_strength=0.8,
        pyramid_levels=4,
        mask_source="auto_white_bg",
        mask_threshold=240.0,
        mask_feather=15,
        mask=None,
    ):
        validate_parameters(cls, locals())
        ref = first_image_uint8_rgb(reference)
        tgt = first_image_uint8_rgb(target)
        h_t, w_t = tgt.shape[:2]
        h_r, w_r = ref.shape[:2]
        if (h_r, w_r) != (h_t, w_t):
            logger.debug(f"金字塔融合： 参考图 {w_r}x{h_r} → 目标图 {w_t}x{h_t}，自动 resize")
            ref = cv2.resize(ref, (w_t, h_t), interpolation=cv2.INTER_LINEAR)
        if mask_source == "from_input":
            if mask is not None:
                mask_cv = cls._input_mask_to_cv(mask, h_t, w_t)
                logger.debug(f"金字塔融合： 使用外部输入掩码，物体占比 {mask_cv.mean():.2%}")
            else:
                logger.debug("金字塔融合： 未提供外部掩码，回退到全图融合")
                mask_cv = np.ones((h_t, w_t), dtype=np.float32)
        elif mask_source == "auto_white_bg":
            mask_cv = cls._extract_white_bg_mask(ref, mask_threshold, mask_feather)
            obj_ratio = mask_cv.mean()
            logger.debug(f"金字塔融合： 白底自动掩码，物体占比 {obj_ratio:.2%}")
            if obj_ratio > 0.95:
                logger.debug("金字塔融合： 参考图可能不是白底图（物体占比 > 95%），切换为全图融合")
                mask_cv = np.ones((h_t, w_t), dtype=np.float32)
        else:
            mask_cv = np.ones((h_t, w_t), dtype=np.float32)
            logger.debug("金字塔融合： 全图融合模式")
        if mask_cv.mean() < 0.01:
            logger.debug("金字塔融合： 掩码几乎为空，返回目标原图")
            return io.NodeOutput(uint8_rgb_to_image(tgt), float32_to_mask(mask_cv))
        ref_f = ref.astype(np.float32)
        tgt_f = tgt.astype(np.float32)
        min_dim = min(h_t, w_t)
        max_levels = int(np.log2(min_dim)) - 1
        levels = min(pyramid_levels, max_levels)
        levels = max(levels, 1)
        logger.debug(f"金字塔融合： 金字塔层数: {levels}")
        lp_ref = cls._build_laplacian_pyramid(ref_f, levels)
        lp_tgt = cls._build_laplacian_pyramid(tgt_f, levels)
        gp_mask = cls._build_gaussian_pyramid(mask_cv, levels)
        lp_fused = []
        for i in range(levels):
            cur_mask = gp_mask[i]
            if cur_mask.ndim == 2:
                cur_mask_3c = cur_mask[:, :, np.newaxis]
            else:
                cur_mask_3c = cur_mask
            cur_mask_3c = np.repeat(cur_mask_3c, 3, axis=2)
            w = cur_mask_3c * blend_strength
            fused_layer = lp_tgt[i] * (1.0 - w) + lp_ref[i] * w
            lp_fused.append(fused_layer)
        result_f = cls._reconstruct_from_laplacian(lp_fused)
        result_f = np.clip(result_f, 0, 255)
        result = result_f.astype(np.uint8)
        diff_before = np.abs(tgt_f - ref_f).mean()
        diff_after = np.abs(result_f - tgt_f).mean()
        logger.debug(f"金字塔融合： 目标与参考平均差异: {diff_before:.2f}")
        logger.debug(f"金字塔融合： 融合后像素变化量: {diff_after:.2f}")
        return io.NodeOutput(uint8_rgb_to_image(result), float32_to_mask(mask_cv))
