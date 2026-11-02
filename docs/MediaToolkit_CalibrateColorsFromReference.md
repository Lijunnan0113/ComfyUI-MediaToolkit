# 参考图色彩校准

`MediaToolkit_CalibrateColorsFromReference` · MediaToolkit/色彩

用参考图统计校准目标首帧。保留 uint8/LAB路径、四种机器选项及首帧规则；参考图缩到目标尺寸，MASK取首张并最近邻缩放，1应用校准、0保留目标，输出单帧CPU float32 RGB。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| reference | IMAGE | — | 参考 IMAGE，仅取首帧；尺寸不同以INTER_AREA缩到目标尺寸，RGBA丢弃alpha。 |
| target | IMAGE | — | 待校准 IMAGE，仅首帧，内部按uint8 RGB计算；输出保持此图尺寸。 |
| method | COMBO | reinhard_lab | reinhard_lab：LAB均值和标准差迁移；histogram_match：逐像素LAB经验CDF匹配；linear_correct：原RGB线性统计变换；wavelet：原高斯/拉普拉斯多频层统计迁移。 |
| strength | FLOAT | 1.0 | 0至1：0保留原方法路径中的目标图，1完全应用统计变换；中间值按原uint8混合规则。 |
| mask | MASK | — | 可选 MASK，取首张并最近邻缩到目标尺寸；1应用，0保留原图，中间值混合。未连接时全图应用。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | calibrated_image | IMAGE | 单帧CPU float32 RGB IMAGE，0至1；经原内部uint8量化和掩码混合。 |
