# 计算白平衡矩阵

`MediaToolkit_ComputeWhiteBalance` · MediaToolkit/色彩

检测首帧底部灰阶条，失败时使用原底部网格规则；以亮度加权对角增益在线性 sRGB 空间求解，按 BT.709 归一化亮度。内部 uint8 采样，保持首帧行为；输出版本矩阵、RGB采样、误差、调试图。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| source_image | IMAGE | — | 灰阶卡 IMAGE；仅首帧，RGBA 丢弃 alpha，内部 uint8 RGB 采样。 |
| num_patches | INT | 6 | 期望检测3至12个灰阶；内置标准只有6个，实际求解取采样和目标数量的较小者。 |
| sample_shrink | FLOAT | 0.15 | 0.02至0.40的比例，用于避开灰阶分隔条及边界；保留原检测和网格采样规则。 |
| use_preset | BOOLEAN | True | 开启：自定义值为空时用内置灰阶；关闭：自定义值为空仍按原有效行为回退同一内置灰阶。非空自定义值优先。 |
| reverse_patches | BOOLEAN | False | 开启：将采样灰阶顺序反转再匹配目标；关闭：保持从左到右的检测顺序。 |
| custom_ref_values | STRING |  | 每行三个0至255的 RGB 标准值，最多取灰阶数量；空串用内置6阶标准，无法提取三元组时沿用预设回退。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | white_balance_matrix | STRING | 线性 sRGB 空间的3×3对角增益 JSON，含版本和有序 RGB 基函数。 |
| 1 | sample_rgb | STRING | 首帧灰阶样本的0至255 RGB均值 JSON；已按倒序选项排列。 |
| 2 | fit_error | STRING | 线性空间绝对误差及百分数 JSON；百分数相对于0至1量程。 |
| 3 | debug_grid | IMAGE | 首帧 CPU float32 RGB 图，标注灰阶 ROI及检测卡片带；范围0至1。 |
