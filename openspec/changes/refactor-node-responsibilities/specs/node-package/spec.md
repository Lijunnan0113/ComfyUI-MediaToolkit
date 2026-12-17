## ADDED Requirements

### Requirement: NB-01 Package dependency checks

离线检查 SHALL 识别核心模块显式依赖本包节点或注册入口、节点模块导入其他节点模块，以及节点直接执行其他节点 execute 的情况。检查范围为本包运行代码（`__init__.py`、`extension.py`、`nodes/`、`core/`），不限制测试调用；仅约束可静态判定的依赖关系，不设文件行数、函数行数或目录层级限制，不全面禁止 core 引用 ComfyUI SDK、宿主路径或宿主中断接口。

#### Scenario: Detect reverse imports and direct calls

- **WHEN** 在隔离的源码样例中分别加入核心模块对本包节点、`extension` 的导入，一个节点模块对另一个节点模块的导入，以及一个节点通过类名或导入别名直接调用另一节点的 `execute`
- **THEN** 每项违规均被定位到源文件、行号及目标，包内相对导入、绝对包名导入与函数内导入同样生效

#### Scenario: Allow legitimate host adapters

- **WHEN** 扫描注册入口导入节点、核心模块声明 SDK 自定义类型或读取传入类 Schema、服务访问宿主路径与中断接口、两个节点调用同一普通函数、普通对象的同名 `execute` 方法、节点模块内私有 helper
- **THEN** 上述行为不产生依赖违规

#### Scenario: Actual package passes the check

- **WHEN** 对当前仓库运行同一静态检查
- **THEN** 报告零个违规

### Requirement: NB-02 Stable workflow surface

本轮结构调整 SHALL 保持现有工作流可观察接口、执行方式、缓存钩子、隐藏值声明、输出根与生成文档一致。

#### Scenario: Compare the registered package with the baseline

- **WHEN** 在相同固定 SDK 环境中对照基线和重构后的节点注册、Schema 与导出结果
- **THEN** 59 个 ID 唯一且集合不变（58 个迁移节点 + 1 个原生新增），58 条迁移映射、两份旧来源冻结契约保持不变
- **AND** 输入输出顺序、类型、动态字段、默认值、可选性、列表标志、隐藏值、输出根及缓存标志不变，生成帮助、Schema 清单与迁移映射文档逐字节一致

#### Scenario: Preserve cache hooks and hidden declarations

- **WHEN** 检查 59 个节点类的缓存钩子、`not_idempotent` 与最终化 `hidden` 声明
- **THEN** 在类 `__dict__` 中定义 `fingerprint_inputs` 的节点恰为 LoadImageByFolderIndex、ListSubfolders、LoadRGBAImage、OverlayLogoFromFile、SelectVideoWithConfirmation、PromptBatchQueue 六个；SelectVideo 每次返回不同随机值且不依赖已求值上游输入；PromptBatchQueue 哈希仅由文本/种子/最少字符数决定；其余按文件或目录身份计算
- **AND** `not_idempotent` 为真的节点恰为三个 H3 提交节点、FetchH3Regeneration、SelectVideoWithConfirmation；最终化 hidden 保持：三提交节点 `[PROMPT, UNIQUE_ID, EXTRA_PNGINFO]`、FetchH3Regeneration `[PROMPT, EXTRA_PNGINFO]`、SelectVideoWithConfirmation `[UNIQUE_ID, EXTRA_PNGINFO]`、GenerateImageByAPI `[UNIQUE_ID]`、SavePSD `[PROMPT, EXTRA_PNGINFO]`（输出节点的 PROMPT/EXTRA_PNGINFO 由 SDK finalize 自动追加）；保留 UNIQUE_ID 声明不做推测性清理
- **AND** 固定 SDK 缓存签名对 `not_idempotent=True` 节点（三提交、FetchH3Regeneration、SelectVideoWithConfirmation）把 node_id 并入签名；该 SDK 的 `include_unique_id_in_input` 对 V3 hidden 元组返回 False，`UNIQUE_ID` 声明不额外改变签名（GenerateImageByAPI 签名无 node_id）；`PROMPT` 不是签名输入

#### Scenario: IteratePSDLayers metadata contract

- **WHEN** 向 IteratePSDLayers 传入有效 JSON 数组元数据且 `width`/`height` 小于图像尺寸
- **THEN** 按元数据宽高裁剪并保留左上角像素，多图层按各自元数据对应
- **WHEN** 传入 JSON 对象、损坏 JSON 或缺失元数据
- **THEN** 图像不裁剪，按原顺序逐张输出
- **AND** 经真实 PSD 文件通过 LoadPSD 直连（完整原图层与按 PSD 原位置两种模式），元数据 `width`/`height` 等于实际输出张量尺寸，图层数量、顺序、尺寸与像素保持不变

#### Scenario: Register and build layers without optional PSD libraries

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
- **AND** 带名称序列保留「甲」「乙」的顺序。此处比较当前分支行为，不统一两条缩放路径

#### Scenario: Preserve grouping and mask correspondence

- **GIVEN** 单个 RGB 张量包含宽 3、高 4 的黑白两帧，掩码分别为全 0.25 与全 0.75，向下排列、间距为 0
- **WHEN** 分别使用「所有单元合成」「批次展开为图层」「单个单元合成」
- **THEN** 前两种返回扁平列表，第三种返回含两个批次的哨兵字典。黑帧对应 0.25，白帧对应 0.75。名称、透明度、分组键的存在性及取值与基线相同
- **AND** 追加多来源多批次、掩码数量不足及叠加、向左、向右、向上的对照样本，保持现有缩放、索引回退与坐标规则

#### Scenario: Preserve multi-source, layout, and alias behavior

- **GIVEN** 多来源多批次（两个 4D 批次张量）、不同尺寸图层的普通列表、带名称序列，以及所有 `layout_mode` 与正负间距
- **WHEN** 以三种批次模式调用 BuildPSDLayers；非声明模式别名按现有 COMBO 校验拒绝
- **THEN** 图层名称、x/y/width/height、`batch_index`/`layer_order`（含多来源与单来源多批次互换的冻结缺陷值）、间隔层名称跳号与坐标、缩放结果、掩码索引回退（批次不足回退第 0 项）均与基线一致
- **AND** 间隔层坐标在批次路径与通用路径的代数等价性保持；来源与模式的缩放差异按分支保留（普通列表在「所有单元合成」不缩放、在「批次展开为图层」按 `match_previous_size` 缩放；带名称序列在「所有单元合成」按 `match_previous_size` 缩放、在「单个单元合成」保持原尺寸）；多来源多批次在「所有单元合成」不插入间隔层、在「批次展开为图层」按 spacing 插入间隔层

### Requirement: NB-04 Inspectable PSD save preparation

保存前的图层整理 SHALL 能在未打开文件、未构造编码器时验证每批的来源、去重、顺序与分组。宿主列表和张量批次的处理保持基线。

#### Scenario: Distinguish a host list from a tensor batch

- **GIVEN** 两张同尺寸且像素可区分的单帧图 A、B，使用模拟写入记录保存输入
- **WHEN** 分别向保存节点的图像端口传入 `[A, B]` 和 `[torch.cat([A, B], dim=0)]`
- **THEN** 第一种仅将 A 交给写入阶段，第二种保留两个批次元素。前者为已登记的冻结缺陷，改变该行为须独立修复

#### Scenario: Preserve single-layer input and identity-based deduplication

- **WHEN** 将只有一个图层的扁平列表经宿主包装后交给保存节点
- **THEN** 保留该图层，不能将图层字典当成列表再次解包
- **WHEN** 同一保存单元中两层具有相同的非空 UID，另一层具有不同 UID 但像素相同
- **THEN** 重复 UID 只保留第一次出现的层，不同 UID 的层仍保留。无 UID 时保持基线的对象身份与字段比较规则

#### Scenario: Preserve multi-source merge and ordering

- **GIVEN** 多个 PSD_LAYERS 来源混合（扁平图层列表与批次哨兵字典），列表项带非零偏移与 `layer_order`，哨兵项含多批次
- **WHEN** 交给保存节点整理并模拟写入
- **THEN** 单层扁平列表不被再次解包；列表项坐标按组内最小 x/y 平移到 0，层序按 `item_idx * 10000` 偏移；批次哨兵存在时扁平列表项被丢弃的冻结行为与基线一致；各批次层序、分组与来源分布保持基线

#### Scenario: Prepare image-mask pairing and batch order without writing

- **GIVEN** 同尺寸红、蓝两帧 RGB 张量与 0.25、0.75 掩码，以及带 `batch_index`/`layer_order` 的 A、B、C、D 图层
- **WHEN** 执行保存准备而不打开文件或构造编码器
- **THEN** 图像派生图层按逆序帧与翻转后的对应掩码配对并保留名称与索引回退；层序与批次分组按设计 §4 的排序、名称数字回退及混合规则生成，结果可在写入前检查

#### Scenario: Keep ascending layer order ready for encoding

- **GIVEN** 单批次与多批次中各含层序不同的图层 A(`layer_order=20`)、B(`layer_order=10`)
- **WHEN** 执行保存准备与层序规划，不构造编码器
- **THEN** 批次内待编码顺序按排序键升序为 B 在 A 前，多批次按 `batch_index` 升序；准备阶段不编码、不反转原始图层；编码后的子层反转发生在编码构建阶段

### Requirement: NB-05 Observable PSD save effects

保存服务 SHALL 按现有路径契约产生文件，节点按实际产物返回 UI 信息。纯准备阶段和实际写入阶段分别验收。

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
- **THEN** 画布边界函数按现有顺序调用两次：第一次就地改写图层位置/尺寸适配背景，第二次取最终画布边界；画布尺寸等于背景尺寸，输出与基线一致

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
- **AND** 非均匀掩码逐像素对应各自帧；单张掩码广播到所有帧；掩码批次数量不足时按翻转后的第 0 项回退（冻结行为保留）

#### Scenario: Preserve batch group ordering in written PSD layers

- **GIVEN** 图层 A(`batch_index=0`, `layer_order=20`)、B(`0`, 10)、C(`1`, 30)、D(`1`, 5)，按 A、B、C、D 输入
- **WHEN** 保存并回读 PSD
- **THEN** 顶层依次为「批次 1」「批次 2」，子层记录顺序分别为 B、A 与 D、C
- **AND** 单批次多层按层序降序回读；相同 `layer_order` 保持稳定排序反转后的结果；缺失 `layer_order` 按名称中第一段数字回退；批次层/组后接无批次层并保持其输入顺序；背景层位于所有图层与组之前

#### Scenario: Preserve preview side effects, counters, and partial artifacts

- **WHEN** 使用默认输出目录（预览开启）反复保存同一 RGBA 背景图或带掩码的 RGBA 图层图像
- **THEN** 调用方张量 alpha 按现有共享视图规则被就地缩放并累积（背景按不透明度、图层按掩码）；自定义输出路径（预览关闭）不触发该修改，背景适配仅改写去重后的图层副本
- **WHEN** PSD 写入在写出部分字节后失败，或 PSD 完成后预览渲染/PNG 写入失败，或多批次后续批次失败
- **THEN** 异常向上传播且不返回 UI，已创建或部分写入的 PSD 与先前批次产物保留，不自动清理或重试
- **WHEN** 目标目录已存在同前缀的既有产物
- **THEN** 每批按 `_N` 前缀和 `folder_paths` 计数器递增命名，UI 顺序与实际文件一致

### Requirement: NB-06 API image generation as a control

本轮包内重构 SHALL 保持 API 图像生成的宿主适配、批次服务及其交界处行为。行为规则与验收直接沿用 [api-image-generation 规格](../../../../specs/api-image-generation/spec.md) 与既有 IMG 回归测试，不在本变更复制第二套断言文本。

#### Scenario: Existing API image generation regressions remain the control

- **WHEN** 运行既有 API 图像生成回归（乱序输出、并发与创建拒绝、过期凭据隔离、D1 普通缓存、凭据写删时机）
- **THEN** 全部保持通过且行为与 api-image-generation 规格一致；节点无 `fingerprint_inputs`、`not_idempotent=False`，凭据写/删发生在请求之前；本轮不修改实现
