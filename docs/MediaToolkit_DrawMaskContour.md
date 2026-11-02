# 绘制掩码轮廓

`MediaToolkit_DrawMaskContour` · MediaToolkit/掩码

取首张掩码，大于 0.5 作为前景，绘制外部轮廓并平滑抗锯齿；忽略面积小于 5 像素的轮廓。依次输出轮廓 MASK 与绿色轮廓预览，CPU float32。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| mask | MASK | — | 二维或批量 MASK，取首张并裁剪到 [0,1]；大于 0.5 为前景。 |
| contour_width | INT | 2 | 轮廓宽度，像素，1～20。 |
| smooth_factor | FLOAT | 0.5 | 轮廓多边形简化/平滑倍率，0=关闭简化，范围 0～2。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | contour_mask | MASK | 外轮廓 MASK，CPU float32 [1,H,W]。 |
| 1 | contour_overlay | IMAGE | 绿色轮廓与灰色掩码底图预览，CPU float32 [1,H,W,3]。 |
