# 优先选择非空文本

`MediaToolkit_SelectNonemptyText` · MediaToolkit/流程

A包含非空白字符时返回原始A文本，否则返回B；不剥离输出内容中的空格。不使用lazy求值。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| text_b | STRING |  | A无有效内容时输出的备用文本。 |
| text_a | STRING |  | 优先文本A；空字符串或全空白时回退B。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | text | STRING | 被选文本，保留原始空白。 |
