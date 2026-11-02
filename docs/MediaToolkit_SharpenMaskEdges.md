# 掩码边缘锐化

`MediaToolkit_SharpenMaskEdges` · MediaToolkit/掩码

取首张掩码，使用 Canny 边缘增强、阈值二值化及高斯平滑，返回 CPU float32 单张 MASK。输入先裁剪到 [0,1]；保留原多次迭代规则。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| mask | MASK | — | 二维或批量 MASK，取首张，先裁剪到 [0,1]。 |
| strength | FLOAT | 1.0 | 边缘增强倍率，0～2，仍执行阈值和可选平滑。 |
| smooth_radius | INT | 2 | 平滑半径，像素，0=不做掩码平滑，范围 0～10；Canny 边缘仍至少用 3×3 核。 |
| edge_threshold | FLOAT | 0.5 | 二值化阈值，0～1，达到或超过阈值置 1。 |
| iterations | INT | 1 | 重复完整增强/阈值/平滑的次数，1～5。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | sharpened_mask | MASK | 边缘锐化 MASK，CPU float32 [1,H,W]，值范围 [0,1]。 |
