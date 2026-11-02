# 掩码图像合成

`MediaToolkit_BlendImagesWithMask` · MediaToolkit/图像

将图像 B 平移、缩放后在掩码白色区域合成到 A。各输入仅取首帧，丢弃图像 alpha，MASK 尺寸必须与 A 一致。scale_factor=0 保留 B 原尺寸；输出 RGB、CPU float32 [1,H,W,3]。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image_a | IMAGE | — | 底图 A，取首帧 RGB，决定输出尺寸。 |
| image_b | IMAGE | — | 覆盖图 B，取首帧 RGB；尺寸可以不同于 A，默认不缩放。 |
| mask | MASK | — | 取首张掩码，必须与 A 同尺寸；1=B，0=A，中间值线性混合。 |
| scale_factor | FLOAT | 0.0 | B 缩放比例，0=保持原尺寸；大于 0 时 B 最长边=A 最长边×比例，范围 0～10。 |
| offset_x | INT | 0 | B 相对于 A 左上角的水平偏移像素，范围 -10000～10000。 |
| offset_y | INT | 0 | B 相对于 A 左上角的垂直偏移像素，范围 -10000～10000。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | blended | IMAGE | 掩码合成 RGB 结果，仅首帧，CPU float32 [1,H,W,3]。 |
