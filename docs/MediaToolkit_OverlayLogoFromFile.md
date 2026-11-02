# 文件 Logo 叠加

`MediaToolkit_OverlayLogoFromFile` · MediaToolkit/图像

从 ComfyUI input 顶层读取 Logo 文件，按最长边等比缩放并合成到背景首帧。读取 alpha 作为不透明度；无 alpha 和灰度图补全不透明 alpha。使用预乘 alpha 缩放，输出 RGB、CPU float32 [1,H,W,3]。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| background | IMAGE | — | 背景图像，取首帧前 3 通道。 |
| logo_file | COMBO | — | 来自 ComfyUI input 顶层的 PNG/WebP/TIFF/TIF 文件；上传由宿主原生控件提供。 |
| target_size | INT | 0 | 输出最长边像素数，0=背景原尺寸，范围 0～8192。 |
| position | COMBO | top-left | top-left=左上；top-right=右上；bottom-left=左下；bottom-right=右下；center=居中。 |
| offset_x | INT | 0 | 水平偏移像素，正=右，负=左，范围 -10000～10000。 |
| offset_y | INT | 0 | 垂直偏移像素，正=下，负=上，范围 -10000～10000。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | composed | IMAGE | RGB Logo 合成结果，仅首帧，CPU float32 [1,H,W,3]。 |
