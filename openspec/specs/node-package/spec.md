# Node Package Specification

## Purpose

通过 ComfyExtension 注册 62 个原生 V3 节点，保留 58 条旧来源迁移映射（49 个 CHW、9 个 HAIGC-PSD）。另有 API 图像生成、Photoshop 对象选择、Gemini 图像尺寸适配与 Gemini 画面比例匹配 4 个原生新增节点。保持已发布的输入输出与数值契约，可选依赖缺失时按节点给出明确错误。

## Requirements

### Requirement: V3-only registration

系统 SHALL 仅通过 `ComfyExtension` 与 `comfy_entrypoint` 注册节点，不定义 `INPUT_TYPES`、`RETURN_TYPES`、`NODE_CLASS_MAPPINGS` 等 V1 结构，也不向 `sys.path` 注入项目目录。节点总数为 62（49 CHW + HAIGC-PSD 9 + 原生新增 4）。

#### Scenario: Host loads the pack

- **WHEN** ComfyUI 调用 `comfy_entrypoint`
- **THEN** 返回 `MediaToolkitExtension`，`get_node_list` 恰好列出 62 个类且与 `extension.py` 的 `NODE_CLASSES` 一致

#### Scenario: No V1 compatibility layer

- **WHEN** 静态扫描根入口、`extension.py`、`nodes/`、`core/`（含 `nodes/psd/` 与 E-09 路由代码）
- **THEN** 不存在 V1 注册字典、旧 ID 别名、`print` 或 `sys.path` 修改

### Requirement: Frozen node registry

运行注册 ID 集合 SHALL 等于 `resources/schema_manifest.json` 的 62 个唯一 ID。迁移映射 `resources/node_manifest.json` 只包含 58 个旧来源节点。首次发布后保持 ID 稳定（E-01）。HAIGC 来源的 9 行通过 `legacy_source` 指向第二冻结源目录，并携带 `input_id_map`（旧中文输入名 → 新英文输入 id）。

#### Scenario: Manifest parity

- **WHEN** 对比运行期 `NODE_CLASSES` 与 `node_manifest.json`
- **THEN** 迁移映射新 ID 是注册集合的子集，差集恰为 `MediaToolkit_GenerateImageByAPI`、`MediaToolkit_PhotoshopObjectSelection`、`MediaToolkit_ResizeImageForGemini` 和 `MediaToolkit_MatchGeminiAspectRatio`。两集合各自无重复，不伪造旧 ID 或映射

#### Scenario: Old IDs are not registered

- **WHEN** 检查 `get_node_list` 与 `resources/node_manifest.json`
- **THEN** 旧 CHW、HAIGC 与 Relay ID 不出现在运行注册中，转换器仅处理既有映射，不自动转换 Relay 工作流

### Requirement: Schema contract fields

每个节点 SHALL 声明中文 `display_name` 与 `description`、每个输入输出的中文 tooltip、与冻结契约一致的输入顺序/可选性/默认值/范围/枚举、输出类型与槽位、输出根与 list 标志；已批准例外（E-01～E-06、E-09 范围内的前端与路由）除外。V3 输入 id 为英文标识符，与冻结契约的旧中文输入名经 manifest `input_id_map` 对齐比对。API 图像生成节点 SHALL 按 api-image-generation 规格测试其独立契约，不跳过任何旧契约断言。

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

`MediaToolkit_GenerateImageByAPI`（显示名「API 图像生成」，分类 `MediaToolkit/图像`）SHALL 作为原生 V3 节点注册；其输入输出、协议分支、并发与缓存、凭据、失败和输出行为以 [api-image-generation 规格](../api-image-generation/spec.md) 为唯一行为来源，本规格不重复断言。

#### Scenario: New native node coverage

- **WHEN** 遍历 API 图像生成节点的 Schema、动态分支和生成的帮助
- **THEN** 中文名称、说明、各分支输入输出和选项提示完整，顺序、默认值与张数边界可验证；该节点契约由 api-image-generation 规格与独立回归测试覆盖

### Requirement: Optional dependencies degrade explicitly

系统 SHALL 在 `requirements.txt` 和 `pyproject.toml` 的 `project.dependencies` 中一致声明 PSD 读写依赖，不再单列 `psd` 可选组。pytoshop、psd-tools 与 ps_select 仍 SHALL 在执行时惰性导入。Photoshop 专机依赖 ps-select 和 pywin32 不进入默认依赖。缺少 PSD 读写库或可选库时，系统 SHALL 仍注册全部 62 个节点，仅让相关功能明确报错，不在导入时安装、下载或静默降级。

#### Scenario: Default installation includes PSD support

- **WHEN** 比较源码安装清单和标准包的默认依赖
- **THEN** 两者均包含 `psd-tools>=1.9,<2`、`pytoshop>=1.2,<2` 和 `six>=1.16,<2`，无需选择额外分组

#### Scenario: Cold start without optional libraries

- **WHEN** 屏蔽 PSD 读写库和可选库（含 ps_select 和 pywin32）后导入扩展
- **THEN** 62 个 Schema 可发现，PSD 读写失败时指明缺失的库，提示用 ComfyUI 的 Python 安装节点包的 `requirements.txt` 并重启
- **AND** BiRefNet 加载明确失败，Photoshop 对象选择仅执行时报告缺失运行条件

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

扩展 SHALL 注册 PSD 分块上传路由并附带前端按钮（例外 E-09）：`extension.py` 提供 `register_psd_upload_routes(server_app)`，在宿主 `comfy_entrypoint` 生命周期内由 PromptServer 注册；分块上传协议（init/chunk/finish）目标目录为 `folder_paths.get_input_directory()/input_psd/`；init/chunk/finish 全路径强制 `.psd` 后缀与文件名净化；上传会话带 TTL 过期清理；错误响应不回显内部异常细节；aiohttp body 上限调整为 100GB。前端 `web/psd_upload.js` 提供 SavePSD 下载按钮与 LoadPSD「选择PSD文件」按钮（serialize=false，不写入工作流 JSON，不新增节点控件）。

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

保存PSD文件节点 SHALL 提供可选 STRING 输入 `output_path`：留空时沿用宿主 output 目录与官方越界校验（PSD 与 PNG 预览同目录生成）；非空时按用户指定路径直接保存（`os.path.normpath` 后使用，目录不存在则创建，支持 `%date`/`%time` 变量替换，多批次共用同一路径），并且 SHALL NOT 渲染或写入 PNG 预览，UI `images` 仅含 PSD 条目。路径创建失败 SHALL 抛出中文错误。该行为是有意的安全边界放宽（与 LoadPSD 读取侧对称）；前端下载按钮对自定义路径文件不可用属已知限制；不生成预览以避免大预览 PNG 累积导致前端卡顿。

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

### Requirement: NB-01 Package dependency checks

离线检查 SHALL 识别核心模块显式依赖本包节点或注册入口、节点模块导入其他节点模块，以及节点直接执行其他节点 execute 的情况。检查范围为本包运行代码（`__init__.py`、`extension.py`、`nodes/`、`core/`），不限制测试调用；仅约束可静态判定的依赖关系，不设文件行数、函数行数或目录层级限制，不全面禁止 core 引用 ComfyUI SDK、宿主路径或宿主中断接口。

#### Scenario: Detect reverse imports and direct calls

- **WHEN** 在隔离的源码样例中分别加入核心模块对本包节点、`extension` 的导入，一个节点模块对另一个节点模块的导入，以及一个节点通过类名或导入别名直接调用另一节点的 `execute`
- **THEN** 每项违规均被定位到源文件、行号及目标，包内相对导入、绝对包名导入与函数内导入同样生效

#### Scenario: Allow legitimate host adapters

- **WHEN** 扫描注册入口导入节点、核心模块声明 SDK 自定义类型或读取传入类 Schema、服务访问宿主路径与中断接口、两个节点调用同一普通函数、普通对象的同名 `execute` 方法、节点模块内私有 helper
- **THEN** 上述行为不产生依赖违规

#### Scenario: Actual package passes the check

- **WHEN** 对本包运行同一静态检查
- **THEN** 报告零个违规

### Requirement: NB-02 Stable workflow surface

节点包的注册、接口与执行方式 SHALL 保持现有工作流可观察契约，缓存钩子、隐藏值声明、输出根与生成文档不得漂移。

#### Scenario: Compare the registered package with the baseline

- **WHEN** 在相同固定 SDK 环境中对照 `tests/fixtures/legacy_contracts.json`、`tests/fixtures/haigc_contracts.json`、`resources/node_manifest.json` 与节点注册、Schema 及导出结果
- **THEN** 62 个 ID 唯一，包含原有 61 个 ID 和新增的 `MediaToolkit_MatchGeminiAspectRatio`（58 个迁移节点 + 4 个原生新增），58 条迁移映射、两份旧来源冻结契约保持不变
- **AND** 原有 61 个节点的输入输出顺序、类型、动态字段、默认值、可选性、列表标志、隐藏值、输出根及缓存标志不变，同一版 Schema 重导出的帮助、Schema 清单与迁移映射文档和仓库产物逐字节一致。行为修复只允许对应节点的说明文字随规格同步

#### Scenario: Preserve cache hooks and hidden declarations

- **WHEN** 检查 62 个节点类的缓存钩子、`not_idempotent` 与最终化 `hidden` 声明
- **THEN** 在类 `__dict__` 中定义 `fingerprint_inputs` 的节点恰为 LoadImageByFolderIndex、ListSubfolders、LoadRGBAImage、OverlayLogoFromFile、SelectVideoWithConfirmation、PromptBatchQueue、LoadPSD 七个；SelectVideo 每次返回不同随机值且不依赖已求值上游输入；PromptBatchQueue 的稳定指纹覆盖全部十个输入；其余按文件或目录身份计算
- **AND** `not_idempotent` 为真的节点恰为三个 H3 提交节点、FetchH3Regeneration、SelectVideoWithConfirmation；最终化 hidden 保持：三提交节点 `[PROMPT, UNIQUE_ID, EXTRA_PNGINFO]`、FetchH3Regeneration `[PROMPT, EXTRA_PNGINFO]`、SelectVideoWithConfirmation `[UNIQUE_ID, EXTRA_PNGINFO]`、GenerateImageByAPI `[UNIQUE_ID]`、SavePSD `[PROMPT, EXTRA_PNGINFO]`（输出节点的 PROMPT/EXTRA_PNGINFO 由 SDK finalize 自动追加）；保留 UNIQUE_ID 声明不做推测性清理
- **AND** 固定 SDK 缓存签名对 `not_idempotent=True` 节点（三提交、FetchH3Regeneration、SelectVideoWithConfirmation）把 node_id 并入签名；该 SDK 的 `include_unique_id_in_input` 对 V3 hidden 元组返回 False，`UNIQUE_ID` 声明不额外改变签名（GenerateImageByAPI 签名无 node_id）；`PROMPT` 不是签名输入

#### Scenario: Register and build layers without PSD libraries

- **WHEN** 屏蔽 `psd_tools` 和 `pytoshop` 后导入节点包，用有效图像构建图层并尝试写出 PSD
- **THEN** 全部节点仍能注册，图层构建成功，缺少写入库时保存明确失败，不返回成功产物或自动安装依赖

### Requirement: NB-03 Independently testable PSD layer construction

图层构建 SHALL 能直接接收来源数据、掩码与布局设置并返回既有图层协议。相同输入经节点处理后 SHALL 得到等价结果，构建过程不查询输出目录、不写文件、不调用保存节点。

#### Scenario: Preserve positive and negative spacing

- **GIVEN** 两个单帧 RGB 张量 A、B 按普通列表传入，宽高分别为 3×4、5×2，所有单元合成、向下、关闭匹配上一层大小，间隔颜色为红色
- **WHEN** 间距为 2
- **THEN** 两个图层的 y 坐标为 0 和 6，中间恰有一层位于 y=4、高度为 2 的红色间隔层，无 `batch_index`
- **WHEN** 间距改为 -1
- **THEN** 第二个图层从 y=3 开始，无间隔层

#### Scenario: Preserve the distinction between named and plain sources

- **GIVEN** 同样尺寸的 A、B，所有单元合成、向下、间距为 0，开启匹配上一层大小
- **WHEN** 分别传入普通列表和由「多图串联输入」生成的带名称序列「甲」「乙」
- **THEN** 普通列表的第二层保持 5×2，带名称序列的第二层为 3×1，两者第二层均从 y=4 开始
- **AND** 带名称序列保留「甲」「乙」的顺序；保留两条缩放路径的既有差异，不统一

#### Scenario: Preserve grouping and mask correspondence

- **GIVEN** 单个 RGB 张量包含宽 3、高 4 的黑白两帧，掩码分别为全 0.25 与全 0.75，向下排列、间距为 0
- **WHEN** 分别使用「所有单元合成」「批次展开为图层」「单个单元合成」
- **THEN** 前两种返回扁平列表，第三种返回含两个批次的哨兵字典。黑帧对应 0.25，白帧对应 0.75。名称、透明度、分组键的存在性及取值与基线相同
- **AND** 追加多来源多批次、掩码数量不足及叠加、向左、向右、向上的对照样本，保持现有缩放、索引回退与坐标规则

#### Scenario: Preserve multi-source, layout, and alias behavior

- **GIVEN** 多来源多批次（两个 4D 批次张量）、不同尺寸图层的普通列表、带名称序列，以及所有 `layout_mode` 与正负间距
- **WHEN** 以三种批次模式调用 BuildPSDLayers；非声明模式别名按现有 COMBO 校验拒绝
- **THEN** 图层名称、x/y/width/height、`batch_index`/`layer_order`（含多来源与单来源多批次互换的已登记冻结缺陷值；修复须通过独立缺陷变更）、间隔层名称跳号与坐标、缩放结果、掩码索引回退（批次不足回退第 0 项）均与基线一致
- **AND** 间隔层坐标在批次路径与通用路径的代数等价性保持；来源与模式的缩放差异按分支保留（普通列表在「所有单元合成」不缩放、在「批次展开为图层」按 `match_previous_size` 缩放；带名称序列在「所有单元合成」按 `match_previous_size` 缩放、在「单个单元合成」保持原尺寸）；多来源多批次在「所有单元合成」不插入间隔层、在「批次展开为图层」按 spacing 插入间隔层

### Requirement: NB-04 Inspectable PSD save preparation

保存前的图层整理 SHALL 能在未打开文件、未构造编码器时验证每批的来源、去重、顺序与分组。保存服务 SHALL 保留受支持的每个媒体和图层来源。扁平图层与批次哨兵混合时，服务 SHALL 将扁平图层分配给每个输出批次，再在各批次内独立去重。保留标量、单一背景和其他节点的解包规则。

#### Scenario: Distinguish a host list from a tensor batch

- **GIVEN** 同尺寸红、蓝单帧 A、B 和不透明度 0.25、0.75 的掩码 M、N，无批次哨兵
- **WHEN** 分别传入宿主列表 `image=[A,B], mask=[M,N]` 和单个拼批张量的包装 `image=[cat(A,B)], mask=[cat(M,N)]`
- **THEN** 两者都生成一个 PSD。准备阶段及真实回读均有两层，记录顺序为图层1 蓝色 alpha 191、图层2 红色 alpha 63，RGB 及掩码逐像素对应
- **AND** 无掩码、单掩码广播及已支持的张量短掩码回退保持 NB-05。新增的多来源掩码按来源配对，各来源内逐帧对应，单张可广播。无法确定配对时写入前给出中文错误

#### Scenario: Preserve heterogeneous and named sequences

- **WHEN** 无哨兵时先后输入异尺寸单帧、多帧来源，或带有平行名称的序列
- **THEN** 帧按来源再按帧序展开，再沿用图像层逆序。每帧保留原尺寸、像素和名称，带名多帧保留编号后缀，未命名按现有图层数量续编。不得要求各来源可直接拼为同尺寸张量

#### Scenario: Preserve single-layer input and identity-based deduplication

- **WHEN** 将只有一个图层的扁平列表经宿主包装后交给保存节点
- **THEN** 保留该图层，不能将图层字典当成列表再次解包
- **WHEN** 同一保存单元中两层具有相同的非空 UID，另一层具有不同 UID 但像素相同
- **THEN** 重复 UID 只保留第一次出现的层，不同 UID 的层仍保留。无 UID 时保持基线的对象身份与字段比较规则

#### Scenario: Preserve multi-source merge and ordering

- **GIVEN** F 为一个扁平图层，S 为含两批图层 B0、B1 的哨兵，各 UID 不同
- **WHEN** 以 `[[F],S]`、`[[[F],S]]`、`[[F,S]]` 三种包装分别传给保存节点，再交换来源顺序验证
- **THEN** 每次均输出两份 PSD。两批在去重前按来源顺序分别含 F、B0 和 F、B1，交换时相应换序。按原规则分组和编码，逐文件核对层名、像素、坐标和 UI 顺序。单份文件内去重，不跨批次去重
- **AND** 多来源中扁平来源各自按最小 x/y 平移，原有整数层序加 `item_idx * 10000`。缺省层序沿用原有分支条件。哨兵坐标不随扁平层平移，输入字典不被改写

#### Scenario: Isolate common layers and deduplicate within each file

- **GIVEN** 扁平来源依次含 Logo、水印，哨兵的两批分别含产品 A、产品 B，四层 UID 各不相同
- **WHEN** 在第一批产品层后追加一个与公共 Logo 同 UID 但像素不同的图层，再以扁平来源在前、哨兵在后的顺序准备并保存
- **THEN** 只生成两份 PSD，各含一个公共 Logo、一个水印和各自的产品层。第一批保留先出现的公共 Logo，第二批仍保留该 Logo。两个文件均无另一批的产品层，公共层不单独生成文件
- **AND** 准备阶段对一批公共层副本的坐标调整不改变另一批或调用方的图层字典。共享图像与掩码保持 NB-05 的只读输入语义
- **WHEN** 仅传入这两个扁平图层
- **THEN** 生成一份含 Logo 和水印的 PSD

#### Scenario: Bound media assignment before writing

- **WHEN** 多个哨兵批次数不同，或哨兵同时收到新增的多个媒体来源
- **THEN** 哨兵按索引对齐，输出批次数取最大值，缺席的哨兵不贡献层。新多来源媒体可按一份广播或每批一份分配。已有单张量、单个普通图像序列、单元素包装中的单个多帧张量及单个带名序列沿用现有切片与回退
- **AND** 新组合有无法分配的来源时，在创建目录、编码和写入前以中文 ValueError 指明端口、来源数和目标批数，不产生部分产物。其他编码或写入失败仍按 NB-05 处理

#### Scenario: Preserve single-source host wrappers without multi-source transforms

- **GIVEN** 单个扁平来源 `rows=[L2,L1]`（坐标非零、带 `batch_index`、无 `layer_order`）与单个批次哨兵 `S={key:[rows]}`，另有独立原点图像
- **WHEN** 分别以 `[rows]`、`[[rows]]`、`[S]`、`[[S]]` 交给保存节点
- **THEN** 四种输入都保留原始画布尺寸、图层坐标、缺省字段、文件命名与编码前层顺序，真实回读均先 L2 后 L1 再原点图像；输入字典不变
- **AND** 只有有效载荷确有多个图层来源时才应用扁平来源平移与 `item_idx * 10000` 层序偏移；`[[F],S]`、`[[[F],S]]`、`[[F,S]]` 及交换顺序仍按公共层广播规则处理，不递归拍平更多包装

#### Scenario: Distinguish an ordinary single image sequence from independent sources

- **GIVEN** 红、蓝两张单帧图 A、B 与由 0.25、0.75 组成的单个掩码张量 M
- **WHEN** 分别向保存节点传入单个普通序列 `image=[[A,B]]` 和两个独立来源 `image=[A,B]`，并各自配 3 个目标批次
- **THEN** 普通序列按目标索引取图，三份 PSD 依次为红 alpha 63、蓝 alpha 191、红 alpha 63，第三批回退首项；两个独立来源与 3 个批次无法配对时在写入前以中文 ValueError 指出图像端口、来源数和批次数，不创建目录
- **AND** 普通序列的目标批次数少于序列项数时同样在写入前拒绝，不沿用旧实现截掉后续图像的静默结果；单张量、带名序列、无哨兵多帧命名、短掩码回退及多来源逐批分配规则不变

#### Scenario: Preserve single-element multi-frame sequence slicing in sentinel batches

- **GIVEN** 一个含红、蓝两帧的多帧张量 X 与对应 0.25、0.75 掩码
- **WHEN** 在批次哨兵路径分别传入 `[X]`、`[[X]]`、`[NamedImageList([X])]` 并按三个输出批次保存
- **THEN** 三个文件依次只有一张图像层，alpha 分别为 63、191、63；前两批按帧切分，第三批回退首帧
- **AND** 无哨兵时带名序列仍保留 `.names` 与多帧名称后缀

#### Scenario: Validate every output batch before creating files

- **WHEN** 批次哨兵有多个输出批次，且新增多来源媒体在任一批出现空掩码、空图像帧、图像与掩码空间尺寸不一致，或单个掩码广播到异尺寸图像来源而无法兼容
- **THEN** 在创建输出目录、调用编码器和写入任何文件前抛出中文 ValueError，指明端口与批次或来源定位；不产生输出目录、编码器调用或部分文件
- **AND** 单张图像来源只有一帧却配有多张掩码且无法确定配对时，同样在写入前报错，不静默忽略多余掩码；哨兵按批次逐一分配图像的既有合法形式保持可用
- **AND** 真实编码、磁盘写入或预览失败仍保留 NB-05 的部分产物与异常传播行为，不以写盘后删除补救

#### Scenario: Reject unassigned common layers without target batches

- **GIVEN** 扁平公共图层与批次哨兵混合，哨兵的目标批次列表为 `[]`，无论来源顺序如何
- **WHEN** 调用保存
- **THEN** 在创建目录与写入前抛出提及图层端口的中文 ValueError，不静默丢弃公共层
- **AND** `[[], []]` 表示两个可接收公共层的目标批次；其他哨兵存在有效目标批次时仍按最大批次数广播公共层

#### Scenario: Reject unrecognized nested layer sources

- **WHEN** 混合图层来源中含有无法识别的嵌套图层来源，或扁平来源、混合列表、单哨兵及多哨兵批次中含有非法图层项，包括任意路径中 `image` 不是张量的图层
- **THEN** 在去重、创建目录、计数、编码和写入前抛出中文 ValueError，指出图层端口、来源或批次及项位置，不静默跳过或无条件递归拍平；既有的单层包装、多扁平来源与哨兵包装继续有效
- **AND** 保持 NB-05 既有真实编码异常：`opacity`、非法 `mask`、`bfloat16`、`requires_grad` 等输入仍由原编码阶段传播，不统一捕获或提前改写；共享 `is_layer_dict` 与其他节点语义不变

#### Scenario: Prepare image-mask pairing and batch order without writing

- **GIVEN** 同尺寸红、蓝两帧 RGB 张量与 0.25、0.75 掩码，以及带 `batch_index`/`layer_order` 的 A、B、C、D 图层
- **WHEN** 执行保存准备而不打开文件或构造编码器
- **THEN** 图像派生图层按逆序帧与翻转后的对应掩码配对并保留名称与索引回退；层序与批次分组按 `layer_sort_key`（优先 `layer_order`，否则名称中第一段数字，否则为 0）升序准备编码，按 `batch_index` 升序分组，无 `batch_index` 的层保持输入顺序，结果可在写入前检查

#### Scenario: Keep ascending layer order ready for encoding

- **GIVEN** 单批次与多批次中各含层序不同的图层 A(`layer_order=20`)、B(`layer_order=10`)
- **WHEN** 执行保存准备与层序规划，不构造编码器
- **THEN** 批次内待编码顺序按排序键升序为 B 在 A 前，多批次按 `batch_index` 升序；准备阶段不编码、不反转原始图层；编码后的子层反转发生在编码构建阶段

### Requirement: NB-05 Observable PSD save effects

保存服务 SHALL 按下述路径契约产生文件，节点按实际产物返回 UI 信息。预览 SHALL 只读调用方提供的图像、背景及掩码，包括与这些输入共享存储的视图。纯准备阶段和实际写入阶段分别验收。场景中标注为冻结缺陷的副作用仅用于保持已登记缺陷的兼容行为，不是永久产品目标；修复须经独立缺陷规格变更并更新对应回归。

#### Scenario: Observe default files and UI order

- **WHEN** 输出路径留空，向临时宿主输出目录保存一个有效图层
- **THEN** 生成一份可读 PSD 和一份 PNG 预览，UI 的 `images` 依次为 PNG、PSD，文件名与实际产物一致

#### Scenario: Default directory writes preview per batch

- **WHEN** 输出路径留空，保存含两个有效批次的哨兵字典
- **THEN** 按批次顺序为每批写出 PNG 预览与 PSD，UI `images` 按批次依次为 PNG、PSD（两批共四条）

#### Scenario: Read grouped layers back from a real file

- **GIVEN** 单个张量包含宽 3、高 4 的黑白两帧，无掩码、无背景，选择所有单元合成、向下、间距为 0
- **WHEN** 将构建结果交给保存节点，使用 `psd-tools` 按文件记录顺序回读写出的 PSD
- **THEN** 画布宽 3、高 8，依次为「批次 1」「批次 2」两组，每组各一层，边界框分别为 `(0,0,3,4)` 和 `(0,4,3,8)`。比较显示名称时忽略末尾的空字符

#### Scenario: Save two batches without rendering previews

- **WHEN** 指定空的自定义目录，保存含两个有效批次的哨兵字典
- **THEN** 按批次顺序调用写入两次，前缀分别追加 `_1`、`_2`，UI 只含对应的两份 PSD
- **AND** PNG 渲染与写入次数均为零，宿主默认输出目录无新增文件

#### Scenario: Detect invalid targets before writing

- **WHEN** 用已存在的普通文件作为自定义目录
- **THEN** 报告中文路径错误，编码与写入次数均为零，不回退到宿主输出目录

#### Scenario: Preserve background adaptation call order

- **GIVEN** 背景配置包含图像且适应模式为「图层适应背景(居中)」
- **WHEN** 保存有效图层
- **THEN** 画布边界函数按既定顺序调用两次：第一次就地改写图层位置/尺寸适配背景，第二次取最终画布边界；画布尺寸等于背景尺寸，输出与基线一致

#### Scenario: Preserve encoding call order and first exception propagation

- **GIVEN** 单批次与多批次各含层序不同的异常图层：A(`layer_order=20`, `opacity=300`) 与 B(`layer_order=10`, `mask="bad"`)，或 A(`layer_order=20`, bfloat16 图像) 与 B(`layer_order=10`, `requires_grad=True` 图像)
- **WHEN** 通过真实保存节点或记录调用顺序与首个失败位置的可控编码替身执行保存
- **THEN** 每批按 `layer_sort_key` 升序调用 `build_nested_image`（先 B 后 A），随后反转已编码的子层；单批次与多批次复用同一编码顺序逻辑；可控替身记录到升序调用并在首个失败处停止
- **AND** 首个向上传播的异常来自先编码的 B：分别保持 `AttributeError` 与 `RuntimeError`，不吞掉异常、不统一异常类型、不引入额外参数处理策略
- **AND** 正常图层的最终 PSD 回读层序、分组、画布与 UI 顺序保持基线

#### Scenario: Pair images and masks in written PSD layers

- **GIVEN** 同尺寸两帧 RGB 张量（第一帧纯红、第二帧纯蓝）与两张掩码（全 0.25、全 0.75），以宿主列表包装形态调用保存节点并写入临时目录
- **WHEN** 使用 psd-tools 按文件记录顺序回读生成的 PSD
- **THEN** 图层依次为「图层1」RGBA `(0, 0, 255, 191)`、「图层2」RGBA `(255, 0, 0, 63)`，名称、顺序、RGB 像素与透明度一致
- **AND** 非均匀掩码逐像素对应各自帧；单张掩码广播到所有帧；掩码批次数量不足时按翻转后的第 0 项回退（已登记冻结缺陷的旧行为保留，修复须经独立缺陷规格变更并更新此场景）

#### Scenario: Preserve batch group ordering in written PSD layers

- **GIVEN** 图层 A(`batch_index=0`, `layer_order=20`)、B(`0`, 10)、C(`1`, 30)、D(`1`, 5)，按 A、B、C、D 输入
- **WHEN** 保存并回读 PSD
- **THEN** 顶层依次为「批次 1」「批次 2」，子层记录顺序分别为 B、A 与 D、C
- **AND** 单批次多层按层序降序回读；相同 `layer_order` 保持稳定排序反转后的结果；缺失 `layer_order` 按名称中第一段数字回退；批次层/组后接无批次层并保持其输入顺序；背景层位于所有图层与组之前

#### Scenario: Repeated previews leave shared inputs intact

- **GIVEN** 两个独立样例，初始 alpha 均为 1。纯红 CPU RGBA 背景的不透明度为 50%，白色 CPU RGBA 图层的掩码为 0.5、图层不透明度为 255
- **WHEN** 每个样例使用同一输入对象连续两次在默认输出目录保存，分别回读 PSD 与 PNG
- **THEN** 每次返回后所有输入与原快照逐元素相等，另一分支持有的视图读取原值。两份背景 PNG 均为红色且 alpha 为 127，两份图层 PNG 均为白色且 alpha 为 127。每个样例的两次 PSD 图层像素、属性和层序一致
- **AND** 自定义路径无预览且输入不变，背景适配仅改写去重后的图层副本。显式掩码在 PSD 编码时仍替代原 alpha，预览时仍乘原 alpha
- **AND** 对无背景、原 alpha 为 0.5、掩码为 0.5、图层不透明度为 255 的白色图层，PNG 的 alpha 为 63，PSD 图层的 alpha 为 127，输入 alpha 仍为 0.5

#### Scenario: Isolate aliased layers even on preview failure

- **WHEN** 多个图层使用同一张量的视图且各自有不同的非均匀掩码，分别执行正常保存和模拟 PNG 写入失败
- **THEN** 正常预览与每层独立复制输入的对照逐像素相同。两种路径都不改变底层张量和掩码，失败时传播原异常并保留已写出的 PSD

#### Scenario: Preserve preview side effects, counters, and partial artifacts

- **WHEN** 同一输入对象先后触发两次默认路径预览和一次自定义目录保存
- **THEN** 只有前两次产生 PNG，三次均保存 PSD。预览的可观察副作用限于生成预览文件及返回相应 UI，输入存储不得被写入

- **WHEN** PSD 写入在写出部分字节后失败，或 PSD 完成后预览渲染/PNG 写入失败，或多批次后续批次失败
- **THEN** 异常向上传播且不返回 UI，已创建或部分写入的 PSD 与先前批次产物保留，不自动清理或重试
- **WHEN** 目标目录已存在同前缀的既有产物
- **THEN** 每批按 `_N` 前缀和 `folder_paths` 计数器递增命名，UI 顺序与实际文件一致

### Requirement: NB-06 API image generation as a control

API 图像生成的宿主适配、批次服务与协议编排 SHALL 遵循 [api-image-generation 规格](../api-image-generation/spec.md) 与既有 IMG 回归测试；行为与验收以该规格为准，本规格不重复断言。

#### Scenario: Existing API image generation regressions remain the control

- **WHEN** 运行既有 API 图像生成回归（乱序输出、并发与创建拒绝、过期凭据隔离、D1 普通缓存、凭据写删时机）
- **THEN** 全部通过且行为与 api-image-generation 规格一致

### Requirement: PSD blend modes map by name

PSD 写入器 SHALL 将支持的中英文图层混合模式按语义映射为同一枚举，不依赖 pytoshop 的枚举声明顺序。保存层只转换写入值，保留原字典、预览算法与分组语义。

#### Scenario: Read every mapped mode from a real file

- **WHEN** 使用以下英文名和依次对应的中文名各保存一层，并用 psd-tools 通过层名核对真实记录
- **THEN** `normal, multiply, screen, overlay, darken, lighten, color_dodge, color_burn, hard_light, soft_light, difference, exclusion, hue, saturation, color, luminosity` 均读出各自同名的大写枚举
- **AND** 正常、正片叠底、滤色、叠加、变暗、变亮、颜色减淡、颜色加深、强光、柔光、差值、排除、色相、饱和度、颜色、明度分别读出与同位置英文名相同的枚举。测试预期独立于生产表和依赖遍历顺序

#### Scenario: Preserve normal fallback and group semantics

- **WHEN** 普通图层使用空值、未知值、首尾带空白的受支持模式，或由图像、间隔层和批次组自动生成写入记录
- **THEN** 空值、未知值、默认图像层和间隔层读为 NORMAL。名称去首尾空白后匹配，批次组保持 PASS_THROUGH。层序、图层像素、透明度、PNG 和 UI 与本项修改前一致
- **AND** 屏蔽 pytoshop 时节点仍可注册，保存时按既有规则明确失败

### Requirement: Prompt queue fingerprint and local shuffle

PromptBatchQueue SHALL 保留原列表、数量与队列信息输出，以完整输入计算稳定指纹，洗牌不得写入进程级随机状态。

#### Scenario: Distinguish all ten inputs independently

- **WHEN** 固定其余九项，依次只改变 `prompt_text`、`split_mode`、`custom_separator`、`skip_blank`、`strip_whitespace`、`shuffle`、`seed`、`prefix`、`suffix`、`min_chars` 中的一项
- **THEN** 十个用例各自的指纹都与对照不同。相同输入跨运行保持稳定，省略可选值与显式给默认值一致。中文、换行、前后缀中的分隔符不造成字段边界混淆

#### Scenario: Validate the complete SDK key

- **WHEN** 固定 SDK 在独立排队间比较相同输入、变化的字面参数及变化的上游链接，指纹阶段的链接值为 `None`
- **THEN** 相同图和参数可复用，字面参数或相关上游签名变化时下游得到新结果。未解析链接不得导致钩子异常或随机失效。分别观察指纹、完整键和模拟执行次数

#### Scenario: Keep seeded output and global randomness independent

- **WHEN** 输入四行 a、b、c、d，种子 7 且启用洗牌，交错运行其他种子后重试
- **THEN** 两次均输出 `["d","b","a","c"]`，总数 4，队列说明与原实现一致。关闭洗牌时保持行序。两种模式和空结果均不改变全局 random 状态
- **AND** 三种分割方式、空白过滤、去首尾空格、最少字符数、前后缀和说明格式保持原结果。空结果仍返回 `["无有效提示词"]`、0 和“提示词列表为空”

### Requirement: Retain supplied PSD effect blocks on the intended layer

保存服务 SHALL 仅将已随图层字典提供、可验证且可以唯一定位目标的受支持原始效果块写回对应 PSD 叶层。不得向背景、组标记或其他叶层错误注入。已有图层协议、读取侧栅格化及端口保持不变。

#### Scenario: Round trip a real editable effect descriptor

- **GIVEN** 两个普通图层名称相同且像素不同，只有红层带合法 Base64 编码的 `lfx2` 块，其中投影启用且不透明度为 50%
- **WHEN** 分别无背景和带锁定背景保存，再使用 psd-tools 读取文件
- **THEN** 只有红层含该键和相同的样例载荷，解析为已启用的 50% DropShadow。蓝层与背景没有此效果。原有名称、层 ID、背景保护和锁定块保留
- **AND** 使用不同来源顺序、单批次排序和两个不同有效载荷重复验证，效果与对应叶层身份一致，每个受支持的键仅有一份记录

#### Scenario: Skip unsafe injection without damaging other records

- **WHEN** 出现损坏的 Base64、非法键或载荷、冲突的重复键、被编码器略去的透明层、无法可靠定位的记录或暂不支持的分组注入
- **THEN** 无法安全处理的块跳过并记录可定位的警告，不泄露块内容、不覆盖既有块、不将其移给相邻图层。存在其他有效图层时生成的文件仍可读，安全可定位的有效块不受损
- **AND** 无效果输入保持原输出。缺少依赖、编码失败或磁盘写入失败仍按原异常规则处理。离线块回读与 Photoshop 可编辑性分别记录

#### Scenario: Validate each supported payload before reserving its key

- **WHEN** 保存含显式效果块的非分组图层
- **THEN** 写入只接受具备相应校验的 `lfx2`、`lrFX` 和 `iOpa`。读取侧可提取的其他键不自动获得写入支持。未支持的键应告警并跳过，读取侧行为不变。
- **AND** `lfx2` 必须是可解析的 `Lefx` 描述符。若包含单投影 `DrSh`，该项须为同类描述符，其中存在的启用标志须为布尔值、不透明度须为 0 至 100 的百分比。合法效果无需包含投影。该校验不保证所有 Photoshop 子效果的语义完整性。
- **AND** `lrFX` 必须是可完整解析并回写核对的版本 0 记录，允许末尾对齐零填充差异。`iOpa` 仅接受单字节值或其后带三个零字节的形式。截断记录和多余数据不得注入。
- **AND** 先校验再去重。损坏项不得占用同键后续有效项的位置。首个有效项胜出，已有块不覆盖。非列表的异常容器只影响所属图层，其他图层的有效块仍写入。
- **AND** 两条记录共享同一通道数组时，无论哪条先被索引，均不可据此认定目标唯一。

### Requirement: LoadPSD cache follows the selected files

LoadPSD SHALL 在可确定读取目标时按所选文件的路径和内容计算稳定指纹，目录使用实际读取顺序下的文件名与内容身份。指纹与读取共用选择规则，保留原有接口、输出、错误和惰性加载边界。

#### Scenario: Replace a file without changing its size or timestamp

- **WHEN** 静态路径先读红层，原样再排队，然后同路径替换为等长且修改时间相同的蓝层，再原样排队
- **THEN** 固定 SDK 启用缓存时模拟执行累计次数为 1、1、2、2，逐层输出依次为红、红、蓝、蓝。文件身份计算可重复进行，指纹阶段不调用 PSD 解码器，不整文件读入内存

#### Scenario: Track the effective file set

- **WHEN** 留空文件路径，依次在目录内增删、改名或同名替换 PSD 文件，再改动无关后缀和子目录文件
- **THEN** 仅有效文件集合、顺序、文件名或内容变化影响目录指纹。非递归、扩展名大小写不敏感，沿用字符串排序。读到的合成图、逐层输出、名称与 JSON 对应最新文件集
- **AND** 文件路径去首尾空白和双引号后非空时仅选文件，不扫描备用目录。切换输出模式或索引改变完整键，保留原读取语义

#### Scenario: Failure and recovery do not reuse stale success

- **WHEN** 有成功缓存后删除文件、清空目录、使目标不可读或损坏，再恢复有效内容
- **THEN** 失效期间不得返回原成功结果或转读备用目录。实际执行保留读取、索引和缺依赖错误。恢复后可正常取得对应内容

#### Scenario: Unresolved paths avoid false identity

- **WHEN** 文件路径链接未求值，或文件路径确定为空且目录链接未求值
- **THEN** 不把未知值解释为空路径，不扫描有歧义的目录。路径未求值导致无法选定目标时禁止跨 Queue 复用，并用模拟下游计数记录额外重算风险
- **AND** 文件路径已确定非空而备用目录链接未求值时，文件指纹仍按当前文件身份稳定生成。不得把全局时钟或随机值作为所有 LoadPSD 调用的指纹

#### Scenario: Count reloads and downstream executions across queues

- **GIVEN** 固定 SDK 启用缓存，LoadPSD 接一个只记录执行次数的普通下游节点。保持其他输入和上游签名不变，连续排队四次。第三次前在相同路径用蓝层 PSD 覆盖红层 PSD，文件大小和修改时间不变
- **WHEN** 分别使用已知文件路径、已知非空文件路径配未求值备用目录、未求值文件路径、空文件路径配未求值目录。连线在实际执行时提供相同的文件或只含该文件的目录
- **THEN** 四种场景依次读到红、红、蓝、蓝。前两种场景中 LoadPSD 和直接下游各自的累计执行次数均为 1、1、2、2。后两种场景中各自的累计执行次数均为 1、2、3、4
- **AND** 文件内容检查次数与节点执行次数分开记录。节点说明提示路径未知时重新读取可能使下游付费请求再次提交。验证不发起实际付费请求

#### Scenario: Do not cache successful loads under a failed file check

- **GIVEN** 缓存检查与实际执行发生在不同时间。检查时文件缺失、目录不存在或为空，随后文件在执行前生成，首次加载成功
- **WHEN** 下一次排队时文件再次缺失或目录再次为空
- **THEN** 不能复用上一次成功的图像。执行保留原有错误，直接下游不执行。恢复为蓝图后能读取新图，文件不变时可再次复用
- **WHEN** 连续两次排队的文件、目录成员或目录枚举在指纹阶段暂不可读，实际执行时均可读，第二次已用同大小、同时间戳的蓝图覆盖红图
- **THEN** 两次加载及下游分别得到红、蓝。不能把缺失、空目录或检查失败的标记当作可跨次复用的文件身份。恢复正常检查后，首次重新建立内容指纹，随后可正常复用
- **AND** 仍遵守非空文件路径优先。检查失败不得尝试备用目录、提前解码或吞掉执行错误。已知且可验证的文件、目录以及未求值路径继续遵循方案 A
