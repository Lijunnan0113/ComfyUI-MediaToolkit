# 金字塔图像融合

`MediaToolkit_FuseImageDetails` · MediaToolkit/图像

将参考图与目标图的拉普拉斯金字塔各层按掩码融合，包含最低频层。仅处理首帧，内部使用 8 位 RGB 量化；参考图尺寸调整为目标尺寸。依次返回 CPU float32 RGB 图像和融合掩码。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| reference | IMAGE | — | 参考图首帧，量化为 8 位 RGB，尺寸不同时线性缩放到目标图。 |
| target | IMAGE | — | 目标图首帧，量化为 8 位 RGB，决定输出尺寸。 |
| blend_strength | FLOAT | 0.8 | 各金字塔层参考权重倍率，0=目标，1=参考，1～2 允许外推后裁剪，范围 0～2。 |
| pyramid_levels | INT | 4 | 请求金字塔层数，1～8；小图自动限制到可用层数，至少 1 层。 |
| mask_source | COMBO | auto_white_bg | auto_white_bg=从参考图白底提取主体，主体占比超过 95% 时改用全图；full_image=全图；from_input=外接掩码，未连接时全图。 |
| mask_threshold | FLOAT | 240.0 | 白底灰度阈值，8 位灰度单位，100～254；小于等于阈值为主体。 |
| mask_feather | INT | 15 | 自动白底掩码高斯羽化半径，像素，0=不羽化，范围 0～50。 |
| mask | MASK | — | 外接融合掩码，仅 from_input 使用；取首张，尺寸不同线性缩放，最大值超过 1 时按 255 归一化。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | fused_image | IMAGE | 融合 RGB 图像，CPU float32 [1,H,W,3]，保留 8 位量化。 |
| 1 | detail_mask | MASK | 融合权重掩码，1=参考，0=目标，CPU float32 [1,H,W]。 |
