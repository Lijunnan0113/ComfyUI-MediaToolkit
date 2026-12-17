# 迭代PSD图层

`MediaToolkit_IteratePSDLayers` · MediaToolkit/PSD

把加载PSD文件输出的图层图像按张拆成列表输出，供逐层处理。批次张量或多张列表输入均可；图层信息为可选的JSON元数据。有效 JSON 数组中的宽高小于图像尺寸时会裁剪图层图像；JSON 对象、损坏 JSON 或缺少元数据时不裁剪。待用户宿主验证迭代顺序。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 加载PSD文件的图层图像输出，或单个 [B,H,W,C] 批次张量。 |
| layer_info | STRING | — | 加载PSD文件的图层信息 JSON 输出（JSON 数组形态）；有效数组中的宽高较小时会裁剪图像，JSON 对象、损坏或留空不裁剪。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | image | IMAGE | 逐张图层图像列表，每项 [1,H,W,C]。 |
