# 掩码相似度对比

`MediaToolkit_CompareMaskSimilarity` · MediaToolkit/掩码

以 IoU 40%、单向距离变换 40%、Hu 轮廓 20% 综合比较两张掩码。取各输入首张，尺寸不同缩放到较小宽高，再按大于 0.5 二值化。布尔输出在分数低于阈值时为 True，等于或高于时为 False，保留原触发方向。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| mask1 | MASK | — | 第一张掩码，二维或批量取首张，大于 0.5 为前景。 |
| mask2 | MASK | — | 第二张掩码，二维或批量取首张，距离分数计算由 mask1 指向 mask2。 |
| threshold | FLOAT | 95.0 | 触发阈值，百分数 0～100；分数低于阈值输出 True，达到或超过阈值输出 False。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | is_similar | BOOLEAN | 相似度不足触发状态：分数低于阈值为 True，否则 False。 |
| 1 | similarity_score | FLOAT | 综合相似度，百分数 0～100；两张全空掩码为 100。 |
