# 保存PSD文件

`MediaToolkit_SavePSD` · MediaToolkit/PSD

把图像/遮罩/图层数据组装为PSD并保存到输出目录，同时生成PNG预览；执行完成后可经前端按钮下载。填写输出路径时不生成PNG预览，仅写PSD。图层数据按uid去重、按batch_index分组为「批次 N」组；背景配置决定背景与画布尺寸。已登记缺陷（多来源输入静默取首项等）按旧行为冻结。实际PSD文件兼容性与下载按钮待用户宿主验证。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| filename_prefix | STRING | ComfyUI_PSD | 输出文件名前缀；多批次时按前缀_N 编号输出多个PSD。 |
| image | IMAGE | — | 可选图像；支持普通批次或多图串联输入的图像序列（早期输入位于较上层）。 |
| mask | MASK | — | 可选遮罩 [B,H,W]；与图像按索引对应，多遮罩与图像数量不一致时按旧行为翻转整批。 |
| layers | PSD_LAYERS | — | 构建PSD图层数据/合并PSD单元的输出；扁平列表或批次哨兵字典。 |
| bg_config | HAIGC_BG_CONFIG | — | 配置PSD背景的输出；决定背景颜色/图像、不透明度、锁定与适应模式。 |
| output_path | STRING |  | 自定义输出目录：支持 Windows 盘符（如 D:\PSD输出）、共享盘（如 \\NAS\share\psd）与挂载点；留空=保存到 ComfyUI output 目录。目录不存在时自动创建；支持 %date（YYYY-MM-DD）与 %time（HH-MM-SS）变量。填写后不生成PNG预览，仅写PSD。注意：自定义路径下前端下载按钮不可用，请直接到该目录取文件；路径由使用者自担（与加载PSD文件的任意路径读取对称）。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
