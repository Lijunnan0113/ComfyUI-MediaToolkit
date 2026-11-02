# 图像选择与存在检测

`MediaToolkit_SelectImageWithPresence` · MediaToolkit/流程

A存在时输出A与True，否则输出B与False。保留原对象与批量，上游eager求值。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image_b | IMAGE | — | A不存在时使用的备用图像B。 |
| image_a | IMAGE | — | 可选优先图像A。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | output | IMAGE | 选择后的原始图像。 |
| 1 | has_a | BOOLEAN | A存在为True，否则为False。 |
