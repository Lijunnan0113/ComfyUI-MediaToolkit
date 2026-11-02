# 优先选择已连接图像

`MediaToolkit_SelectPresentImage` · MediaToolkit/流程

A存在时透传A，否则透传B，保留原对象、批量、通道和设备。上游仍按eager规则求值。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image_b | IMAGE | — | 备用图像B，A不存在时透传。 |
| image_a | IMAGE | — | 可选优先图像A；未连接时使用B。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | output | IMAGE | 选择后的原始图像。 |
