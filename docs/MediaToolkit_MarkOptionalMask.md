# 可选掩码与有效性

`MediaToolkit_MarkOptionalMask` · MediaToolkit/流程

有输入时透传原掩码与批量；缺输入时输出CPU float32的1×1零掩码和False、0。上游eager求值。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| mask | MASK | — | 可选掩码；有输入原样透传，无输入为零标记。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | mask_out | MASK | 原掩码或1×1零掩码。 |
| 1 | is_valid_str | STRING | 有效为字符串True，无效为False。 |
| 2 | is_valid_int | INT | 有效为1，无效为0。 |
