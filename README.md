# ComfyUI-MediaToolkit

一组可以在 ComfyUI 画布上组合使用的原生 V3 节点。你可以从灰阶卡计算一次白平衡矩阵，复用到多张照片，也可以把处理好的图像构建成图层，再保存为 PSD。

在画布中搜索中文节点名，或展开 `MediaToolkit` 分类。[全部节点帮助](docs/nodes/)按 ID 列出每个节点的端口、参数和批处理方式。遇到图层丢失、预览透明度变化或缓存异常时，先查[已知问题](docs/已知问题.md)。

## 安装

1. 确认 ComfyUI 支持原生 V3 节点，且使用 Python 3.11 或更高版本。将本目录放到 `ComfyUI/custom_nodes/ComfyUI-MediaToolkit/`。
2. 在节点包目录下，用运行 ComfyUI 的 Python 执行 `python -m pip install -r requirements.txt`。宿主提供 torch 和 ComfyUI SDK，无需安装其他节点包。
3. 重启 ComfyUI，在画布中搜索「图像或纯色背景」。

PSD 读写所需的 `psd-tools`、`pytoshop` 和 `six` 随默认依赖安装。从旧版升级后，请重新执行第 2、3 步。

### 试跑一张纯色图

这个示例无需模型或 API 密钥。可以使用[示例文件（API prompt）](examples/纯色与条件透传_API.json)，也可以在画布上手动连线。

[图像或纯色背景](docs/nodes/MediaToolkit_UseImageOrSolidColor.md) → [条件图像透传](docs/nodes/MediaToolkit_ReturnImageWhenEnabled.md) → ComfyUI 自带的 `SaveImage`

第一个节点留空图像输入，宽高都设为 512，RGB 设为 `200, 210, 220`。第二个节点保持启用，最后把保存前缀设为 `MediaToolkit_example`。运行一次后，输出目录中应出现一张 512 × 512 的浅蓝灰色图片。

关闭「条件图像透传」会输出 `None`，上游仍可能执行。不要用这个开关阻止付费请求。

### 本地适配 Gemini 预设尺寸并裁剪

这个示例只在本地完成尺寸和构图适配，不调用生成服务。

`LoadImage`（加载图像） → [Gemini 图像尺寸适配](docs/nodes/MediaToolkit_ResizeImageForGemini.md) → 目标图像与目标掩码 → [遮罩质心裁剪](docs/nodes/MediaToolkit_CropImageByMaskCentroid.md)

使用时需注意：`image` 与 `mask` 至少接入一个（可单接一路或配对接入）；节点输出目标画布尺寸的 `image`/`mask` 与接近原始输入尺度的 `native_image`/`native_mask` 两对结果，需各自成对接入下游节点；源尺度副本由最终主输出再次缩放生成，不会恢复已被裁掉的内容或缩放损失的细节。详细参数与补边说明见[节点帮助](docs/nodes/MediaToolkit_ResizeImageForGemini.md)，512 档四项暂定尺寸限制见[已知问题](docs/已知问题.md#流程与图像)。

## 按任务找节点

| 想做的事 | 从这里开始 |
|---|---|
| 给照片校正白平衡 | 将灰阶卡送入[计算白平衡矩阵](docs/nodes/MediaToolkit_ComputeWhiteBalance.md)。把矩阵接到[应用白平衡校正](docs/nodes/MediaToolkit_ApplyWhiteBalance.md)，待校正照片接后者的图像输入。 |
| 为 Gemini 匹配最接近原图的比例 | 加载图像 → [Gemini 画面比例匹配](docs/nodes/MediaToolkit_MatchGeminiAspectRatio.md) → [API 图像生成](docs/nodes/MediaToolkit_GenerateImageByAPI.md)的「画面比例」（`aspect_ratio`）。例如 1170×2532 匹配 9:16。需要把原图也作为参考图时，再从加载节点单独连到参考图输入。 |
| 用 AusBoss 裁剪局部重绘区域 | 将同一张原图和遮罩分别接到[Gemini 画面比例匹配](docs/nodes/MediaToolkit_MatchGeminiAspectRatio.md)和 AusBoss 的 Crop For Inpaint。「画面比例」接 API 图像生成，「目标宽度」「目标高度」分别接裁剪节点的 `target_width` 和 `target_height`，`output_multiple` 设为 4。600×1100 的遮罩区域在默认 2K 下得到 9:16 和 1536×2752。API 生成分辨率另选，改动裁剪档位后再次排队可能重新发起生成请求。 |
| 按 Gemini 预设尺寸本地适配 | 将图像或掩码接到[Gemini 图像尺寸适配](docs/nodes/MediaToolkit_ResizeImageForGemini.md)完成本地裁切、补边或拉伸，再将主输出或源尺度输出成对交给下游裁剪或合成节点。 |
| 把透明 Logo 放到背景上 | 用[加载透明通道图像](docs/nodes/MediaToolkit_LoadRGBAImage.md)读取 Logo，把图像接到[透明度图像合成](docs/nodes/MediaToolkit_BlendImageWithAlpha.md)的 Logo 输入，另接背景图。 |
| 扩展掩码并生成透明图 | 将[定向扩展掩码](docs/nodes/MediaToolkit_ExpandMaskDirections.md)的结果和原图接到[由掩码生成透明图像](docs/nodes/MediaToolkit_CreateRGBAFromMask.md)。这里的掩码表示不透明度，使用官方 `LoadImage` 的透明通道掩码时先取反再扩展。 |
| 保存可编辑的图层 | 将[构建PSD图层数据](docs/nodes/MediaToolkit_BuildPSDLayers.md)的图层输出接到[保存PSD文件](docs/nodes/MediaToolkit_SavePSD.md)。指定自定义输出目录时，直接到该目录取文件，不生成 PNG 预览。 |
| 从多路输入中选图 | 用[按布尔值选择图像](docs/nodes/MediaToolkit_SelectImageByBoolean.md)或[按优先级选择图像](docs/nodes/MediaToolkit_SelectImageByPriority.md)决定传给下游的图像。 |
| 抠出主体 | 使用 [BiRefNet 主体抠图](docs/nodes/MediaToolkit_RemoveBackgroundBiRefNet.md)前，先核对[模型资源](docs/BiRefNet模型安装.md)。 |
| 通过 API 生成候选图 | [API 图像生成](docs/nodes/MediaToolkit_GenerateImageByAPI.md)按请求顺序列出成功的图像。多张候选图直接接「保存PSD文件」的图像输入时会按来源展开为多个图层，请核对生成张数与层数；需要单张时先选图。 |
| 按框用 Photoshop 选取对象 | 将完整原图和单个原图坐标框接到[Photoshop 对象选择](docs/nodes/MediaToolkit_PhotoshopObjectSelection.md)，调用 Photoshop 对象选择工具并返回原图尺寸 MASK。需要独立安装 `ps-select`，见[Photoshop 小节](#photoshop-对象选择)。 |
| 生成或续查 H3 视频 | 首次运行可将[提交 H3 文本视频再生成](docs/nodes/MediaToolkit_SubmitH3TextRegeneration.md)的 `task_id` 接到[查询并下载 H3 视频](docs/nodes/MediaToolkit_FetchH3Regeneration.md)。已有编号时直接填入查询节点。 |

## 使用前须知

### 可选依赖

版本范围见 [pyproject.toml](pyproject.toml) 的 `project.optional-dependencies`。按需在宿主 Python 环境中安装。节点包不会自动安装依赖或下载模型。Photoshop 对象选择例外：它使用单独提供的 `ps-select 0.1.3` wheel（`ps_select-0.1.3-py3-none-any.whl`），只由专用 Windows 工作站维护者单独取得并安装；该文件不在仓库中，也不属于 `requirements.txt` 或 `pyproject.toml` 的可选依赖分组。其他机器无需安装，节点仍可被发现。

| 功能 | 需要准备 |
|---|---|
| 视频处理 | `video` 组提供 PyAV，用于视频解码和下载校验。 |
| 色卡校正 | `color` 组提供 `colour-science`。求解路径见[计算色卡校正矩阵](docs/nodes/MediaToolkit_ComputeColorCorrection.md)。 |
| BiRefNet | `model` 组只提供 `safetensors`。配套架构和配置尚未随包提供，单独放入权重无法推理。 |
| Photoshop 对象选择 | 仅在专用 Windows 工作站安装独立提供的 `ps-select 0.1.3` wheel，见[Photoshop 对象选择](#photoshop-对象选择)。 |

### Photoshop 对象选择

只在安装了 Photoshop 的 64 位 Windows 专机使用。节点接收完整原图和单个原图坐标框，调用 Photoshop 对象选择工具并返回原图尺寸 MASK，仅支持单图单框。

**安装。** 原始交付包中的 `ps_select-0.1.3-py3-none-any.whl` 不在本仓库内，由工作站维护者单独取得。必须使用启动 ComfyUI 的同一个 Python 解释器安装：原库会使用 `sys.executable` 启动 `ps_select.worker` 子进程，不要为 `ps-select` 新建与 ComfyUI 隔离的虚拟环境。Windows Portable 示例（路径仅为示例，请替换为实际路径）：

```powershell
$python = "D:\ComfyUI_windows_portable\python_embeded\python.exe"
$wheel = "D:\ps-select-0.1.3\ps_select-0.1.3-py3-none-any.whl"

& $python -m pip install $wheel
& $python -m ps_select --version
```

普通虚拟环境请使用启动 ComfyUI 的对应 `python.exe`。`--version` 应输出 `ps-select 0.1.3`。按 wheel 元数据，需要 Python >= 3.11、64 位 Windows、Pillow >= 11 且 < 13、pywin32 >= 308。原始交付包未包含全部离线依赖，缺少依赖时 pip 可能需要联网安装。安装成功后重启 ComfyUI。

**执行环境。** Windows 可交互且未锁定的桌面；已安装具备对象选择工具且 COM 接口可用的 Photoshop；保持一个明确可见的 Photoshop 文档画布。实际执行期间避免抢占鼠标、键盘焦点或切换窗口，并避免弹窗遮挡操作区域；节点不会自动检测或处理弹窗，也不会恢复桌面。

**工具模式校准。** 如果遇到 `TOOL_MODE_UNCONFIRMED`，将当前 Photoshop 安装生成的 `tool-mode.json` 复制到节点包根目录（与 `extension.py` 同级）。已有本机校准文件可直接使用。首次校准时先保存工作，等待桌面任务结束，在原库交付目录用测试图片运行以下命令：

```powershell
& $python -m ps_select calibrate --image ".\sample.png" --output ".\tool-mode.json"
```

在 Photoshop 的**对象选择工具**顶部模式栏依次选「矩形 → 套索 → 矩形」，每次切换后回终端按 Enter。保持同一文档。将生成的文件复制到 `ComfyUI\custom_nodes\ComfyUI-MediaToolkit\tool-mode.json` 后重新执行。文件绑定本机版本、构建号与安装目录，升级或迁移后需重新校准。不要分享或手改模式值。

节点每次实际执行时检查此文件。缺少文件时沿用原库默认识别，提供文件后由原库严格校验，失败不会自动重试。修改校准文件本身不会使已成功的工作流缓存失效。

**连线。** `image` 必须连接与 `crop_box` 处于同一像素坐标系的完整原图，不能连接裁切后的局部图。

```text
加载原图 IMAGE
    ├── SAM3.1 选区及上游取框 → crop_box: BOX
    └── 完整原图 IMAGE

完整原图 IMAGE + 单个 BOX → Photoshop 对象选择 → MASK → 下游蒙版预览、合成、抠图或保存
```

SAM3.1 属于用户已有的上游工作流，MediaToolkit 不提供或安装 SAM3.1。当前接口要求 BOX 单值；尚未验证任意 SAM3.1 节点均可直接连接本节点，请按[手动验收清单](docs/手动验收清单.md#photoshop-对象选择)核对实际使用的上游节点。

**坐标。** 当前约定为 `[x1, y1, x2, y2]`：原图左上角为原点，使用原图像素坐标，右下端点不包含在框内，仅支持单图单框。例如原图 6570×4380、BOX `[1406, 935, 5166, 3351]` 对应原库 BBox `left=1406, top=935, width=3760, height=2416`；转换由节点自动完成，无需额外坐标转换节点。尚未核实的上游端点定义不作保证。

**输出与临时文件。** 返回 ComfyUI 标准 MASK，全尺寸 `[1,H,W]`，白色为选中区域，保留灰度软边缘和框外选区；不自动保存到永久 `output` 目录，需要永久保存时连接下游，例如 `MASK → MaskToImage → SaveImage`。每次实际执行会在 `<ComfyUI temp>/mediatoolkit-ps-随机后缀/` 下写入临时工作目录，其中可能包含 `input.png`、`selection-mask.png`、`selection-status.json` 和 `.ps-bbox-runs/`。正常成功后节点读取 MASK 并清理本次临时目录；MASK 已在内存中，临时文件删除不影响下游使用。调用原库之后出现失败、取消、待清理状态或清理异常时，可能保留工作区与诊断文件；保留目录可能包含原图，应在确认相关任务结束后人工处理。更多限制见[已知问题](docs/已知问题.md#photoshop-对象选择)，专机验收步骤见[手动验收清单](docs/手动验收清单.md#photoshop-对象选择)。

### 远程请求与密钥

- **排队前**先检查上游。[加载 PSD 文件](docs/已知问题.md#psd-文件与图层)可能触发下游重复执行。[提示词批量队列](docs/已知问题.md#流程与图像)在总数为 0 时仍会输出一条文本。

- **API 图像生成**会将提示词和参考图发给配置的服务。失败或断线时也可能已计费，重试前先查看状态输出。用基准图匹配比例时，更换基准图可能导致重新请求，即使匹配出的比例相同。
  - 更新后重启 ComfyUI 并强制刷新浏览器。核对 Base URL 后，在 API Key 栏只粘贴密钥并确认。扩展会把密钥提交给宿主并显示全遮罩，远程访问请使用可信 HTTPS 连接。
  - 密钥只缓存在后端进程内存中。同一标签页刷新可复用，重启 ComfyUI 或更换地址后需重填。同一工作流、节点和地址只保留最新绑定，在另一标签页重填后，原标签页需要重新输入。仅默认 API易 Gemini 留空时可使用预设的 `APIYI_API_KEY`。
  - 重新导出 API 格式后，直填栏为 `"api_key": ""`。外部调用只需在提交前赋值，例如 `workflow["180"]["inputs"]["api_key"] = your_key`，将 `180` 换成实际节点编号。`base_url` 沿用工作流中的值。
  - 旧版 `api_key_store.json` 不再读写。旧导出、图片和上游文本节点仍可能含有明文，分享前请检查。已经暴露的密钥请撤销并换新。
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
