# 图像边缘锐化

`MediaToolkit_SharpenImageEdges` · MediaToolkit/图像

对首帧图像应用边缘增强或反锐化掩模。内部使用 8 位 RGB，丢弃 alpha。可选 MASK 取首张并最近邻缩放到图像；输出 CPU float32 RGB 单帧。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 待锐化图像首帧，内部转为 8 位 RGB。 |
| method | COMBO | canny | canny=Canny 边缘亮度增强；sobel=Sobel 幅度归一化增强；laplacian=拉普拉斯幅度归一化增强；unsharp_mask=高斯反锐化掩模。 |
| strength | FLOAT | 1.0 | 增强强度，0=不增强，范围 0～3。 |
| mask | MASK | — | 可选作用区域，1=锐化结果，0=原图，取首张并最近邻缩放到图像尺寸。 |
| threshold_low | INT | 50 | Canny 低阈值，8 位灰度单位，0～255，只影响 canny。 |
| threshold_high | INT | 150 | Canny 高阈值，8 位灰度单位，0～255，只影响 canny。 |
| kernel_size | INT | 3 | Sobel/Laplacian 核大小，奇数像素 3、5、7；其他方法不使用。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | sharpened_image | IMAGE | 边缘锐化 RGB 结果，CPU float32 [1,H,W,3]，保留内部 8 位量化。 |
