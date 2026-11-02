import logging

import cv2
import numpy as np
from comfy_api.latest import io

from ...core.tensors import first_image_uint8_rgb, uint8_rgb_to_image
from ...core.validation import validate_parameters

logger = logging.getLogger(__name__)


class AlignImagesByFeatures(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_AlignImagesByFeatures",
            display_name="特征匹配对齐",
            category="MediaToolkit/图像",
            description="用 ORB/SIFT 特征将 A 对齐到 B，成功时输出尺寸与 B 一致。仅处理首帧，内部 8 位 RGB；特征不足或变换失败时返回量化后的 A，保留 A 尺寸。名称体现实际特征匹配算法。",
            inputs=[
                io.Image.Input("image_a", tooltip="待配准图像 A 首帧，内部转 8 位 RGB。", display_name="图像A"),
                io.Image.Input("image_b", tooltip="参考图像 B 首帧，成功配准时决定输出尺寸。", display_name="图像B"),
                io.Combo.Input(
                    "feature_type",
                    options=["ORB", "SIFT"],
                    tooltip="ORB=二进制特征及汉明距离；SIFT=尺度特征及 L2 距离。",
                    default="ORB",
                    display_name="特征类型",
                ),
                io.Combo.Input(
                    "motion_type",
                    options=["homography", "affine"],
                    tooltip="homography=单应透视变换；affine=二维仿射变换。",
                    default="homography",
                    display_name="变换类型",
                ),
                io.Int.Input(
                    "max_features",
                    default=10000,
                    min=500,
                    max=50000,
                    step=500,
                    tooltip="检测特征点数量上限，500～50000。",
                    display_name="最大特征数",
                ),
                io.Float.Input(
                    "ransac_reproj",
                    default=5.0,
                    min=1.0,
                    max=20.0,
                    step=0.5,
                    tooltip="RANSAC 重投影容差，像素，1～20。",
                    display_name="重投影容差",
                ),
                io.Float.Input(
                    "ratio_threshold",
                    default=0.75,
                    min=0.5,
                    max=0.95,
                    step=0.05,
                    tooltip="最近邻与次近邻距离比上限，越小筛选越严格，范围 0.5～0.95。",
                    display_name="最近邻比例阈值",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="aligned_image",
                    display_name="对齐图像",
                    tooltip="对齐后的 RGB 图像，失败时为原 A 的 8 位量化结果，CPU float32 [1,H,W,3]。",
                )
            ],
        )

    @classmethod
    def execute(
        cls,
        image_a,
        image_b,
        feature_type="ORB",
        motion_type="homography",
        max_features=10000,
        ransac_reproj=5.0,
        ratio_threshold=0.75,
    ):
        validate_parameters(cls, locals())
        img_a = first_image_uint8_rgb(image_a)
        img_b = first_image_uint8_rgb(image_b)
        h_a, w_a = img_a.shape[:2]
        h_b, w_b = img_b.shape[:2]
        gray_a = cv2.cvtColor(img_a, cv2.COLOR_RGB2GRAY)
        gray_b = cv2.cvtColor(img_b, cv2.COLOR_RGB2GRAY)
        if feature_type == "SIFT":
            detector = cv2.SIFT_create(nfeatures=max_features)
            norm_type = cv2.NORM_L2
        else:
            detector = cv2.ORB_create(nfeatures=max_features)
            norm_type = cv2.NORM_HAMMING
        kp_a, des_a = detector.detectAndCompute(gray_a, None)
        kp_b, des_b = detector.detectAndCompute(gray_b, None)
        logger.debug(f"特征对齐： {feature_type} 特征点: A={len(kp_a)}, B={len(kp_b)}")
        if des_a is None or des_b is None or len(kp_a) < 10 or (len(kp_b) < 10):
            logger.debug("特征对齐： 特征点不足，返回原图A")
            return io.NodeOutput(uint8_rgb_to_image(img_a))
        bf = cv2.BFMatcher(norm_type, crossCheck=False)
        matches = bf.knnMatch(des_a, des_b, k=2)
        good = []
        for m_n in matches:
            if len(m_n) == 2:
                m, n = m_n
                if m.distance < ratio_threshold * n.distance:
                    good.append(m)
        logger.debug(f"特征对齐： 匹配: 初始={len(matches)}, 好匹配={len(good)}")
        if len(good) < 4:
            logger.debug("特征对齐： 好匹配不足4个，返回原图A")
            return io.NodeOutput(uint8_rgb_to_image(img_a))
        pts_a = np.float32([kp_a[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
        pts_b = np.float32([kp_b[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
        if motion_type == "homography":
            M, mask = cv2.findHomography(pts_a, pts_b, cv2.RANSAC, ransac_reproj)
        else:
            M, mask = cv2.estimateAffine2D(pts_a, pts_b, method=cv2.RANSAC, ransacReprojThreshold=ransac_reproj)
        inliers = mask.sum() if mask is not None else 0
        logger.debug(f"特征对齐： RANSAC 内点: {inliers}/{len(good)}")
        if M is None or inliers < 4:
            logger.debug("特征对齐： 变换矩阵计算失败，返回原图A")
            return io.NodeOutput(uint8_rgb_to_image(img_a))
        if motion_type == "homography":
            logger.debug(f"特征对齐： 单应性矩阵:\n  {M[0]}\n  {M[1]}\n  {M[2]}")
        else:
            logger.debug(f"特征对齐： 仿射矩阵:\n  {M[0]}\n  {M[1]}")
        try:
            if motion_type == "homography":
                aligned_a = cv2.warpPerspective(
                    img_a, M, (w_b, h_b), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
                )
            else:
                aligned_a = cv2.warpAffine(
                    img_a, M, (w_b, h_b), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
                )
        except cv2.error as e:
            logger.debug(f"特征对齐： 变换失败: {e}，返回原图A")
            return io.NodeOutput(uint8_rgb_to_image(img_a))
        gray_aligned = cv2.cvtColor(aligned_a, cv2.COLOR_RGB2GRAY)
        diff = np.abs(gray_aligned.astype(float) - gray_b.astype(float)).mean()
        logger.debug(f"特征对齐： 对齐后平均像素差异: {diff:.2f}")
        return io.NodeOutput(uint8_rgb_to_image(aligned_a))
