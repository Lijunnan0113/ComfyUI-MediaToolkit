# 应用色彩校正

`MediaToolkit_ApplyColorCorrection` · MediaToolkit/色彩

将同包计算节点的版本化 Finlayson 2015 矩阵应用到首帧。保持 uint8 RGB 量化和 sRGB 编码空间；严格核对空间、基函数、维度及有限数值，不猜测旧 JSON。RGBA 丢弃 alpha，输出单帧 CPU float32。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 待校正 IMAGE；取首帧，RGB/RGBA/灰度转为 uint8 RGB。 |
| correction_matrix | STRING |  | 连接计算色卡校正矩阵的 JSON STRING；旧协议或身份不明的矩阵需重新计算。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | corrected_image | IMAGE | 单帧 CPU float32 RGB IMAGE，值截到0至1；保持原首帧尺寸。 |
