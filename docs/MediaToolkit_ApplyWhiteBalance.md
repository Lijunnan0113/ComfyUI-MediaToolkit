# 应用白平衡校正

`MediaToolkit_ApplyWhiteBalance` · MediaToolkit/色彩

在线性 sRGB 空间应用同包计算节点的版本化3×3白平衡矩阵，再编码回sRGB。取首帧，保持内部 uint8量化；拒绝空间或基函数不明的旧矩阵，RGBA丢弃alpha。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 待校正 IMAGE，仅首帧；RGBA/灰度转为uint8 RGB。 |
| white_balance_matrix | STRING |  | 连接计算白平衡矩阵的JSON STRING，必须声明线性sRGB、一阶有序RGB基函数及有限3×3系数。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | corrected_image | IMAGE | 单帧 CPU float32 RGB IMAGE，0至1，尺寸保持首帧输入。 |
