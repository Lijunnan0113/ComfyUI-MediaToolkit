# 可选图像与有效性

`MediaToolkit_MarkOptionalImage` · MediaToolkit/流程

有输入时透传整个图像批量；缺输入时输出CPU float32的1×1 RGB黑色标记和False、0。标记不含透明通道，不阻断上游。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 可选图像；有输入原样透传，无输入生成黑色标记。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | image_out | IMAGE | 原图或1×1 RGB黑色标记。 |
| 1 | is_valid_str | STRING | 有效为字符串True，无效为False。 |
| 2 | is_valid_int | INT | 有效为1，无效为0。 |
