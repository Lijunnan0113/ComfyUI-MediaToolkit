# 加载PSD文件

`MediaToolkit_LoadPSD` · MediaToolkit/PSD

读取PSD文件或目录，输出合成图像、逐层图像、图层名称与图层信息JSON。PSD文件路径优先；为空时读取目录内全部PSD（按名称排序）。缓存按所选文件路径与内容、目录有序文件名与内容判断复用。文件路径非空时只检查该文件，不扫描备用目录；文件路径未求值，或文件路径为空且目录未求值时按路径未知处理，每次排队都在执行时按实际路径重新读取，可能使下游重新执行并导致付费请求重复提交（重复计费）。图层输出模式决定图层按PSD原位置铺满画布或裁剪为原图层内容；图层索引-1输出全部可见叶层，≥0输出单层。文本层带text_content，效果带effects与raw_effects。可读取任意可读路径。默认安装已包含读取所需的 psd-tools。实际读取效果待用户宿主验证。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| psd_path | STRING |  | 单个PSD文件路径（绝对或宿主可解析路径），优先于目录路径；两端引号会被去除。 |
| directory | STRING |  | PSD 目录路径；仅当文件路径为空时使用，读取目录下全部 .psd（非递归，按名称排序）。 |
| layer_output_mode | COMBO | 完整原图层 | 按PSD原位置=每层输出铺满PSD画布的透明图层；完整原图层=输出裁剪到图层内容大小的图像（默认）。 |
| layer_index | INT | -1 | -1=输出全部可见叶层；≥0=仅输出该索引的单个叶层（0起始，超出范围报错）。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | composite | IMAGE | PSD 合成图像批量（多文件零填充拼批；无结果为1×1黑图）。 |
| 1 | layer_images | IMAGE | 逐层图像列表，每项 [1,H,W,C]，尺寸随图层变化。 |
| 2 | layer_names | STRING | 按文件分组的图层名文本，每行「文件名：图层名列表」。 |
| 3 | layer_info | STRING | 图层元数据 JSON 数组（filename/name/opacity/blend_mode/x/y/width/height/type 及可选 text_content/effects/raw_effects）。 |
