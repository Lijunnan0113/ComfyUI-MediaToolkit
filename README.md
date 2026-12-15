# ComfyUI-MediaToolkit

59 个原生 ComfyUI V3 节点，覆盖色彩、图像、掩码、流程、输入输出、分割、视频与 PSD（58 项迁移 + 1 项原生新增「API 图像生成」）。基于 `io.ComfyNode` + `define_schema`，无旧 ID 别名、无 V1 注册层、无运行时依赖第三方节点包。画布上节点按功能分组着色（自包前端扩展，`comfy extension` 可关闭）。

节点参数说明维护于原生 Schema（中文），并生成到 [docs/nodes/](docs/nodes/)。界面实际渲染、GPU/模型效果等需在真实 ComfyUI 宿主验收的项目见[手动验收清单](docs/手动验收清单.md)。

## 安装

1. 将本目录放入 ComfyUI 的 `custom_nodes/ComfyUI-MediaToolkit`。
2. 用宿主 Python 安装核心依赖：`pip install -r requirements.txt`（NumPy、OpenCV、Pillow、cryptography；torch 与 ComfyUI SDK 由宿主提供，不重装）。
3. 可选功能按需安装（见 `pyproject.toml` `[project.optional-dependencies]`）：
   - `color`（colour-science）：色卡校正求解路径；有/无此库的路径并非透明等价，见[验证报告](docs/验证报告.md)。
   - `model`（safetensors）：BiRefNet 抠图；仅有权重不能推理，须先读[模型安装说明](docs/BiRefNet模型安装.md)取得配套架构。
   - `video`（PyAV）：H3 提交/查询节点的视频下载。
   - `psd`（psd-tools、pytoshop）：PSD 读取与保存节点；缺失时 9 个相关节点注册但执行明确报错。
   - `dev`（pytest、ruff）：离线测试。
4. 可运行 `python tools/verify_delivery.py` 校验交付文件与校验清单一致。

可选依赖缺失时，对应功能明确报错，其余节点正常注册执行；无自动 pip、不自动下载模型。

## 节点一览

按 `resources/schema_manifest.json` 生成；逐节点输入输出与参数说明见 `docs/nodes/MediaToolkit_<功能>.md`。

### 色彩（8）

| ID | 显示名 |
|---|---|
| ComputeColorCorrection | 计算色卡校正矩阵 |
| ApplyColorCorrection | 应用色彩校正 |
| ComputeWhiteBalance | 计算白平衡矩阵 |
| ApplyWhiteBalance | 应用白平衡校正 |
| CalibrateColorsFromReference | 参考图色彩校准 |
| MatchNeutralColors | 中性区域色彩匹配 |
| RGBToHex | RGB 转十六进制 |
| SampleCornerRGB | 左上角采样 RGB |

### 图像（11）

| ID | 显示名 |
|---|---|
| BlendImageWithAlpha | 透明度图像合成 |
| BlendImagesWithMask | 掩码图像合成 |
| OverlayLogoFromFile | 文件 Logo 叠加 |
| CreateRGBAFromMask | 由掩码生成透明图像 |
| AlignImagesByFeatures | 特征匹配对齐 |
| FuseImageDetails | 金字塔图像融合 |
| StackImageFocus | 景深堆栈 |
| StackImagesVertically | 图像纵向拼接 |
| SharpenImageEdges | 图像边缘锐化 |
| CropImageByMaskCentroid | 遮罩质心裁剪 |
| GetImageMaxDimension | 图像最大尺寸 |

### 掩码（7）

| ID | 显示名 |
|---|---|
| CompareMaskSimilarity | 掩码相似度对比 |
| SharpenMaskEdges | 掩码边缘锐化 |
| DrawMaskContour | 绘制掩码轮廓 |
| CreateMaskFromBBoxes | 边界框生成掩码 |
| DrawBBoxesAndMask | 边界框绘制与掩码 |
| ExpandMaskDirections | 定向扩展掩码 |
| DetectWhiteMaskPixel | 检测掩码白色像素 |

### 流程（15）

| ID | 显示名 |
|---|---|
| SelectPresentImage | 优先选择已连接图像 |
| SelectImageWithPresence | 图像选择与存在检测 |
| SelectImageByPriority | 按优先级选择图像 |
| SelectImageByBoolean | 按布尔值选择图像 |
| ReturnImageWhenEnabled | 条件图像透传 |
| SwitchImageWithState | 图像开关与状态 |
| SwitchLabeledImage | 带组标识的图像开关 |
| MarkOptionalImage | 可选图像与有效性 |
| MarkOptionalMask | 可选掩码与有效性 |
| UseImageOrSolidColor | 图像或纯色背景 |
| SelectNonemptyText | 优先选择非空文本 |
| ConcatenateStrings | 拼接文本 |
| MaxIntegers | 取较大整数 |
| DelayData | 延迟数据透传 |
| PromptBatchQueue | 提示词批量队列 |

### PSD（8）

| ID | 显示名 |
|---|---|
| LoadPSD | 加载PSD文件 |
| BuildPSDLayers | 构建PSD图层数据 |
| FilterPSDLayers | 过滤PSD图层 |
| IteratePSDLayers | 迭代PSD图层 |
| ConnectPSDImages | 多图串联输入 |
| PSDBackground | 配置PSD背景 |
| CombinePSDUnits | 合并PSD单元 |
| SavePSD | 保存PSD文件 |

### 输入输出（3）

| ID | 显示名 |
|---|---|
| LoadRGBAImage | 加载透明通道图像 |
| LoadImageByFolderIndex | 按文件夹索引加载图像 |
| ListSubfolders | 列出子文件夹 |

### 分割（1）

| ID | 显示名 |
|---|---|
| RemoveBackgroundBiRefNet | BiRefNet 主体抠图 |

### 视频（5）

| ID | 显示名 |
|---|---|
| SubmitH3TextRegeneration | 提交 H3 文本视频再生成 |
| SubmitH3FirstFrameRegeneration | 提交 H3 首帧视频再生成 |
| SubmitH3ReferenceRegeneration | 提交 H3 多模态参考视频再生成 |
| FetchH3Regeneration | 查询并下载 H3 视频 |
| SelectVideoWithConfirmation | 视频选择与确认 |

四个 H3 提交/查询节点为输出根（`is_output_node`）；`SelectVideoWithConfirmation` 为两次 Queue 的确认中继，语义见[视频验证说明](docs/视频验证说明.md)。

## 工作流迁移

旧 CHW 节点 ID 不在运行时注册，需用离线工具转换工作流（只写新副本，不改原文件）：

```powershell
python tools/convert_workflow.py 旧工作流.json 新工作流.json
```

支持固定布局的平面 UI workflow 0.4/1.0 与 API prompt；子图与无法识别的控件布局明确拒绝。完整 ID 对照见[节点迁移映射](docs/节点迁移映射.md)。E-02/E-05/E-06 节点转换时有语义变化提示，详见[重构方案](docs/重构方案.md)例外表。

## 离线验证与测试

```powershell
python -m pytest tests -q
python -m ruff check .
```

测试使用 `.agents/sdk-reference/` 中固定官方 SDK（ComfyUI 08ff3c11），HTTP 与模型推理为 mock，禁止真实网络连接。部分新旧对照测试需要仓库外的旧 CHW 源码，未提供时自动跳过——历史测试总数不能视为公开环境的运行结果。验收分界（开发离线验证 vs 用户宿主验收）见[验证报告](docs/验证报告.md)与[手动验收清单](docs/手动验收清单.md)。

## 已知限制与未实施项

- **BiRefNet**：`birefnet.safetensors` 权重已有，配套架构代码未取得；该节点只可验证注册与缺资源错误，数值基线状态为"前置条件未满足"。
- **H3 组合节点（E-07，拟议）**：Ctrl+B 绕过控制、持久任务 JSON 与跨重启续查为[重设计稿](docs/H3视频节点重设计.md)，未实施；当前三个提交节点 + 一个查询节点按原接口运行。
- **视频确认中继**：URL 无可信版本不支持确认；工作流身份依赖前端 `workflow.id`，缺失时明确报错而非回退。
- **未发布 Registry**：`cnr_id` 未填写，不伪造发布归属；仓库不含 LICENSE 文件与图标资源。

## 文档索引

| 文档 | 内容 |
|---|---|
| [docs/重构方案.md](docs/重构方案.md) | 规则源：范围、例外（E-01～E-09）、契约与验收约束 |
| [docs/验证报告.md](docs/验证报告.md) | 离线验证结论与待验证项 |
| [docs/手动验收清单.md](docs/手动验收清单.md) | 用户宿主验收项目（AC-01～AC-17、E-08） |
| [docs/视频验证说明.md](docs/视频验证说明.md) | 视频/H3 缓存、确认与支持边界 |
| [docs/H3视频节点重设计.md](docs/H3视频节点重设计.md) | E-07 拟议设计（未实施） |
| [docs/BiRefNet模型安装.md](docs/BiRefNet模型安装.md) | 分割模型配套资源说明 |
| [docs/节点迁移映射.md](docs/节点迁移映射.md) | 旧 ID → 新 ID 对照（生成） |
| [docs/nodes/](docs/nodes/) | 逐节点参数帮助（Schema 生成） |
| [docs/代码审查报告-2026-12-11.md](docs/代码审查报告-2026-12-11.md) | ECC 审查记录与修复登记 |
