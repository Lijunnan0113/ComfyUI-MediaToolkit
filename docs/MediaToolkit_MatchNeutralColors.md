# 中性区域色彩匹配

`MediaToolkit_MatchNeutralColors` · MediaToolkit/色彩

从源图与参考图首帧的近中性像素计算线性RGB对角增益，同步匹配白平衡和曝光。保留uint8输入/输出量化及采样规则；中性样本不足时选择通道偏差最小的候选像素。输出图像、增益JSON和匹配信息。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| source_image | IMAGE | — | 待匹配 IMAGE，仅首帧；内部uint8 RGB量化，RGBA丢弃alpha。 |
| reference_image | IMAGE | — | 提供近中性颜色与曝光参照的IMAGE，仅首帧；不要求与源图尺寸一致。 |
| neutral_threshold | FLOAT | 12.0 | 3至40：在线性RGB计算通道标准差并与此值/255比较；越小越严格。候选不足100时沿用最小偏差采样。 |
| sample_ratio | FLOAT | 1.0 | 0.05至1：1使用原尺寸；小于1用INTER_AREA缩放，保留每边至少100像素的原规则，因此小图可能放大，统计会随采样变化。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | matched_image | IMAGE | 源图尺寸的单帧CPU float32 RGB IMAGE，0至1，经线性增益和uint8量化。 |
| 1 | gain_matrix | STRING | 原参考匹配诊断JSON，含对角矩阵和各通道增益；用于说明，不作为版本化白平衡矩阵输入。 |
| 2 | match_info | STRING | 线性中性RGB均值、样本数量、曝光变化百分数和匹配误差JSON。 |
