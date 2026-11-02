import logging

import cv2
import numpy as np
import torch
from comfy_api.latest import io

from ...core.tensors import first_image_uint8_rgb, uint8_rgb_to_image
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class StackImageFocus(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_StackImageFocus",
            display_name="景深堆栈",
            category="MediaToolkit/图像",
            description="通过拉普拉斯清晰度比较融合两幅焦点不同的图像。仅处理各输入首帧，内部 8 位 RGB；B 自动缩放到 A。依次输出融合图、A 的融合权重和焦点可视化，均为 CPU float32。",
            inputs=[
                io.Image.Input("image_a", tooltip="图像 A 首帧，8 位 RGB 量化，决定输出尺寸。", display_name="图像A"),
                io.Image.Input(
                    "image_b", tooltip="图像 B 首帧，8 位 RGB 量化，不同尺寸缩放到 A。", display_name="图像B"
                ),
                io.Combo.Input(
                    "alignment",
                    options=["none", "ecc", "feature"],
                    tooltip="none=不配准；ecc=ECC 仿射配准；feature=ORB 特征单应配准；配准不足时保留缩放后的 B。",
                    default="none",
                    display_name="配准方式",
                ),
                io.Int.Input(
                    "kernel_size",
                    default=3,
                    min=3,
                    max=15,
                    step=2,
                    tooltip="拉普拉斯核大小，奇数像素 3～15。",
                    display_name="核大小",
                ),
                io.Float.Input(
                    "threshold",
                    default=0.5,
                    min=0.0,
                    max=1.0,
                    step=0.05,
                    tooltip="清晰度差异响应倍率，0=固定均分权重，1=更强选择，范围 0～1。",
                    display_name="阈值",
                ),
                io.Int.Input(
                    "smooth_radius",
                    default=3,
                    min=1,
                    max=10,
                    tooltip="清晰度权重高斯平滑半径，像素，1～10。",
                    display_name="平滑半径",
                ),
                io.Int.Input(
                    "blend_iterations",
                    default=3,
                    min=1,
                    max=6,
                    tooltip="金字塔下采样次数，1～6，包含最低频融合。",
                    display_name="金字塔下采样次数",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="fused_image", display_name="融合图像", tooltip="景深融合 RGB 图像，CPU float32 [1,H,W,3]。"
                ),
                io.Mask.Output(
                    id="focus_mask",
                    display_name="焦点权重",
                    tooltip="图像 A 的融合权重，1=A，0=B，CPU float32 [1,H,W]。",
                ),
                io.Image.Output(
                    id="focus_map",
                    display_name="焦点预览",
                    tooltip="基于 A 的焦点权重可视化，绿色偏向 A、蓝色偏向 B，CPU float32 RGB。",
                ),
            ],
        )

    @classmethod
    def _sharpness_map(cls, img_gray, kernel_size):
        lap = cv2.Laplacian(img_gray, cv2.CV_32F, ksize=kernel_size)
        return np.abs(lap)

    @classmethod
    def _gaussian_pyramid(cls, img, levels):
        pyramid = [img]
        for _ in range(levels):
            img = cv2.pyrDown(img)
            pyramid.append(img)
        return pyramid

    @classmethod
    def _laplacian_pyramid(cls, img, levels):
        pyramid = []
        current = img
        for _ in range(levels):
            down = cv2.pyrDown(current)
            up = cv2.pyrUp(down, dstsize=(current.shape[1], current.shape[0]))
            lap = cv2.subtract(current, up)
            pyramid.append(lap)
            current = down
        pyramid.append(current)
        return pyramid

    @classmethod
    def _reconstruct_from_pyramids(cls, lap_pyr_a, lap_pyr_b, mask_pyr):
        fused_pyr = []
        for la, lb, mask in zip(lap_pyr_a, lap_pyr_b, mask_pyr):
            mask_3ch = np.stack([mask] * 3, axis=-1)
            fused = la * mask_3ch + lb * (1.0 - mask_3ch)
            fused_pyr.append(fused)
        result = fused_pyr[-1]
        for level in range(len(fused_pyr) - 2, -1, -1):
            result = cv2.pyrUp(result, dstsize=(fused_pyr[level].shape[1], fused_pyr[level].shape[0]))
            result = cv2.add(result, fused_pyr[level])
        return result

    @classmethod
    def _align_ecc(cls, img_a, img_b):
        gray_a = cv2.cvtColor(img_a, cv2.COLOR_RGB2GRAY)
        gray_b = cv2.cvtColor(img_b, cv2.COLOR_RGB2GRAY)
        h, w = gray_a.shape
        warp_matrix = np.eye(2, 3, dtype=np.float32)
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 50, 1e-05)
        try:
            _, warp_matrix = cv2.findTransformECC(gray_a, gray_b, warp_matrix, cv2.MOTION_AFFINE, criteria, None, 5)
            aligned_b = cv2.warpAffine(
                img_b,
                warp_matrix,
                (w, h),
                flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
                borderMode=cv2.BORDER_REPLICATE,
            )
            return aligned_b
        except cv2.error:
            return img_b

    @classmethod
    def _align_feature(cls, img_a, img_b):
        gray_a = cv2.cvtColor(img_a, cv2.COLOR_RGB2GRAY)
        gray_b = cv2.cvtColor(img_b, cv2.COLOR_RGB2GRAY)
        h, w = gray_a.shape
        orb = cv2.ORB_create(nfeatures=5000)
        kp_a, des_a = orb.detectAndCompute(gray_a, None)
        kp_b, des_b = orb.detectAndCompute(gray_b, None)
        if des_a is None or des_b is None or len(kp_a) < 10 or (len(kp_b) < 10):
            return img_b
        bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        matches = bf.match(des_a, des_b)
        if len(matches) < 10:
            return img_b
        matches = sorted(matches, key=lambda x: x.distance)[: int(len(matches) * 0.3)]
        if len(matches) < 4:
            logger.debug("筛选后匹配点不足 4 个，保留图像 B。")
            return img_b
        pts_a = np.float32([kp_a[m.queryIdx].pt for m in matches]).reshape(-1, 1, 2)
        pts_b = np.float32([kp_b[m.trainIdx].pt for m in matches]).reshape(-1, 1, 2)
        matrix, _ = cv2.findHomography(pts_b, pts_a, cv2.RANSAC, 3.0)
        if matrix is None:
            return img_b
        aligned_b = cv2.warpPerspective(img_b, matrix, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return aligned_b

    @classmethod
    def execute(
        cls, image_a, image_b, alignment="none", kernel_size=3, threshold=0.5, smooth_radius=3, blend_iterations=3
    ):
        validate_parameters(cls, locals())
        if kernel_size % 2 == 0:
            raise ValueError("拉普拉斯 kernel_size 必须为奇数。")
        img_a = first_image_uint8_rgb(image_a)
        img_b = first_image_uint8_rgb(image_b)
        if img_a.shape != img_b.shape:
            img_b = cv2.resize(img_b, (img_a.shape[1], img_a.shape[0]), interpolation=cv2.INTER_AREA)
        if alignment == "ecc":
            img_b = cls._align_ecc(img_a, img_b)
        elif alignment == "feature":
            img_b = cls._align_feature(img_a, img_b)
        gray_a = cv2.cvtColor(img_a, cv2.COLOR_RGB2GRAY)
        gray_b = cv2.cvtColor(img_b, cv2.COLOR_RGB2GRAY)
        sharp_a = cls._sharpness_map(gray_a, kernel_size)
        sharp_b = cls._sharpness_map(gray_b, kernel_size)
        sharp_a_blur = cv2.GaussianBlur(sharp_a, (smooth_radius * 2 + 1, smooth_radius * 2 + 1), 0)
        sharp_b_blur = cv2.GaussianBlur(sharp_b, (smooth_radius * 2 + 1, smooth_radius * 2 + 1), 0)
        weight_a = sharp_a_blur - sharp_b_blur
        t = np.arctan(weight_a * threshold * 5) / np.pi + 0.5
        t = np.clip(t, 0.0, 1.0)
        mask_single = t.astype(np.float32)
        levels = blend_iterations
        pyr_a = cls._laplacian_pyramid(img_a.astype(np.float32), levels)
        pyr_b = cls._laplacian_pyramid(img_b.astype(np.float32), levels)
        mask_pyr = cls._gaussian_pyramid(mask_single, levels)
        fused = cls._reconstruct_from_pyramids(pyr_a, pyr_b, mask_pyr)
        fused = np.clip(fused, 0, 255).astype(np.uint8)
        mask_tensor = torch.from_numpy(mask_single).unsqueeze(0).float()
        focus_map = np.zeros((img_a.shape[0], img_a.shape[1], 3), dtype=np.uint8)
        focus_map[:, :, 1] = (mask_single * 255 * 0.6).astype(np.uint8)
        focus_map[:, :, 2] = ((1.0 - mask_single) * 255 * 0.6).astype(np.uint8)
        focus_map_overlay = cv2.addWeighted(img_a, 0.5, focus_map, 0.5, 0)
        return io.NodeOutput(uint8_rgb_to_image(fused), mask_tensor, uint8_rgb_to_image(focus_map_overlay))
