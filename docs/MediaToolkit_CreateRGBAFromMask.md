# 由掩码生成透明图像

`MediaToolkit_CreateRGBAFromMask` · MediaToolkit/图像

取图像首帧的 RGB 与掩码首张生成 RGBA；RGB 不预乘透明度，原图 alpha 被掩码替代。输入 IMAGE 为非空 [B,H,W,3/4]、MASK 为非空 [B,H,W] 浮点张量，所有值须有限且位于 [0,1]。掩码尺寸不同时使用 OpenCV 默认线性插值缩放；保留实际不透明度，0=透明、0.5=半透明、1=不透明，不按最大值归一化，也不自动反转。官方 LoadImage 的 MASK 为 1-alpha，使用前须显式取反。输出 CPU float32 [1,H,W,4]。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 非空 [B,H,W,3/4] 浮点图像，范围 [0,1]；只取首帧前三通道，原 alpha 不参与输出。 |
| mask | MASK | — | 非空 [B,H,W] 浮点掩码，范围 [0,1]；只取首张，1=不透明、0=透明，中间值保留。尺寸不同线性缩放；官方 LoadImage 的 MASK 须先显式取反。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | rgba_image | IMAGE | 首帧非预乘 RGBA，CPU float32 [1,H,W,4]；前三通道保留输入 RGB，第四通道为掩码不透明度。 |
