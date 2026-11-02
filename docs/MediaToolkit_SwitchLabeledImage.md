# 带组标识的图像开关

`MediaToolkit_SwitchLabeledImage` · MediaToolkit/流程

组标题仅用于日志标识。启用且有图时透传原对象及1，否则输出1×1 RGB黑色标记及0；不改变其他节点组运行状态，保留eager求值。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| enable | BOOLEAN | True | True允许有图透传，False生成黑色标记。 |
| group_title | STRING | Group | 日志中的组标识文本；不会静音同名组。 |
| image | IMAGE | — | 可选整批图像，原样透传。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | output | IMAGE | 原图或黑色标记。 |
| 1 | state | INT | 实际透传为1，否则0。 |
