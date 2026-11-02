# 图像开关与状态

`MediaToolkit_SwitchImageWithState` · MediaToolkit/流程

启用且有图时透传整批图像并输出ON、1；否则输出CPU float32的1×1 RGB黑色标记及OFF、0。不能静音上游节点。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| enable | BOOLEAN | True | True启用；False输出黑色标记与关闭状态。 |
| image | IMAGE | — | 可选图像；缺图时即使启用也输出关闭状态。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | output | IMAGE | 原图或黑色标记。 |
| 1 | state_str | STRING | 开启为ON，否则OFF。 |
| 2 | state_int | INT | 开启为1，否则0。 |
