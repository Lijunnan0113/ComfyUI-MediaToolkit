# 拼接文本

`MediaToolkit_ConcatenateStrings` · MediaToolkit/流程

按第一段文本、分隔符、第二段文本的顺序拼接，保留空白和空文本。各输入必须是文本；宿主列表按正常逐项求值处理。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| string1 | STRING |  | 第一段文本，保留原始空白。 |
| string2 | STRING |  | 第二段文本，保留原始空白。 |
| separator | STRING |  | 插入两段文本之间的分隔符；为空时直接连接。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | concatenated_string | STRING | 第一段文本、分隔符和第二段文本组成的结果。 |
