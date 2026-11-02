# 透明度图像合成

`MediaToolkit_BlendImageWithAlpha` · MediaToolkit/图像

按不透明度合成 Logo 与背景，仅处理各输入首帧。Logo RGBA 可自带 alpha，外接 MASK 覆盖 alpha，1=不透明；官方 LoadImage 的 MASK=1-alpha，须先显式取反。fit 将 Logo 最长边缩放到画布最长边；fill 等比容纳于画布，均不拉伸。依次输出 RGB 合成图、RGBA Logo 预览，CPU float32。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| background | IMAGE | — | 背景图像，取首帧前 3 通道。 |
| logo_image | IMAGE | — | Logo 图像，取首帧；RGB 视为全不透明，RGBA 使用其 alpha。 |
| logo_mask | MASK | — | Logo 不透明度，取首张 MASK，1=显示 Logo，0=显示背景，覆盖内置 alpha；尺寸须与 Logo 一致。 |
| target_size | INT | 0 | 输出最长边像素数，0=保留背景尺寸，范围 0～8192。 |
| position | COMBO | top-left | top-left=左上；top-right=右上；bottom-left=左下；bottom-right=右下；center=居中；top-center=顶部居中；bottom-center=底部居中。 |
| scale_mode | COMBO | fit | fit=将 Logo 最长边缩放到画布最长边，可能超出画布；fill=等比缩放并完整容纳于画布，可能留空。 |
| offset_x | INT | 0 | 水平偏移像素，正=向右，负=向左，范围 -10000～10000。 |
| offset_y | INT | 0 | 垂直偏移像素，正=向下，负=向上，范围 -10000～10000。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | composed | IMAGE | RGB 合成图，仅首帧，CPU float32 [1,H,W,3]。 |
| 1 | preview | IMAGE | 缩放后的完整 Logo 预览，含非预乘 alpha，CPU float32 [1,H,W,4]，不裁切到画布。 |
