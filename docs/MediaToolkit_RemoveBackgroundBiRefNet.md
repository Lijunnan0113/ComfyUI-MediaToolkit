# BiRefNet 主体抠图

`MediaToolkit_RemoveBackgroundBiRefNet` · MediaToolkit/分割

使用配套 RMBG-2.0 BiRefNet 架构抠图。IMAGE 与约束 MASK 均只取第一张；图像内部量化为 uint8 后缩放至 1024×1024。输出顺序为软掩码、乘软掩码的 RGB 图像，均为 CPU float32。CUDA 保留 float16 推理、CPU 保留 float32；资源不齐明确报错，不自动下载。模型/GPU 与真实数值一致性待用户手动验证。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 输入 IMAGE；B>1 只处理第一张，RGBA 丢弃 alpha 后按 RGB 推理。 |
| mask | MASK | — | 可选 MASK；多张只取第一张，必要时双线性缩放；1 保留、0 去除，以乘法限制软掩码。 |
| threshold | FLOAT | 0.5 | 取值 0～1；保留旧参数与工作流布局。旧有效输出始终为软掩码，该阈值不改变两个返回值。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | segmentation_mask | MASK | [1,H,W] CPU float32，0～1，不透明度极性；不作阈值二值化。 |
| 1 | segmented_image | IMAGE | [1,H,W,3] CPU float32，0～1；RGB 乘软掩码，背景置黑，未增加 alpha 通道。 |
