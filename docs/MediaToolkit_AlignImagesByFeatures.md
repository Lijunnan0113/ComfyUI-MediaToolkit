# 特征匹配对齐

`MediaToolkit_AlignImagesByFeatures` · MediaToolkit/图像

用 ORB/SIFT 特征将 A 对齐到 B，成功时输出尺寸与 B 一致。仅处理首帧，内部 8 位 RGB；特征不足或变换失败时返回量化后的 A，保留 A 尺寸。名称体现实际特征匹配算法。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image_a | IMAGE | — | 待配准图像 A 首帧，内部转 8 位 RGB。 |
| image_b | IMAGE | — | 参考图像 B 首帧，成功配准时决定输出尺寸。 |
| feature_type | COMBO | ORB | ORB=二进制特征及汉明距离；SIFT=尺度特征及 L2 距离。 |
| motion_type | COMBO | homography | homography=单应透视变换；affine=二维仿射变换。 |
| max_features | INT | 10000 | 检测特征点数量上限，500～50000。 |
| ransac_reproj | FLOAT | 5.0 | RANSAC 重投影容差，像素，1～20。 |
| ratio_threshold | FLOAT | 0.75 | 最近邻与次近邻距离比上限，越小筛选越严格，范围 0.5～0.95。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | aligned_image | IMAGE | 对齐后的 RGB 图像，失败时为原 A 的 8 位量化结果，CPU float32 [1,H,W,3]。 |
