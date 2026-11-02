# 图像最大尺寸

`MediaToolkit_GetImageMaxDimension` · MediaToolkit/图像

读取图像首帧的宽度与高度，返回二者较大的像素数，不更改图像或批量。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 图像 [B,H,W,C]，读取首帧宽高。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | max_dimension | INT | 首帧宽度与高度中的较大值，整数像素。 |
