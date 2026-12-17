# Node Package Specification

## Purpose

定义节点注册、Schema 契约、生成文档与依赖边界：59 个原生 V3 节点通过 ComfyExtension 注册（49 个 CHW 来源 + 9 个 HAIGC-PSD 来源 + 1 个原生新增 API 图像生成），冻结的输入输出与数值语义不被重构破坏，可选依赖缺失时按节点给出明确错误。

## Requirements

### Requirement: V3-only registration

系统 SHALL 仅通过 `ComfyExtension` 与 `comfy_entrypoint` 注册节点，不定义 `INPUT_TYPES`、`RETURN_TYPES`、`NODE_CLASS_MAPPINGS` 等 V1 结构，也不向 `sys.path` 注入项目目录。节点总数为 59（49 CHW + HAIGC-PSD 9 + 原生新增 1）。

#### Scenario: Host loads the pack

- **WHEN** ComfyUI 调用 `comfy_entrypoint`
- **THEN** 返回 `MediaToolkitExtension`，`get_node_list` 恰好列出 59 个类且与 `extension.py` 的 `NODE_CLASSES` 一致

#### Scenario: No V1 compatibility layer

- **WHEN** 静态扫描根入口、`extension.py`、`nodes/`、`core/`（含 `nodes/psd/` 与 E-09 路由代码）
- **THEN** 不存在 V1 注册字典、旧 ID 别名、`print` 或 `sys.path` 修改

### Requirement: Frozen node registry

运行注册 ID 集合 SHALL 等于 `resources/schema_manifest.json` 的 59 个唯一 ID。迁移映射 `resources/node_manifest.json` 只包含 58 个旧来源节点。首次发布后保持 ID 稳定（E-01）。HAIGC 来源的 9 行通过 `legacy_source` 指向第二冻结源目录，并携带 `input_id_map`（旧中文输入名 → 新英文输入 id）。

#### Scenario: Manifest parity

- **WHEN** 对比运行期 `NODE_CLASSES` 与 `node_manifest.json`
- **THEN** 迁移映射新 ID 是注册集合的子集，差集恰为 `MediaToolkit_GenerateImageByAPI`。两集合各自无重复，不伪造旧 ID 或映射

#### Scenario: Old IDs are not registered

- **WHEN** 检查 `get_node_list` 与 `resources/node_manifest.json`
- **THEN** 旧 CHW、HAIGC 与 Relay ID 不出现在运行注册中，转换器仅处理既有映射，不自动转换 Relay 工作流

### Requirement: Schema contract fields

每个节点 SHALL 声明中文 `display_name` 与 `description`、每个输入输出的中文 tooltip、与冻结契约一致的输入顺序/可选性/默认值/范围/枚举、输出类型与槽位、输出根与 list 标志；已批准例外（E-01～E-06、E-09 范围内的前端与路由）除外。V3 输入 id 为英文标识符，与冻结契约的旧中文输入名经 manifest `input_id_map` 对齐比对。原生新增节点 SHALL 按 api-image-generation 规格测试其独立契约；新节点有自己独立的测试，不跳过任何旧契约断言。

#### Scenario: Contract test passes

- **WHEN** 运行 `tests/integration/test_native_schemas.py`
- **THEN** 49 个 CHW Schema 与 `legacy_contracts.json` 逐字段一致；9 个 HAIGC Schema 与 `haigc_contracts.json` 逐字段一致（input id 经 `input_id_map` 映射），描述与 tooltip 覆盖全部字段；原生新增节点遍历 Schema、动态分支和生成的帮助后名称、说明、各分支输入输出和选项提示完整

#### Scenario: Runtime input validation

- **WHEN** 通过连线或 API 传入非法参数（类型错误、越界、未声明枚举）
- **THEN** 节点抛出带中文说明的 `ValueError`，不静默选择其他算法

#### Scenario: Host list wrapping unwrapped before validation

- **WHEN** `is_input_list=True` 节点在宿主 `INPUT_IS_LIST` 下执行，widget 标量（STRING/COMBO/INT/FLOAT/BOOLEAN）以 `[值]` 包装形态到达 execute
- **THEN** 节点先解包 widget 标量再进入 schema 校验，合法填写正常执行；不解包直接校验导致「XX必须是文本」等恒误报属缺陷

### Requirement: API image generation node contract

原生新增节点 `MediaToolkit_GenerateImageByAPI`（显示名「API 图像生成」，分类 `MediaToolkit/图像`）SHALL 按 api-image-generation 能力规格运行：四种协议按唯一选项构造请求并解析终稿；生成张数和最大并发数独立，完成后动态补位；参考图按端口编号、列表次序与批内次序稳定展开（上限 14）；部分成功保留成图并按原编号升序逐张输出各自原尺寸图像。D1 未决时保留宿主普通缓存，不得隐式开启重复计费。

#### Scenario: New native node coverage

- **WHEN** 遍历新增原生节点的 Schema、动态分支和生成的帮助
- **THEN** 中文名称、说明、各分支输入输出和选项提示完整，顺序、默认值与张数边界可验证；新节点有自己独立的测试，不跳过任何旧契约断言

### Requirement: Optional dependencies degrade explicitly

可选库（colour-science、safetensors、torchvision、PyAV、psd-tools、pytoshop 等）缺失时，系统 SHALL 仍注册全部 59 个节点，仅让相关功能给出明确错误；不得导入时安装、下载或静默降级。pytoshop 与 psd-tools SHALL 为执行时惰性导入，不进入 `requirements.txt`。

#### Scenario: Cold start without optional libraries

- **WHEN** 屏蔽可选库（含 psd_tools 与 pytoshop）后导入扩展
- **THEN** 59 个 Schema 可发现；PSD 读写节点执行时明确失败而非伪造结果；BiRefNet 加载明确失败而非返回伪造模型

### Requirement: PSD layer protocol stays frozen

PSD 图层数据协议 SHALL 与旧 HAIGC 实现逐键一致：图层 dict 固定键（`__haigc_layer_uid`、`image`、`mask`、`name`、`opacity`(0-255)、`blend_mode`(原样字符串)、`x`、`y`、`width`、`height`）、分支性可选键（`batch_index`、`layer_order`）与批次哨兵 dict 形状（`__haigc_psd_layer_batches__` 键）原样保留；PSD_LAYERS 值保持「扁平列表 | 批次哨兵 dict」二形联合；间隔层（spacer）键集原样（无 batch_index/layer_order）。已登记的冻结缺陷旧行为保持兼容，不是永久产品目标；修复须通过独立缺陷规格变更并更新对应回归。

#### Scenario: Layer dict round-trip

- **WHEN** BuildPSDLayers 输出经 CombineUnits 再输入 SavePSD
- **THEN** 图层 dict 键集、哨兵形状与旧实现一致，SavePSD 能按 uid 去重并按 batch_index 分组

#### Scenario: Frozen defect behavior

- **WHEN** LayerIterator 收到损坏的图层信息 JSON、JSON 对象元数据或缺失元数据，或 CombineUnits 处理带单元内偏移的图层
- **THEN** LayerIterator 不裁剪并按原顺序逐张输出，CombineUnits 单元内 x/y 归零；上述为已登记的冻结行为，修复须通过独立缺陷规格变更

#### Scenario: IteratePSDLayers accepted metadata contract

- **WHEN** LayerIterator（`MediaToolkit_IteratePSDLayers`）收到有效 JSON 数组元数据且 `width`/`height` 小于对应图像尺寸
- **THEN** 按各自元数据宽高裁剪并保留左上角像素，多图层按各自元数据对应；经 LoadPSD 真实文件直连（完整原图层 / 按 PSD 原位置）时元数据尺寸等于实际输出张量尺寸，图层数量、顺序、尺寸与像素保持不变

### Requirement: HAIGC legacy contracts from second source

冻结契约 SHALL 支持第二来源：`tools/freeze_legacy_contracts.py` 支持 `--manifest` 与 `--output` 参数且默认行为不变；`tests/fixtures/haigc_contracts.json` 冻结 9 个 HAIGC 节点的完整 V1 契约；契约测试按 manifest 分组消费两个 fixture，不改既有 49 条 CHW 冻结值。

#### Scenario: Freeze from HAIGC source

- **WHEN** 以 `Comfyui-HAIGC-PSD` 为源目录、扩展 manifest 运行冻结工具
- **THEN** 生成含 9 条 HAIGC 契约的 fixture，每条含 inputs/outputs/output_root/input_list/output_list/function/old_widget_ids

#### Scenario: CHW baseline untouched

- **WHEN** 对比 `legacy_contracts.json`
- **THEN** 既有 49 条记录字节不变

### Requirement: E-09 PSD upload routes and frontend

扩展 SHALL 注册 PSD 分块上传路由并附带前端按钮（新例外 E-09）：`extension.py` 提供 `register_psd_upload_routes(server_app)`，在宿主 `comfy_entrypoint` 生命周期内由 PromptServer 注册；分块上传协议（init/chunk/finish）目标目录为 `folder_paths.get_input_directory()/input_psd/`；init/chunk/finish 全路径强制 `.psd` 后缀与文件名净化；上传会话带 TTL 过期清理；错误响应不回显内部异常细节；aiohttp body 上限调整为 100GB。前端 `web/psd_upload.js` 提供 SavePSD 下载按钮与 LoadPSD「选择PSD文件」按钮（serialize=false，不写入工作流 JSON，不新增节点控件）。

#### Scenario: Chunked upload rejects non-PSD

- **WHEN** init 或 legacy 上传携带非 `.psd` 文件名
- **THEN** 返回 400 中文错误，不落盘任何文件

#### Scenario: Upload session TTL cleanup

- **WHEN** 上传会话超过过期时间未被完成
- **THEN** 其临时目录与缓存条目在后续请求触发时被清理

#### Scenario: Error responses stay generic

- **WHEN** 上传处理发生内部异常
- **THEN** 响应正文仅含通用中文错误与状态码，不包含服务器路径或堆栈细节

#### Scenario: Frontend buttons do not alter schemas

- **WHEN** 加载 `web/psd_upload.js` 并新建 SavePSD/LoadPSD 节点
- **THEN** 仅追加 serialize=false 的按钮，Schema、输入输出与工作流 JSON 不变

### Requirement: Generated help stays in sync

节点帮助与 `resources/schema_manifest.json` SHALL 由 `tools/export_node_help.py` 从 Schema 生成，生成结果是唯一参数说明副本。

#### Scenario: Regeneration is stable

- **WHEN** Schema 未变时重跑生成器
- **THEN** `docs/nodes/*.md` 与 `schema_manifest.json` 字节不变

### Requirement: Test host isolation

测试宿主目录 SHALL 每进程独立（`tempfile.mkdtemp`），不得跨进程残留测试文件或污染生成的文件选项。

#### Scenario: No cross-run residue

- **WHEN** 运行测试套件后独立执行 `tools/export_node_help.py`
- **THEN** 生成的文件选项中不包含测试产生的临时文件

### Requirement: SavePSD custom output path

保存PSD文件节点 SHALL 提供可选 STRING 输入 `output_path`：留空时沿用宿主 output 目录与官方越界校验（现状不变，PSD 与 PNG 预览同目录生成）；非空时按用户指定路径直接保存（`os.path.normpath` 后使用，目录不存在则创建，支持 `%date`/`%time` 变量替换，多批次共用同一路径），并且 SHALL NOT 渲染或写入 PNG 预览，UI `images` 仅含 PSD 条目。路径创建失败 SHALL 抛出中文错误。该行为为用户 2026-12-13 确认的有意安全边界放宽（方案 1，与 LoadPSD 读取侧对称），前端下载按钮对自定义路径文件不可用属已知限制；不生成预览为用户 2026-12-14 决定（大预览 PNG 累积导致前端卡顿）。

#### Scenario: Empty path keeps host output directory

- **WHEN** `output_path` 留空执行保存
- **THEN** PSD 与 PNG 预览写入宿主 output 目录，行为与既有契约一致（含越界拦截）

#### Scenario: Custom path saves outside output directory

- **WHEN** `output_path` 填写 `D:\PSD输出`、`\\NAS\share\psd` 或 `/mnt/nas/psd` 等绝对路径并执行
- **THEN** 目录不存在时被创建，仅 PSD 写入该目录，不生成 PNG 预览，不受 output 目录限制

#### Scenario: Multi-batch custom path writes one PSD per batch without preview

- **WHEN** `output_path` 非空且图层输入为批次哨兵字典
- **THEN** 每个批次写出一个 PSD，均不生成 PNG 预览

#### Scenario: Date-time variables expand

- **WHEN** `output_path` 包含 `%date` 或 `%time`
- **THEN** 分别替换为 YYYY-MM-DD 与 HH-MM-SS 后再落盘

#### Scenario: Uncreatable path fails explicitly

- **WHEN** `output_path` 指向无法创建的位置（如权限不足）
- **THEN** 节点抛出带中文说明的错误，不静默回退到 output 目录

#### Scenario: Contract test exemption

- **WHEN** 契约测试比对 SavePSD 的输入清单
- **THEN** `output_path` 作为新增可选输入被列入豁免清单，不影响其余逐字段比对
