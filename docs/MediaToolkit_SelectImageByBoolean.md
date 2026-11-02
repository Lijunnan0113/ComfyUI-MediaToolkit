# 按布尔值选择图像

`MediaToolkit_SelectImageByBoolean` · MediaToolkit/流程

True选择A，False选择B。透传原图、完整批量、通道、设备；A和B的上游均保持eager求值。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image_a | IMAGE | — | switch=True时选择的图像A。 |
| image_b | IMAGE | — | switch=False时选择的图像B。 |
| switch | BOOLEAN | True | True选A；False选B。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | output | IMAGE | 选中的原始图像。 |
