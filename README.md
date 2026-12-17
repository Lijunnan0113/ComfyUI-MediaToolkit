# ComfyUI-MediaToolkit

一组可以在 ComfyUI 画布上组合使用的原生 V3 节点。你可以从灰阶卡计算一次白平衡矩阵，复用到多张照片，也可以把处理好的图像构建成图层，再保存为 PSD。

在画布中搜索中文节点名，或展开 `MediaToolkit` 分类。[全部节点帮助](docs/nodes/)按 ID 列出每个节点的端口、参数和批处理方式。遇到图层丢失、预览透明度变化或缓存异常时，先查[已知问题](docs/已知问题.md)。

## 安装

1. 确认 ComfyUI 支持原生 V3 节点，且使用 Python 3.11 或更高版本。将本目录放到 `ComfyUI/custom_nodes/ComfyUI-MediaToolkit/`。
2. 在节点包目录下，用运行 ComfyUI 的 Python 执行 `python -m pip install -r requirements.txt`。宿主提供 torch 和 ComfyUI SDK，无需安装其他节点包。
3. 重启 ComfyUI，在画布中搜索「图像或纯色背景」。

### 试跑一张纯色图

这个示例无需模型或 API 密钥。可以使用[示例文件（API prompt）](examples/纯色与条件透传_API.json)，也可以在画布上手动连线。

[图像或纯色背景](docs/nodes/MediaToolkit_UseImageOrSolidColor.md) → [条件图像透传](docs/nodes/MediaToolkit_ReturnImageWhenEnabled.md) → ComfyUI 自带的 `SaveImage`

第一个节点留空图像输入，宽高都设为 512，RGB 设为 `200, 210, 220`。第二个节点保持启用，最后把保存前缀设为 `MediaToolkit_example`。运行一次后，输出目录中应出现一张 512 × 512 的浅蓝灰色图片。

关闭「条件图像透传」会输出 `None`，上游仍可能执行。不要用这个开关阻止付费请求。

## 按任务找节点

| 想做的事 | 从这里开始 |
|---|---|
| 给照片校正白平衡 | 将灰阶卡送入[计算白平衡矩阵](docs/nodes/MediaToolkit_ComputeWhiteBalance.md)。把矩阵接到[应用白平衡校正](docs/nodes/MediaToolkit_ApplyWhiteBalance.md)，待校正照片接后者的图像输入。 |
| 把透明 Logo 放到背景上 | 用[加载透明通道图像](docs/nodes/MediaToolkit_LoadRGBAImage.md)读取 Logo，把图像接到[透明度图像合成](docs/nodes/MediaToolkit_BlendImageWithAlpha.md)的 Logo 输入，另接背景图。 |
| 扩展掩码并生成透明图 | 将[定向扩展掩码](docs/nodes/MediaToolkit_ExpandMaskDirections.md)的结果和原图接到[由掩码生成透明图像](docs/nodes/MediaToolkit_CreateRGBAFromMask.md)。这里的掩码表示不透明度，使用官方 `LoadImage` 的透明通道掩码时先取反再扩展。 |
| 保存可编辑的图层 | 将[构建PSD图层数据](docs/nodes/MediaToolkit_BuildPSDLayers.md)的图层输出接到[保存PSD文件](docs/nodes/MediaToolkit_SavePSD.md)。指定自定义输出目录时，直接到该目录取文件，不生成 PNG 预览。 |
| 从多路输入中选图 | 用[按布尔值选择图像](docs/nodes/MediaToolkit_SelectImageByBoolean.md)或[按优先级选择图像](docs/nodes/MediaToolkit_SelectImageByPriority.md)决定传给下游的图像。 |
| 抠出主体 | 使用 [BiRefNet 主体抠图](docs/nodes/MediaToolkit_RemoveBackgroundBiRefNet.md)前，先核对[模型资源](docs/BiRefNet模型安装.md)。 |
| 通过 API 生成候选图 | [API 图像生成](docs/nodes/MediaToolkit_GenerateImageByAPI.md)按请求顺序列出成功的图像。多张候选图直接接「保存PSD文件」的图像输入时会按来源展开为多个图层，请核对生成张数与层数；需要单张时先选图。 |
| 生成或续查 H3 视频 | 首次运行可将[提交 H3 文本视频再生成](docs/nodes/MediaToolkit_SubmitH3TextRegeneration.md)的 `task_id` 接到[查询并下载 H3 视频](docs/nodes/MediaToolkit_FetchH3Regeneration.md)。已有编号时直接填入查询节点。 |

## 使用前须知

### 可选依赖

版本范围见 [pyproject.toml](pyproject.toml) 的 `project.optional-dependencies`。按需在宿主 Python 环境中安装。节点包不会自动安装依赖或下载模型。

| 功能 | 需要准备 |
|---|---|
| PSD 读写 | `psd` 组包括 `psd-tools`、`pytoshop` 和 `six`。缺少读写库时仍可搜索节点，执行对应读写操作时会报错。 |
| 视频处理 | `video` 组提供 PyAV，用于视频解码和下载校验。 |
| 色卡校正 | `color` 组提供 `colour-science`。求解路径见[计算色卡校正矩阵](docs/nodes/MediaToolkit_ComputeColorCorrection.md)。 |
| BiRefNet | `model` 组只提供 `safetensors`。配套架构和配置尚未随包提供，单独放入权重无法推理。 |

### 远程请求与密钥

- **排队前**先检查上游。[加载 PSD 文件](docs/已知问题.md#psd-文件与图层)可能触发下游重复执行。[提示词批量队列](docs/已知问题.md#流程与图像)在总数为 0 时仍会输出一条文本。

- **API 图像生成**会将提示词和参考图发给配置的服务。失败或断线时也可能已计费，重试前先查看状态输出。即使画布上显示的是遮罩，执行时仍会将直填密钥以明文记入节点包目录的 `api_key_store.json`。请勿分享该文件，分享前检查工作流和图片元数据中是否含有密钥。
- **H3 视频**的三个提交节点即使没有连接下游也能执行。重启或上游缓存失效后，重新提交可能创建新任务并再次计费。H3 密钥可能写入工作流和图片元数据，分享前请清除。请保留 `task_id`，续查时只运行查询节点。[视频选择与确认](docs/nodes/MediaToolkit_SelectVideoWithConfirmation.md)依赖稳定的工作流身份，无法保证提交只发生一次。详见[视频验证说明](docs/视频验证说明.md)。

## 迁移旧 CHW 工作流

旧 ID 不在运行时注册。对固定控件布局的平面 UI 工作流 0.4 / 1.0 或 API prompt，在节点包目录执行以下命令。

```bash
python tools/convert_workflow.py 旧工作流.json 新工作流.json
```

工具只写新副本，目标文件必须尚不存在。子图和无法识别的控件布局不受支持。请核对转换报告和[节点迁移映射](docs/节点迁移映射.md)，特别留意白平衡、延迟透传和掩码生成 RGBA 的变化。

## 验证与维护

- 已做的离线检查和跳过项见[验证报告](docs/验证报告.md)。可在节点包目录运行 `python tools/verify_delivery.py` 核对交付文件。实际加载、画布交互、模型和在线服务按[手动验收清单](docs/手动验收清单.md)在自己的环境中验证。
- 开发与离线测试见 [AGENTS.md](AGENTS.md)。项目范围、例外和验收分工见[架构与开发规范](docs/架构与开发规范.md)。
