# 图像纵向拼接

`MediaToolkit_StackImagesVertically` · MediaToolkit/图像

读取前 num_slots 个可选图像槽，每槽仅取首帧，跳过未连接槽，按比例统一宽度后从上到下拼接。丢弃 alpha，输出 CPU float32；全空返回 1×1 RGB 黑色标记和计数 0。 保留 Lanczos4 插值，强边缘缩放后可能产生小于0或大于1的数值，不自动裁剪。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| num_slots | INT | 2 | 读取前几个输入槽，2～10；其余已连接输入仍按宿主 eager 规则求值。 |
| width_mode | COMBO | max | max=统一到最宽图；min=统一到最窄图；first=统一到第一个有效输入的宽度。 |
| image_1 | IMAGE | — | 第 1 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_2 | IMAGE | — | 第 2 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_3 | IMAGE | — | 第 3 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_4 | IMAGE | — | 第 4 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_5 | IMAGE | — | 第 5 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_6 | IMAGE | — | 第 6 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_7 | IMAGE | — | 第 7 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_8 | IMAGE | — | 第 8 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_9 | IMAGE | — | 第 9 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |
| image_10 | IMAGE | — | 第 10 个可选图像槽；仅取首帧，未连接跳过，序号超过 num_slots 时不参与拼接。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | stacked | IMAGE | 纵向拼接 RGB 图像，CPU float32 [1,H,W,3]；全空为 1×1 黑图。 强边缘缩放可能超出[0,1]，保留原插值值。 |
| 1 | count | INT | 实际参与拼接的有效输入槽数量。 |
