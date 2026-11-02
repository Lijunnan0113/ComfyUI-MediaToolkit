# 边界框绘制与掩码

`MediaToolkit_DrawBBoxesAndMask` · MediaToolkit/掩码

在整批图像上绘制检测框与可选 label/score，并返回框区域 MASK。无图像时以第一组框的最大右下坐标生成黑画布，空框默认为 640×640；单组框广播，逐帧框不足补空。图像经 8 位 RGB 量化，输出 CPU float32。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| bboxes | BOUNDING_BOX | — | BOUNDING_BOX 检测框字典、框列表或逐帧框列表；x/y/width/height 为像素，label/score 可选。 |
| image | IMAGE | — | 可选 RGB 整批图像，决定输出尺寸与 batch；未连接时生成黑画布，非 RGB 通道不支持。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | out_image | IMAGE | 已绘制检测框和可选标签的整批 RGB 图像，CPU float32 [B,H,W,3]。 |
| 1 | mask | MASK | 对应整批矩形区域二值 MASK，CPU float32 [B,H,W]，框内=1。 |
