# 节点职责分层设计

本文记录[提案](proposal.md)的设计选择。现行规则见[架构与开发规范](../../../../docs/架构与开发规范.md) §1–§5、§12–§13，新增边界由[规格增量](specs/node-package/spec.md)检验。2026-12-16 复核纳入 Phase 1 审查结论与用户认可的 IteratePSDLayers 契约。

## 1. 画布上的操作与代码中的职责

用户能否单独使用某一步的结果，或者需要单独决定是否触发它的副作用？这是判断画布边界的起点。

- 图层可以继续合并，用户也可以选择保存。构建图层不应顺带写盘，保存目录不应影响排版。
- 请求编码、提交和结果排序共同完成一次图像生成。成图、正文和状态保留在同一节点的三个输出上。
- 简单比较和透传可直接写在入口。需要独立改变、复用或隔离验证的计算才提取。文件长度、方法数量、输出数量均不作为拆分门槛。

| 位置 | 负责什么 | 边界 |
|---|---|---|
| 工作流 | 组合、替换、复用步骤，选择何时保存 | 不在一个节点中调用另一个节点的 `execute` 代替连线 |
| `nodes/` | Schema、宿主输入解包、校验入口、隐藏值、进度、输出槽和 UI 返回 | 将数据与设置传给实现，不把节点类或 UI 对象传给排版算法；节点模块之间不互相导入 |
| 核心计算 | 尺寸、坐标、掩码对应、图层顺序和分组 | 接受张量与普通数据，不查宿主目录、不写文件、不发请求 |
| 文件与网络服务 | 编码、写入、请求调度、取消和错误传播 | 明确访问外部资源的时机和次数，返回数据或产物信息 |
| `web/` | 展示、控件联动与交互 | 后端独立校验连线和 API 输入 |
| 根入口与 `extension.py` | 暴露入口、注册节点与宿主路由 | 导入和注册时不执行生成或保存 |

计算和服务均可放在 `core/`。节点调用服务，服务调用计算和读写函数，计算不反向驱动宿主。共用逻辑通过普通函数复用，不为每层新增目录、基类或全局容器。节点模块之间不互相导入；共享逻辑只能放在 `core/` 或节点模块内的私有 helper。

## 2. 哪些边界能自动检查

2026-12-16 复核：基线静态扫描覆盖 56 个定义节点的模块、59 个 V3 类及 `core/`。未发现 `core/` 显式导入本包节点或注册入口，未发现节点模块互相导入，也未发现运行代码直接调用其他节点的 `execute`。三项由回归测试固定（NB-01）。

- 解析包相对路径、绝对包名、别名及函数内导入。对确定指向本包节点的跨节点执行调用、节点模块互相导入与核心反向导入，报告源文件、行号和目标。测试代码直接调用节点是正常用法。
- 用最小正反例检查扫描器。允许普通对象的同名 `execute` 方法、共享函数、节点模块内私有 helper、注册入口导入节点，以及 `core/` 使用宿主 SDK 类型、宿主路径、宿主中断接口和传入类 Schema。
- 不全面禁止 `core/` 引用宿主。现有 `psd_layers` 声明 SDK 类型，`files`、`model_loading`、`psd_upload` 使用宿主路径，`api_http`、`workflow`、`video` 接入中断、路径或媒体类型，`validation.validate_parameters` 读取传入类的 Schema，`api_credentials` 写节点目录记录。这些调用没有导入具体节点类；现有模块职责与宿主依赖清单维护在[架构与开发规范](../../../../docs/架构与开发规范.md) §3，此处不重复。
- 不设文件行数、函数行数、目录层级等无法判定职责的形式约束；不按代码行数决定是否拆分。
- 可独立测试的函数应能直接接收数据并返回可断言的结果。导入包仍可使用现有固定 SDK 测试环境，无需另建包加载机制。
- 静态检查不能覆盖动态分派、间接回调、算法内聚度、重复实现与业务职责归属；这些由人工审查、§7 全包发现登记及行为测试补充。

## 3. 从构建图层开始

[BuildPSDLayers.execute](../../../../nodes/psd/build_psd_layers.py) 在多条分支中同时选择来源、缩放图像与掩码、计算偏移、插入间隔层并生成分组字段。Phase 3（提交 b6f3387）已按以下职责实施：

| 工作 | 归属（已实施） | 输入与返回 |
|---|---|---|
| 识别宿主输入 | 原节点（`build_psd_layers.py`） | 校验控件，解包单帧列表，提取带名称序列的 `names`，保留来源边界、顺序与名称；控件强转与中文别名归一留节点 |
| 构建图层 | `core/psd_build.py`：`build_layers` 分派至普通列表 each/all、each、多来源分组、单来源多批、通用路径构建函数 | 根据来源、掩码和设置选择原有分支，返回扁平列表或批次哨兵 |
| 几何与缩放 | `core/psd_build.py` 内部函数：`layout_position`、`spacer_geometry`、`_append_spacer`、`resize_pair`、`resize_to_previous`、`_make_layer`、`_select_source_frame`（未建独立 `psd_layout.py`） | 依据当前图层、前层几何和布局参数，返回图像、对应掩码、尺寸和位置；出现第二语义相同消费方后再评估提取 |
| 封装结果 | 原节点 | 将图层数据作为原槽位的单个 `PSD_LAYERS` 值返回 |

复用 [psd_layers.py](../../../../core/psd_layers.py) 的协议键、UID、间隔层和掩码工具。保留 [ConnectPSDImages](../../../../nodes/psd/psd_image_sequence.py) 输出的名称及其分支含义，核心代码不导入该节点模块。先提取各条分支，再合并对照结果相同的计算。提前拍平输入会丢失分组和缩放依据。

实施必须保留的分支事实（2026-12-16 复核）：

- 控件强转与 `MODE_ALL_ALIASES`/`MODE_EACH_ALIASES` 别名归一代码属于宿主适配，留在节点，不移入 core；非声明别名当前被 Schema COMBO 校验拒绝（`validate_parameters` 先于归一执行）。
- 单来源多批次分支旧 `:498-508` 先把 x/y 全部归零再求 `batch_min_x/y` 平移，为恒 no-op 死段，Phase 3 已删除（图层由 `_make_layer` 以 x=y=0 构造，`batch_min` 恒为 0，平移为空操作）；`:509-510` 的 `batch_w`/`batch_h` 统计与后续 `current_x/y` 偏移保留在 `_build_grouped_single_source_layers`。
- 间隔层：`spacing > 0` 且布局非「叠加」时插入；名称 `Spacing {len(layers)}`（随已有图层/间隔层累加而跳号）、无 `batch_index`/`layer_order`。向左/向上的批次路径表达式（`current_x + batch_w` / `current_y + batch_h`）与通用路径（`prev_x - spacing` / `prev_y - spacing`）**代数等价**：`current_x = base_x - batch_w - spacing` ⇒ `current_x + batch_w = base_x - spacing`，且批路径 `base_x` 等于前一层 x。实测 `match_previous_size` 关闭时四条方向两条路径的 spacer 与图层坐标一致；开启时是否缩放按模式与来源分支不同（见下一条来源差异与 NB-03），并非 spacer 表达式差异。图像与掩码缩放使用 `F.interpolate(..., mode="bilinear", align_corners=False)`（尺寸 `(target_h, target_w)`），保留现有插值与 `align_corners` 语义。不得以「写法不同」拆成两种行为。上述等价几何已统一在 `spacer_geometry`/`_append_spacer`，不再保留两套表达式。
- 多来源多批次分支（`len(sources) > 1` 且批次合并）在「所有单元合成」不插入间隔层；同一输入在「批次展开为图层」走通用路径，按 `spacing` 插入间隔层；其余带间隔的路径按 `spacing` 规则插入。
- `batch_index`/`layer_order` 语义：多来源（`batch_index=s_idx, layer_order=b`）与单来源多批次（`batch_index=b, layer_order=s_idx`）互换为冻结缺陷；「批次展开为图层」通用路径 `layer_order=i`、无 `batch_index`；「单个单元合成」返回批次哨兵字典。自动命名（`图层1`、`图层{s_idx+1}`、`{name} {b+1}` 等）以当前实现为准。
- 来源与模式差异（实测）：普通列表在「所有单元合成」走专用批次路径不缩放（即使 `match_previous_size` 开启）；普通列表在「批次展开为图层」走通用路径并按 `match_previous_size` 缩放。带名称序列在「所有单元合成」按 `match_previous_size` 缩放；带名称序列在「单个单元合成」走 each 分支保持原尺寸。普通列表与带名称序列的分支结果差异保留（NB-03 场景）。
- 掩码对应使用 `slice_mask_for_index`（批次不足回退第 0 项，冻结缺陷）。

## 4. 将保存内容与实际写入分开

[SavePSD](../../../../nodes/psd/save_psd.py) 的旧内联实现同时处理图层、路径、分组、编码和预览。Phase 4 已按以下职责实施：

| 工作 | 归属（已实施） | 输入与返回 |
|---|---|---|
| 宿主适配 | `nodes/psd/save_psd.py`：Schema、`unwrap_link_input`、`validate_parameters`、单张量列表解包、`NodeOutput(ui=SavedImages)` | 校验后的前缀、图像、掩码、图层数据、背景配置、去空白输出路径 |
| 数据准备 | `core/psd_save.py`：`merge_layer_sources`、`dedupe_layers`、`collect_image_frames`、`append_image_layers`、`prepare_layers`、`select_batch_inputs` | 直接接收数据并返回图层/批次媒体数据，不访问文件系统、不构造编码器、不写文件 |
| 几何与层序 | `core/psd_save.py`：`prepare_save_canvas`、`_to_int`、`layer_sort_key`、`group_layers_by_batch`、`order_batch_layers` | 计算画布/背景适配（两次 `compute_canvas_bounds`）、排序键、批次分组与升序待编码顺序；不构造编码器 |
| 编码构建 | `core/psd_save.py`：`encode_batch_layers`、`build_encoded_layers`；`core/psd_write.py`：`build_background_layer`、`build_nested_image`、`build_batch_group`、`build_psd_object`、`inject_raw_effects`、`lock_background_layer`、`import_pytoshop_enums` | 升序调用 `build_nested_image` 后反转已编码子层，构造 nested_layers/Group/PSD 对象；不写文件、不预览 |
| 文件写入与预览 | `core/psd_save.py`：`_resolve_output_directory`、`save_single`、`save_batched`、`save_psd`；`core/psd_write.py`：`write_psd_file`、`render_preview`、`save_preview_png` | 目录/计数器、逐批保存编排、写入 PSD 与按条件生成预览、合并 UI 产物信息 |

数据准备与几何/层序代码复用 `core.psd_layers` 的 `is_layer_dict` 与 `LAYER_UID_KEY`（无行为变化）。以下为实施必须保留的顺序与行为事实（2026-12-16 复核）：

1. 节点处理宿主列表包装、参数校验与输出适配。保留 `unwrap_link_input` 的取值时机（widget 标量先解包再校验），区分宿主包装和仅含一个图层的扁平列表。**`unwrap_link_input` 位于 `core/psd_layers.py`，被 5 个 `is_input_list` PSD 节点共用（SavePSD、CombinePSDUnits、FilterPSDLayers、IteratePSDLayers、ConnectPSDImages）：列表取首项、空列表回退 None 是该协议公共行为并包含已登记「多来源静默取首项」冻结缺陷；修复会同时影响 5 个节点，须单独缺陷流程，不得随 SavePSD 拆分顺手修改。**
2. 保存准备函数处理 UID 去重（无 UID 时按对象身份与属性组合去重）、多来源合并 `merge_layer_sources`（含单层 dict 探测、列表项坐标按组内最小 x/y 平移、`item_idx * 10000` 的 `layer_order` 偏移、`has_batches` 时扁平列表项被丢弃的冻结风险）、层序 `layer_sort_key`、按 `batch_index` 分组、逐批取图（含图像列表反转与 mask 批量翻转规则）。给定图层即可检查每批要写入的内容，无需打开文件。避免为去重复制整批像素。
   - **图像与掩码配对（2026-12-16 基线事实）**：`image` 为列表时，4D 项逐帧展开（多帧命名 `{name} {b + 1}`，单帧用 `name`），3D 项作为单层；非列表张量按第 0 维逐帧，名称取自 `image.names` 对应项（缺省空名）。最终帧/名称非空时先整体逆序；`mask` 首维大于 1 时整批 `torch.flip(mask, [0])`。随后按逆序后的索引取掩码：`shape[0] == 1` 用第 0 帧，`i < shape[0]` 用第 `i` 帧，否则回退第 0 帧（冻结）。空名称回退 `图层{len(已有图层) + 1}`（随追加递增）。真实回读样例：红、蓝两帧 RGB 张量与全 0.25、全 0.75 掩码以宿主列表包装保存后，PSD 记录依次为「图层1」RGBA `(0, 0, 255, 191)`、「图层2」RGBA `(255, 0, 0, 63)`。
   - **层序与批次分组（2026-12-16 基线事实）**：批次层由 `layer_sort_key` 决定排序；`layer_sort_key` 先取 `layer_order`（整数、整数值浮点、整数文本等经 `_to_int`），否则取名称中第一段数字，无数字为 0。`order_batch_layers` 返回按 `layer_sort_key` **升序**的待编码顺序，不反转原始图层。`batch_index` 多于一个时按升序建立 `nested_layers.Group(name=f"批次 {idx + 1}")`（名称清除 NUL），组内先按升序编码再反转已编码子层；单批次编码后反转已编码子层并展开为普通图层不建组；无 `batch_index` 保持输入顺序；存在批次时无 `batch_index` 的层按输入顺序追加在批次层/组之后；背景层位于最前；最后 `output_layers.reverse()` 后交给编码。`psd-tools` 按文件记录顺序回读的基线结果：输入 A(`batch_index=0`, `layer_order=20`)、B(`0`, 10)、C(`1`, 30)、D(`1`, 5) 时，顶层依次「批次 1」子层 B、A 与「批次 2」子层 D、C；单批次多层按层序降序回读（输入层序 20、30、10 得 30、20、10）；相同 `layer_order` 输入 A、B、C 得 C、B、A；缺失 `layer_order` 时名称「图层10」「图层2」「无名」按数字回退得 图层10、图层2、无名；批次层/组后接无批次层（保持其输入顺序）。
   - **编码调用顺序与异常传播（2026-12-16 独立复核修正）**：每批按 `layer_sort_key` 升序逐个调用 `build_nested_image` 编码，再反转已经编码的 `child_layers`；单批次和多批次共用 `encode_batch_layers` 的同一逻辑。不得先反转原始图层再编码：正常文件最终层序相同，但多个异常图层并存时首先传播的异常会改变（复现：A order20 opacity300、B order10 mask="bad" 输入 A、B，先编码 B 抛 `AttributeError`；A bfloat16 图像、B requires_grad 图像同序时先编码 B 抛 `RuntimeError`）。无批次层、背景层和顶层 `output_layers.reverse()` 顺序保持；异常原样传播，不吞掉、不统一异常类型。
3. 保存服务选择目录、展开 `%date`/`%time`，按批次顺序通过 `folder_paths` 取得文件名与计数器。保持自定义目录的创建与报错行为。**`compute_canvas_bounds` 在 `bg_config` 有图像且 `adapt_mode == 「图层适应背景(居中)」` 时被调用两次：第一次就地改写图层位置/尺寸适配背景，第二次取最终画布边界；两次调用与顺序必须保留**（实测第一次将 `(10,0,3,2)` 图层改写为 `(0,2,6,4)`，第二次返回 `(0,0,6,8)`）。该就地改写作用于去重后的图层浅拷贝，原始调用方图层 dict 保持原坐标/尺寸（合法渲染路径外不复制张量）。自定义路径非空时 `save_preview = not output_path_val` 为假；默认输出目录为真。
4. 复用 [psd_write.py](../../../../core/psd_write.py) 的编码和预览能力，保持可选依赖惰性导入。先写 PSD，按条件再写 PNG（`save_preview = not output_path_val`，仅自定义输出路径不生成 PNG）。默认输出目录下多批次仍逐批写入 PNG 与 PSD（每批 UI 为 PNG 在前、PSD 在后，如两批共四条）；服务返回产物信息，节点按原顺序封装 `SavedImages`。跨模块私有枚举导入已收口为公开 `core.psd_write.import_pytoshop_enums`（行为不变）。
5. 分组规则：`batch_index` 多于一个时按 sorted 批次生成 `nested_layers.Group(name=f"批次 {idx+1}")`，子层按 `layer_sort_key` 升序编码后反转已编码子层；单批次编码后反转并展开为子层不建 Group；无 `batch_index` 走平铺分支。背景层（若配置）始终排在输出层首位；真实回读中多批次为 Background、批次 1、批次 2。
6. 数据准备、几何/层序与编码构建、文件写入已在 `core/psd_save.py` 中按上表分开，无需文件系统即可测试准备与层序函数；编码构建阶段隔离在 `encode_batch_layers`/`build_encoded_layers` 中，不写文件或预览（`tests/unit/test_psd_save_preparation.py` 验证准备函数不写文件或构造编码器）。改变丢层、覆盖、重试或失败后残留文件的修复单独立项。
7. **失败路径与残留（2026-12-16 基线事实）**：目标 PSD 先创建文件再由 `psd.write` 写入；写入异常向上传播，已创建/部分写入的 PSD 文件保留，不自动清理，无 PNG/UI。PSD 写出成功后预览渲染或 PNG 写入失败时异常传播，PSD 保留、PNG 缺失或部分。逐批保存中后续批次失败时，先前批次已写文件保留，异常传播，已完成批次的 UI 合并结果不会返回。自定义路径不可创建时在编码/写入前报中文 `ValueError`，不落盘。
8. **既有可观察副作用（本轮保持，不修复；如需改变另立缺陷流程）**：
   - 仅在预览路径（默认输出目录，`save_preview=True`）且相关张量为 4 通道 RGBA CPU 张量时，`render_preview` 通过共享内存的 NumPy 视图就地缩放调用方张量：背景图 alpha 乘以 `opacity/100`，图层图像 alpha 乘以 mask（3 通道图像先拼接为新数组，不受影响）。同一输入对象多次保存会累积改变（实测背景 alpha `1 → 0.5 → 0.25`，图层 alpha `1 → 0.5 → 0.25`），导致后续预览与首次不同。自定义路径不触发预览，不改变这些输入。
   - `get_blend_mode` 的英文名称映射按枚举声明顺序 zip，当前 pytoshop 中 `normal` 等英文名与预期枚举错位（中文表显式映射正常）；本轮不调整映射。
   - `inject_raw_effects` 依赖 `LayerRecord.tagged_blocks`，当前固定依赖中该属性缺失时记录警告并跳过效果注入，不中止保存；本轮保持该行为。

## 5. 用 API 图像生成检验分层

[生成节点](../../../../nodes/image/generate_image_by_api.py) 的主体是 `define_schema`。执行时解包动态字段、取得节点身份并调用 [generate_batch](../../../../core/api_batch.py)。协议、媒体、HTTP、凭据和日志已有独立模块。

2026-12-16 复核结论：现有分工满足要求，保留实现。`_validate_config` 在 `generate_batch` 之前完成，先校验地址/模型再调用 `resolve_api_key`（可能写/删本机记录，发生在任何上传/创建之前）；进度回调仅在协调线程消费完成事件后触发；`CreationRejected` 关闭新编号准入，不影响已发请求计数。D1 未决时保留宿主普通缓存（无 `fingerprint_inputs`、`not_idempotent=False`）；`GenerateImageByAPI` 声明 `hidden=[unique_id]`（供节点 ID 使用）。两条「本轮不改」观察：`api_http.resolve_api_key` 把凭据入口与持久化副作用耦合在传输模块；`ProtocolError`/`PreparationError` 在 `api_diagnostics` 而 `CreationRejected` 在 `api_protocols`。行为验收直接引用 [api-image-generation 规格](../../../specs/api-image-generation/spec.md) 与既有回归测试（含 IMG-06/07/17 的乱序、并发、凭据隔离、D1 普通缓存与凭据写删时机），不在 NB-06 复制第二套断言文本。

2026-12-16 Phase 5 架构对照复核（源码、调用路径、模拟传输与前端 stub 证据；未修改运行实现）：

- 职责边界：节点保留 Schema、宿主列表解包、DynamicCombo 解析、配置校验与宿主接缝（`nodes/image/generate_image_by_api.py`）；`api_batch` 负责批次顺序、并发补位、中断传播、结构化已发记账与汇总（`core/api_batch.py`）；`api_protocols` 负责协议能力表、四协议请求/响应、GPT Image 2 尺寸与 RunningHub 上传/轮询（`core/api_protocols.py`）；`api_media` 负责参考图展开、像素校验/编码与解码上限（`core/api_media.py`）；`api_http` 负责注入传输、无重定向、地址/模型校验、请求体与受控错误（`core/api_http.py`）；`api_credentials` 负责本机记录原子写入、权限、遮罩和地址绑定生命周期（`core/api_credentials.py`）；`api_diagnostics` 负责错误归因与脱敏日志（`core/api_diagnostics.py`）；`web/api_linkage.js` 只消费 Schema 下发的 `mediatoolkit.branches`，`web/api_key.js` 负责凭据输入遮罩与地址绑定。静态依赖保持单向，无 core 反向导入节点/入口；核心服务可通过 `Transport`/`BatchControl` 注入的模拟 opener、时钟、取消和记录独立验证。
- 副作用阶段：配置/协议/地址/模型校验失败时零网络且不触碰凭据记录（新增契约测试）；校验通过后，`resolve_api_key` 的凭据写/删发生在参考图收集、上传或创建之前；运行期先收集参考图并启动日志，再准备素材（RunningHub 上传或 PNG 编码），随后一次性构造共享 `PostBody`，最后按并发上限调度；`sent` 仅在真正进入生成 `opener` 的 `generation_request` 上下文登记；进度只由协调线程在完成/未提交事件后更新；`CreationRejected` 关闭新准入。参考图预检或宿主中断失败发生在凭据写/删之后是当前既有顺序，保持不变。
- 重复规则与耦合：比例、`active_fields`、`auto_hint` 单一来源为 `PROTOCOL_CAPABILITIES` → `frontend_branches()` → Schema 元数据 → JS，前端不维护第二套比例/有效字段表；Schema DynamicCombo 子控件树、协议键与 `request_format` 标签仍需与能力表手工同步（新增 `tests/integration/test_api_architecture_contract.py` 完整锁定分支字段、选项、默认值与前端元数据）。地址版本段、完整端点标记和路径模型协议表在 `api_http` 与 `api_protocols` 平行维护；GPT Image 2 auto 有效规则和 Google 搜索费用提示分别在能力表、构建器、Schema 提示、诊断/汇总日志中出现（搜索提示分支已补契约测试）。JS 与 Python 的凭据线协议常量（绑定前缀、遮罩字符）为跨语言镜像，现有前端 stub + 后端恢复测试桥接。以上属维护观察，当前值经测试一致，不以形式统一重写。
- 后续独立变更候选（非本轮缺陷，需证据与优先级后再立项）：① `api_http.send_post`/`download_image_bytes` 的广义 `except Exception` 可把内部 `BatchStopped` 转成 `TransportError`；当前协调线程仍按停止标志传播宿主中断，但边界脆弱（低-中，建议豁免取消哨兵并补边界测试）；② `Transport`/`BatchControl` 的 `current_trace`/`log.private`/`log_prefix` 观测接口靠 duck typing，可显式协议或参数化（低）；③ 协议端点/版本/路径模型元数据与有效设置显示规则可收拢到能力表（低）；④ 已登记的 `resolve_api_key` 持久化耦合与错误类型归属分散，仅随未来凭据/错误相关性变更处理（低）。不拆分 `api_protocols.py` 等按行数判断的模块；分协议强行统一会增加转发层。
- 测试补强：新增 `tests/integration/test_api_architecture_contract.py` 覆盖 Schema/能力表/前端元数据精确一致、原始外部 DynamicCombo 畸形输入、非法配置不触碰凭据记录与 `REFILL` 标记、Google 搜索费用提示仅活动分支、凭据记录写入失败保留旧记录并清理临时文件、进度不可用/抛错不影响生成。既有 API 回归与 Node.js 前端 stub 均已运行；真实宿主/Vue 渲染、D1 缓存执行语义与线上服务仍留给手动验收。后续缺陷登记见[已知问题](../../../../docs/已知问题.md)。

## 6. 对照与回退

- 修改前固定样本和期望值。分别调用核心函数和节点，禁止用新实现计算自身的期望值。
- 固定 CPU 输入，逐项核对键集合、层序、坐标、像素、掩码、dtype 和设备。随机 UID 按首次出现顺序映射后比较相等关系，保留缺失与重复的区别。文件测试固定时钟和目录，核对内容、数量及 UI 顺序。
- **基线忠实性校验（2026-12-16）**：冻结样本前先用真实输入形态与反向变异验证既有/新增测试确实会失败。IteratePSDLayers 旧测试只传 JSON 对象形态、撞 `isinstance(parsed, list)` 守卫并以「解析恒失败」的错误理由通过；已按认可契约（有效 JSON 数组元数据触发裁剪；JSON 对象、损坏 JSON、缺失元数据不裁剪；真实 LoadPSD 两种加载模式直连尺寸与像素不变）补测，并对裁剪/解包做反向变异验证。
- 对高风险行为（PSD 裁剪、间隔层坐标/分组、保存去重与列表/批次语义）做针对性反向验证，证明错误结果可被测试捕获；不得用被测实现自身计算期望值、降低断言标准或扩大 mock 范围。
- 先提交依赖与基线测试，再分别提交构建和保存。出现未解释差异时暂停该阶段并定位。需要回退时只撤销对应实现，保留基线用例和前一阶段的成果，不改用户工作流或文件。

### 已取得的证据

在 `4338097` 使用固定 SDK `08ff3c11` 核对以下样本，2026-12-16 复核补充真实 PSD 链路段。

| 检查方式 | 观察结果 |
|---|---|
| 离线执行图层构建 | 同一对图像的普通列表与带名称序列产生不同的缩放结果。正负间距用例和三种模式的掩码对应关系见 NB-03 |
| 模拟单次写入 | 两项图像列表只传入首项，单个双帧张量保留两帧 |
| 临时目录实际写入 | 默认目录生成一份 PSD 和一份 PNG，自定义目录按批次生成两份 PSD。核对了 UI 顺序，自定义目录下预览渲染与写入调用都为零 |
| 文件回读 | 单图 PSD 和 PNG 均为 3×4。另用两帧合成单个 PSD，`psd-tools` 读到 3×8 画布、两个分组和 NB-05 中的边界框 |
| 真实 PSD → IteratePSDLayers（2026-12-16） | 完整原图层与按 PSD 原位置两种加载模式下直连尺寸、数量、顺序与像素不变；元数据 width/height 来自实际输出张量；有效 JSON 数组较小尺寸元数据单独输入时触发裁剪 |

以上是重构前的固定样本。新实现与冻结基线的等价性对照、回归测试和证据摘要见 [验证报告](../../../../docs/验证报告.md) 与本文 §4/§5；用户宿主、Photoshop 兼容性和付费服务仍待手动验收。

## 7. 全包评审发现登记（2026-12-16 复核，本轮只登记）

完整证据与 59 节点判定见 [Phase 1 架构审查报告](../../../../docs/代码审查报告-2026-12-16-架构审查.md)。

- 重复实现：高——`mask_from_bbox` 与 `draw_bboxes_mask` 的 BBOX 逐框校验及错误文本复制；中——掩码首帧守卫（mask_contour/mask_edge_sharpen）、uint8 合成掩码预处理（edge_sharpen/core/color）、金字塔三函数（detail_fusion 可复用 color_transfer；focus_stack 语义不同保留）、LA-TIFF 后备（compositing/load_rgba）、edge_sharpen 三分支合成块；低——文件 sha256 整读与 `core/files.file_identity`、image_stack 漏用 `black_rgb_marker`、save_psd 字面探测/uid 字面量、opacity 换算字面重复。
- 后续需先补黄金数值基线再评估内聚拆分的算法内联节点：FuseImageDetails、AlignImagesByFeatures、StackImageFocus、CompareMaskSimilarity、DrawMaskContour。RemoveBackgroundBiRefNet 随[架构与开发规范](../../../../docs/架构与开发规范.md) §9 功能设计处理。色彩、流程、视频、API 域当前为薄适配，保持现状；视频确认状态机与节点隐藏值翻译边界见 §6 与 NB-02。
- 测试空窗：三个算法重节点无 golden 基线（`image_mask_golden.npz` 无键）；histogram_match 无数值基线；旧源码 legacy 回归依赖 `MEDIATOOLKIT_LEGACY_SOURCE`；重复错误消息文本无锁定。NB-03/04/05 与 Iterate 基线由本轮 Phase 2 落盘（见 tasks）。
- 不按代码行数决定拆分；没有第二语义相同消费方前不建 `core/psd_layout.py`；不建通用管理器、多余基类或空包装。
- 2026-12-16 Phase 4/5 复核新增后续缺陷登记（PSD-D1..D4、RGBA 预览高优先级候选与既有冻结项）见[已知问题](../../../../docs/已知问题.md)，不在本轮结构重构中修复。
