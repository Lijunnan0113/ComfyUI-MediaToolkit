# 条件图像透传

`MediaToolkit_ReturnImageWhenEnabled` · MediaToolkit/流程

启用且有图时原样透传整个批量，否则输出实际None。保留eager求值；None不是执行阻断，下游需处理空值。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| enable | BOOLEAN | True | True允许透传，False输出None。 |
| image | IMAGE | — | 可选整批图像；缺输入时输出None。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | output | IMAGE | 原图或实际None。 |
