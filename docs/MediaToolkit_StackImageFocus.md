# 景深堆栈

`MediaToolkit_StackImageFocus` · MediaToolkit/图像

通过拉普拉斯清晰度比较融合两幅焦点不同的图像。仅处理各输入首帧，内部 8 位 RGB；B 自动缩放到 A。依次输出融合图、A 的融合权重和焦点可视化，均为 CPU float32。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image_a | IMAGE | — | 图像 A 首帧，8 位 RGB 量化，决定输出尺寸。 |
| image_b | IMAGE | — | 图像 B 首帧，8 位 RGB 量化，不同尺寸缩放到 A。 |
| alignment | COMBO | none | none=不配准；ecc=ECC 仿射配准；feature=ORB 特征单应配准；配准不足时保留缩放后的 B。 |
| kernel_size | INT | 3 | 拉普拉斯核大小，奇数像素 3～15。 |
| threshold | FLOAT | 0.5 | 清晰度差异响应倍率，0=固定均分权重，1=更强选择，范围 0～1。 |
| smooth_radius | INT | 3 | 清晰度权重高斯平滑半径，像素，1～10。 |
| blend_iterations | INT | 3 | 金字塔下采样次数，1～6，包含最低频融合。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | fused_image | IMAGE | 景深融合 RGB 图像，CPU float32 [1,H,W,3]。 |
| 1 | focus_mask | MASK | 图像 A 的融合权重，1=A，0=B，CPU float32 [1,H,W]。 |
| 2 | focus_map | IMAGE | 基于 A 的焦点权重可视化，绿色偏向 A、蓝色偏向 B，CPU float32 RGB。 |
