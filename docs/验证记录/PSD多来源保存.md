# 2026-12-17 PSD-D2 多来源保存修复

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

范围：`fix-psd-save-multiple-sources`（NB-04，已归档；见[提案](../../openspec/changes/archive/2026-12-17-fix-psd-save-multiple-sources/proposal.md)、[任务清单](../../openspec/changes/archive/2026-12-17-fix-psd-save-multiple-sources/tasks.md)与[规格增量](../../openspec/changes/archive/2026-12-17-fix-psd-save-multiple-sources/specs/node-package/spec.md)）。基线 `de8f084`（Phase 1 最终提交），用户确认方案 A 的行为规格提交 `69a1cd1`（`spec: 确认 PSD-D2 公共图层逐批广播与文件内去重规则`），首轮实现提交 `eacc209`（`fix: 保留 PSD 保存多来源并广播公共图层`）；复核修正的规格与实现提交见后续小节。只修改 [SavePSD 节点适配](../../nodes/psd/save_psd.py)、[保存准备与编排](../../core/psd_save.py)、测试、Schema 生成文档说明及验证文档；[psd_layers.py](../../core/psd_layers.py) 的共享解包语义和 [psd_write.py](../../core/psd_write.py) 的 NB-05 预览只读逻辑未改。

## 两处根因与五个共享解包消费者

- **入口静默取首项。** SavePSD 原来对 `image`、`mask`、`layers` 调用 `unwrap_link_input`，上游列表输出到达 `is_input_list` 端口时只保留首项。基线实测直接传 `image=[A,B], mask=[M1,M2]` 生成 1 份 PSD、1 个红层（alpha 63）；对照 `image=[cat(A,B)], mask=[cat(M1,M2)]` 为蓝 191、红 63 两层。
- **混合来源丢弃扁平层。** `merge_layer_sources` 发现批次哨兵后只返回 `combined_batches`，混合扁平项不进入任何输出且裸图层字典被忽略。基线实测 `layers=[[F],S]` 只生成 1 份仅含 F 的 PSD；`layers=[[[F],S]]`、`layers=[[F,S]]` 及交换来源顺序均生成 2 份只有红、蓝批次层的 PSD，F 丢失。
- **未改共享 helper。** `unwrap_link_input` 保持“取首项”语义；只让 SavePSD 有效载荷端口改由准备层按端口识别。五个消费者核对结果：

| 消费者 | 使用共享解包的端口 | 本轮处理 |
|---|---|---|
| SavePSD | `filename_prefix`、`output_path`（标量控件）、`bg_config`（背景配置），以及 `image`/`mask`/`layers` | 控件/背景保留原解包；媒体与图层端口交给保存准备层识别宿主包装、多来源列表、批次哨兵和命名序列 |
| CombinePSDUnits | `layout_mode`、`spacing`、`spacing_color` 标量；`layers` 用自身单层包装与 `extract_units` | 业务语义不变；宿主包装与单元回归通过 |
| FilterPSDLayers | `select_indices`、四个尺寸条件、`invert_selection`、`layer_info`；`image` 用双模启发式 | 业务语义不变；宿主包装与过滤回归通过 |
| IteratePSDLayers | `layer_info`（JSON 元数据文本）；`image` 用双模启发式 | 业务语义不变；有效数组裁剪回归通过 |
| ConnectPSDImages | `layer_name`、`previous` 链句柄；`image` 自行展开批次与嵌套 | 业务语义不变；链累积与宿主包装回归通过 |

## 职责分布变化

| 层 | 修改前 | 修改后 |
|---|---|---|
| [nodes/psd/save_psd.py](../../nodes/psd/save_psd.py) | 解包全部端口、做单元素张量折叠、调用 `save_psd` | 仅适配宿主控件标量与背景配置、执行 Schema 校验、原样传递媒体/图层有效载荷、封装 NodeOutput UI |
| [core/psd_save.py](../../core/psd_save.py) | `merge_layer_sources` 丢扁平层；`save_single`/`save_batched` 只按旧单张量/单列表切片 | 纯准备层识别宿主包装与来源，混合来源合并并复制公共层，按来源配对图像/遮罩，哨兵按批分配媒体并在解析目录前校验，保留原节点去重/层序/分组；保存编排仅调用纯准备结果与写入服务 |
| [core/psd_write.py](../../core/psd_write.py) | Phase 1 预览只读输入修复 | 未修改；真实 PSD/PNG 回读与共享视图测试全部保持通过 |

## 输入形态、文件与图层产物对照

以下均为真实临时目录写入后 `psd-tools`/PIL 回读；`[F]` 为扁平图层来源，`S` 为含 `B0`、`B1` 两批的哨兵。

| 直接传给保存入口的输入 | 修复前基线 | 修复后及证据 |
|---|---|---|
| `image=[A,B], mask=[M1,M2]`（0.25/0.75 红蓝图） | 1 PSD，仅红层 alpha 63 | 1 PSD 两层，记录顺序 `图层1` 蓝 alpha 191、`图层2` 红 alpha 63；与单张量拼批对照一致 |
| `layers=[[F],S]`、`[[[F],S]]`、`[[F,S]]`，及对应交换顺序 | `[[F],S]` 仅 1 份 F；其余 2 份缺 F | 三种包装与交换顺序均输出 2 份 PSD，各含 F 与本批层，交换来源时层序对应反转 |
| 扁平 Logo、水印 + 哨兵产品 A/产品 B | 扁平层不进批次文件 | 仅 2 份 PSD，各含 Logo、水印与本批产品；仅传两扁平层时 1 份 PSD 含两层，公共层不单独生成文件 |
| 同文件重复 UID 与跨文件同 UID | 混合时来源层丢失或去重范围错误 | 第一批保留先出现的公共 Logo、丢弃后出现的同 UID 不同像素副本；第二批仍保留公共 Logo，无跨文件去重 |
| 多个长度不同哨兵（2 批 + 1 批）+ 公共 F | 旧实现丢扁平项或批次缺失 | 2 份 PSD：第一批 F+a+c，第二批 F+b；短哨兵不补层，公共层各批都在 |
| 空字符/重复保存与输入快照 | 旧预览写入曾污染输入 | 本轮新增图像列表、公共层与命名序列用例均核对输入张量/字典坐标不变；NB-05 原有 39 项共享 RGBA 回归继续通过 |

## 媒体配对、命名与边界证据

[多来源回归](../../tests/unit/test_psd_save_multiple_sources.py) 22 项与[保存基线](../../tests/unit/test_psd_save_baseline.py)更新项覆盖：

- 纯准备层：`prepare_layers` 对图像列表与 `cat` 张量批次得到相同层序/像素/掩码；异尺寸来源不拼大张量；`NamedImageList` 保留 `.names`、多帧后缀 `组 1/组 2` 与单帧名称；单张掩码广播、非均匀逐像素配对、按来源内短掩码翻转回退；`plan_batch_media` 保留旧张量切片/回退与单命名序列契约，新增多来源按批对应或单来源广播。
- 节点入口与真实文件：图像列表与张量拼批的 PSD/PNG 像素、层名、bbox、UI 顺序一致；默认目录输出 PNG+PSD，自定义目录仅 PSD；非均匀掩码逐像素回读；异尺寸图层 bbox/像素保持；命名序列单帧/多帧真实回读；公共层背景适应在两批分别按本批几何计算且与独立副本对照一致，输入字典/图像不变；多批失败保留先前文件，不生成公共层独立文件。
- 写前失败：图像来源数 3/目标批数 2、单批目标收到 2 来源、遮罩来源数 3/目标批数 2、图像与遮罩来源数 3 与 2 不匹配、无图像却有遮罩列表、非张量条目与非法维度，均在创建目录、编码与写入前抛中文 `ValueError`（含端口与数量），目标目录不存在、宿主目录无产物、编码器调用为空。无来源配对/状态不确定时不回退到旧首项。
- 其他节点回归：`unwrap_link_input(["first","second"]) == "first"` 不变，CombinePSDUnits、FilterPSDLayers、IteratePSDLayers、ConnectPSDImages 的包装端口与既有行为测试通过。

## 失败回归与反向变异

在隔离临时副本（`git archive HEAD` + 本轮测试/实现覆盖；未写入项目工作区）验证：

| 验证 | 结果 |
|---|---|
| 基线旧实现 `69a1cd1` 跑本轮 22 项多来源回归 + 更新后的 39 项保存基线 | **23 failed / 38 passed**（多来源 20 项失败、保存基线 3 项失败），失败包含列表取首项、混合丢扁平、真实回读与命名序列 |
| 变异 1：SavePSD 入口恢复对 image/mask/layers 取首项 | 多来源 22 项中 **11 failed / 11 passed** |
| 变异 2：`merge_layer_sources` 有哨兵时跳过扁平来源 | **9 failed / 13 passed** |
| 变异 3：`save_batched` 用跨文件共享 `seen_uids` 去重 | **6 failed / 16 passed**，公共 Logo 在第二份文件被错误删除 |
| 变异 4：公共层字典不复制直接跨批次共享，且去重不再复制字典使准备阶段修改串批 | **2 failed / 20 passed**：独立副本断言与背景适应真实文件对照均失败 |

正确实现（当前工作树）：多来源回归 **22 passed**；全量 `.venv/bin/python -m pytest tests -q -rs` **851 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项）。

## 验证与剩余限制

- 全量 851 通过 / 172 跳过；`ruff check .` 通过；`openspec validate --all --strict` 11/11 通过（6 份正式规格 + 5 个进行中活动变更；本项正式规格尚未合入、未归档）。
- `tools/export_node_help.py` 已再生，仅 `docs/nodes/MediaToolkit_SavePSD.md` 与 `resources/schema_manifest.json` 中 SavePSD 说明变化；`docs/节点迁移映射.md` 未变。README、AGENTS、已知问题、手动验收清单与交付清单同步。
- 未操作用户 ComfyUI、未部署、未调用付费服务；Photoshop 打开效果、真实宿主工作流连线与 PNG 预览界面待用户按[手动验收清单](../手动验收清单.md)验证。PSD-D3、PSD-D4、提示词队列与 LoadPSD 缓存保持未修复；正式 NB-04 增量待独立复核后合并归档。

## 独立复核修正（eacc209 后）

独立复核在 `eacc209` 上应用仅含测试的 `PSD-D2-review-eacc209.patch`，复现 **7 failed / 25 passed**（与复核预期一致）；补齐本轮边界回归后，旧实现上[多来源回归](../../tests/unit/test_psd_save_multiple_sources.py) 48 项与[准备回归](../../tests/unit/test_psd_save_preparation.py) 4 项共 **21 failed / 31 passed**。本轮规格修订提交 `810ca5a`（`spec: 补充 PSD-D2 复核边界规则`），实现提交为本轮本地提交（`fix: 修正 PSD-D2 复核切片与写前校验`）。继续采用已确认方案 A，不修改其他缺陷、NB-05 只读输入契约或正式规格。

### 复核根因与实际修复

- **单元素多帧序列切片回归。** `[X]` 原走张量分支已正确；`[[X]]` 被识别为 `sources` 且单来源广播整张多帧张量，`[NamedImageList([X])]` 的 `_select_named_batch_image` 在单元素时直接返回 4D 多帧张量，导致每个输出文件都展开两帧。修复后 `plan_batch_media` 对单来源 4D 多帧来源与单元素带名多帧序列复用 `_select_legacy_batch_image`，逐批切片并在批次数超出帧数时回退首帧；无哨兵时带名序列的 `.names` 与多帧后缀路径不变。
- **全批写前媒体校验缺失与延迟。** 原流程只校验来源数量，空帧、空间尺寸不一致和过长掩码到写入阶段才发现或静默忽略；`save_batched` 又在创建目录后逐批准备，后续批次错误会留下目录或先前文件。修复后张量维度校验拒绝空帧；掩码帧数多于图像帧数时拒绝无法确定的配对；`_validate_mask_frame_shape` 校验每个图像/掩码帧空间尺寸；`plan_batch_media` 对全部所选批次执行 `_build_image_entries` 校验并附批次定位，`save_psd` 先经 `prepare_batch_layers` 完成全部批次准备再解析输出目录。真实编码、磁盘写入、PNG 预览失败及先前批次残留仍由写入循环按 NB-05 处理，不做写盘后删除。
- **公共层遇零目标哨兵静默返回。** 原实现将 `{ "__haigc_psd_layer_batches__": [] }` 合并为空批次，公共层被静默丢弃但仍创建目录。修复后 `merge_layer_sources` 校验哨兵结构，当目标批次数为 0 且存在待分配扁平层时（无论来源顺序）在目录处理前抛中文 `图层端口` 错误；`[[], []]` 作为两个目标批次继续广播公共层，其他哨兵按最大批次数对齐。
- **重复准备路径与非法图层来源。** 删除仅被旧测试调用且与真实生产路径分叉的 `select_batch_inputs`，并移除已无调用者的 `collect_image_frames`；`_select_legacy_batch_image`、`_select_legacy_batch_mask` 只由 `plan_batch_media` 与单元素带名分支复用，准备测试改为直接覆盖 `plan_batch_media`。`merge_layer_sources` 拒绝无法识别的顶层/嵌套来源、扁平来源/混合列表/哨兵批次中的非法图层项及非法哨兵结构，不再过滤忽略或递归拍平；单张图像来源只有一帧却配多张无法配对掩码时写前报错，哨兵按批给单图来源分配逐批掩码的合法边界保持可用。

### 旧版与新版回读及副作用证据

- 单元素多帧包装真实回读（0.25/0.75 掩码，3 个输出批次）：`[X]` 旧版与新版均依次为红 alpha 63、蓝 alpha 191、红 alpha 63，各一份、每份一层；`[[X]]` 与 `[NamedImageList([X])]` 旧版首批回读为两层 `(蓝63, 红63)` 等（整张多帧张量每批重复展开），新版均依次为单层红 63、蓝 191、红 63。无哨兵带名多帧仍回读 `组 1`/`组 2` 与单帧名称。
- 无效输入副作用计数：复核 5 个无效用例（空掩码、空图像、尺寸不一致、零目标正反序）及本轮新增 11 个无效用例（不兼容广播掩码、10 种非法图层来源）中，monkeypatch 记录的保存路径、编码、PSD 构造与写文件调用均为 **0**（复核补丁记录其中 3 项，新增用例同时记录 `build_psd_object`），目标目录均不存在；旧版在相同用例上创建目标目录，部分用例进入保存路径或留下无层错误，21 failed / 31 passed 即由此与切片回归构成。真实编码/写入/预览失败的既有残留测试（含多批次第二份失败保留第一份）继续通过。
- 合法边界回读：单个 4D 单帧图像来源经哨兵广播到两个批次并配两份掩码（列表或张量）时，两份 PSD 各一层，依次红 alpha 63、红 alpha 191；公共层配 `[[], []]` 两个空目标批次时生成两份仅含公共层的 PSD；`[[], []]` 与 `[]` 的目录/文件行为按边界测试区分。

### 反向变异（隔离临时副本）

| 变异 | 结果 |
|---|---|
| 复核测试补丁：`eacc209` 原实现 + 新增边界测试 | 多来源/准备文件 **21 failed / 31 passed**；其中复核 10 项补丁 **7 failed / 3 passed**（列表/带名切片 2 项、写前校验与零目标 5 项） |
| 变异 A：`plan_batch_media` 仅校验 `batch_media[:1]`，将首批校验结果复用于整批 | **2 failed / 46 passed**：纯准备全批校验与不兼容广播写前测试失败 |
| 变异 B：`save_psd` 批次分支先解析并创建输出目录，再执行 `plan_batch_media`/`prepare_batch_layers`（延迟校验） | **5 failed / 43 passed**：旧写前失败测试与复核空掩码/空图像/尺寸/广播用例失败（目录已存在） |
| 变异 C：移除公共层零目标守卫，允许返回空批次 | **2 failed / 46 passed**：`zero-target` 与 `zero-target-reversed` 失败（无异常且目录存在） |
| 未变异隔离副本（同一测试文件） | **48 passed** |

最终验证：多来源回归 48 项与准备回归 4 项全部通过；全量 `.venv/bin/python -m pytest tests -q -rs` **877 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 36 项）；Ruff 通过；`openspec validate --all --strict` 11/11 通过；交付清单 **317 个文件通过**；`git diff --check` 通过。未改 SavePSD Schema 文本，生成帮助无差异；验证报告、任务清单与交付清单同步。剩余限制：真实宿主/Photoshop 回读待用户验证，PSD-D2 仍未归档、任务 2.2 未勾选，正式规格未改，未进入 Phase 3。

## 二次独立复核修正（e3be603 后）

实施基线 `e3be603`，兼容性对照 `69a1cd1`，规格修订提交 `29bacb7`（`spec: 明确 PSD-D2 二次复核包装与序列边界`），实现提交 `ef585f8`（`fix: 修正 PSD-D2 复核包装与序列边界`）。复核补丁在 `e3be603` 上独立复现 **6 failed / 51 passed**；补丁中 `review2_single`/`review2_legacy` 5 项在 `69a1cd1` 临时副本通过。本轮追加直接单哨兵、多哨兵非张量 `image` 回归与普通序列少目标批次拒绝测试，旧实现上共 **8 failed / 52 passed**。没有放宽测试、递归拍平或统一取首项。

### 根因与实际修复

- **单来源额外包装误入多来源分支。** 旧 SavePSD 节点解包与 `merge_layer_sources` 自身解包合计可剥两层包装；封装迁到核心后，`e3be603` 的合并逻辑只剥一层。`[[rows]]` 因此被视为一个多来源扁平项并最小坐标平移、补写 `layer_order=0`，画布从 6×6 变为 3×4 且层序颠倒；`[[S]]` 虽保留 6×6，但给哨兵层补写 `layer_order=0` 使名称数字回退失效、L1/L2 顺序颠倒。修复在合并入口有界识别第二层单来源包装：仅当单元素是纯图层列表或批次哨兵字典时剥除并保持原样；真实 `[[F],S]`、`[[[F],S]]`、`[[F,S]]` 及交换顺序仍走多来源平移/偏移，不递归拍平。
- **非张量 `image` 图层被去重静默跳过。** `is_layer_dict` 只检查含 `image` 键，合并快路径直接返回、解析器只验证形状，随后 `dedupe_layers` 在 UID 前跳过非张量图层。修复新增局部 `_validate_layer_image_tensor`，覆盖直接扁平快路径、直接图层字典、扁平来源、混合公共层、单哨兵/多哨兵批次及 `prepare_layers` 去重前；在创建目录、计数、编码与写盘前抛中文 `ValueError`，含 `图层端口`、来源/批次与项位置；共享 `is_layer_dict` 与其他节点未改，NB-05 的 `mask="bad"`、`opacity=300`、`bfloat16`、`requires_grad` 编码异常保持原传播。
- **普通图像序列与独立来源混淆。** `e3be603` 的分类把 `image=[[A,B]]`（宿主单个普通序列）和 `image=[A,B]`（两个独立来源）都归为 `sources`，导致普通序列配 3 个目标批次时报错，而旧版此前按列表索引并回退首项。修复新增 `sequence` 分类：无哨兵展开规则不变；哨兵路径按目标索引切片并在批次数多于项数时回退首项；`[A,B]` 独立来源仍仅在 1 份广播或数量等于目标批数时合法。普通序列目标批次数少于序列项数时保留写前拒绝，避免旧版静默截掉后续图像的取舍已写入 NB-04 增量。

### 旧版、新版与修复版实际观察

| 观察项 | 69a1cd1 旧版 | e3be603 新版 | 本轮修复版 |
|---|---|---|---|
| 单来源 `[[rows]]` + 原点图（6×6 双层） | 6×6，回读 L2(4,2,6,4)、L1(3,4,5,6)、图层3 | 3×4，L1/L2 被平移并颠倒顺序 | 6×6，顺序、bbox、像素与旧版一致 |
| 单来源 `[[S]]` 1/2/3 批 | 6×6，层序 L2、L1、图层3 | 6×6，层序 L1、L2、图层3 | 6×6，层序 L2、L1、图层3，与旧版一致 |
| 164 组差异矩阵 | 作为兼容性基线；164 组成功，回读 290 份 PSD | 76 same / 76 different / 12 exception；152 组成功，回读 266 份 PSD | **158 same / 0 different / 6 exception**；158 组成功，回读 284 份 PSD |
| 矩阵 76 组成功差异 | 基线 | 全部为 `flat-nested`（19）与 `sentinel-nested1/2/3`（18/21/18）额外包装平移或层序变化 | 全部归零；均为单来源包装误入多来源分支 |
| 3 个目标批次的 6 组（`sequence/sentinel3` 与 `sequence/sentinel-nested3` 各 3） | 三份 PSD 依次取红、蓝、红。图像层 alpha 在无掩码时为 255、255、255，单张掩码广播时为 63、63、63，双帧掩码时为 63、191、63 | 报错 `图像端口：多来源数量 2 与输出批次数 3 无法配对` | 成功，三份 PSD 逐层回读与旧版一致 |
| 1 个目标批次的 6 组（`sequence/sentinel1` 与 `sequence/sentinel-nested1` 各 3） | 成功但只保留首图/首帧，静默截掉蓝图 | 报错 `图像端口：多来源数量 2 与输出批次数 1 无法配对` | 有意保留相同写前拒绝，不创建目录；不恢复静默截断 |
| 非张量 `image`（直接扁平、混合公共、第二批次、单/多哨兵） | 旧版未触及无效项或跳过，产物含无效丢弃 | 无效图层被跳过。`flat` 和 `common` 使用自定义路径，分别写出 1 份和 2 份 PSD。`second-batch` 使用默认路径，写出 2 份 PSD 和 2 份 PNG，UI 返回 4 项 | 去重前抛中文 `图层端口` 错误；记录到的保存路径/编码/PSD 构造/写盘/预览调用均 0，目标目录不存在 |
| 独立来源 `[A,B]` 配 3 目标批次 | 旧入口取首项 | `e3be603` 与修复版均写前拒绝 `图像端口.*2.*3` | 保持写前拒绝且不创建目录 |

### 反向变异（隔离临时副本）

| 变异 | 定向测试（多来源 60 项 + 准备 4 项） | 164 组矩阵对 `69a1cd1` |
|---|---|---|
| 恢复单来源误平移：禁用有界第二层包装识别 | **2 failed / 62 passed**（`wrapped-flat`、`wrapped-sentinel`） | **79 same / 79 different / 6 exception**（恢复原 76 组差异，并新暴露 3 组序列嵌套包装顺序差异） |
| 恢复非法层静默跳过：使 `_validate_layer_image_tensor` 直接返回 | **5 failed / 59 passed**（复核 3 项 + 新增直接单哨兵/多哨兵 2 项） | 158 same / 6 exception（矩阵均为合法图层） |
| 混淆普通序列与独立来源：`sequence` 分类改回 `sources` | **1 failed / 63 passed**（`review2_legacy_plain_sequence_retains_fallback` 报 2 与 3 无法配对） | **152 same / 12 exception**（3 目标批次 6 组重新失败） |
| 未变异隔离副本（当前实现） | **64 passed**（多来源 60 + 准备 4） | **158 same / 0 different / 6 exception** |

### 非阻断观察与最终验证

- `plan_batch_media` 的整批校验与 `prepare_batch_layers`/`prepare_layers` 的构造会各调用一次 `_build_image_entries`；为避免固化 API 变更保持纯准备校验独立，未扩大重构。仓库内未见 `save_single`/`save_batched` 调用者，保留现有公开编排函数。
- 另行记录并保留的两个既有边界（不纳入本补丁）：两个新增图像来源中的第二项为两通道张量时，旧版因只取首项未触达，当前保留来源后在首份 PSD 已写出的编码阶段抛 `IndexError: index 2 is out of bounds for axis 2 with size 2`；空 `NamedImageList` 配非空哨兵在 `69a1cd1` 与当前版本均抛 `IndexError: list index out of range` 且不产生文件。二者属于现有编码通道假设/带名序列分类边界，本轮未统一改写编码行为。
- 全量 `.venv/bin/python -m pytest tests -q -rs`：**889 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 36 项）；多来源 60 项、准备 4 项、保存基线、编码顺序与 D1 共享视图回归全部通过。Ruff 通过；`openspec validate --all --strict` 11/11 通过；交付清单 **317 个文件通过**；生成帮助无差异；`git diff --check` 通过；验证报告、任务清单及交付清单同步。未操作宿主、未推送、未部署、未调用付费服务；PSD-D2 未归档、任务 2.2 未勾选、正式规格未改、未进入 Phase 3。

## 第三次独立复核与正式归档（ef585f8 后）

以下为独立复核方在隔离副本执行的证据，与本报告前文本轮自行执行的结果分开记录。

- 独立复核通过 `ef585f8` 并批准正式归档。复核在临时副本重现旧版补丁 **6 failed / 51 passed** 和补齐后 **8 failed / 52 passed**；修复版保存相关测试 **109 项通过**；三种反向变异分别触发 **2、5、1 项失败**。
- 164 组差异矩阵中，**158 组**真实回读与基线相同，**6 组**按 NB-04 预期在写前拒绝，无成功文件内容差异。矩阵比较 UI 条目数，完整 UI 字段另由专项测试核对。
- 额外离线复核覆盖交换来源顺序、零批次与长短哨兵并存、跨文件重复 UID、连续保存与输入只读；临时目录实读 **16 份 PSD、8 份 PNG**；另有 **4 种非张量 `image` 输入**在调用去重前被拒绝。
- 归档与最终验证：已勾选任务 2.2，并执行 `openspec archive fix-psd-save-multiple-sources --yes`，归档至 [2026-12-17-fix-psd-save-multiple-sources](../../openspec/changes/archive/2026-12-17-fix-psd-save-multiple-sources/tasks.md)。正式 [node-package 规格](../../openspec/specs/node-package/spec.md) 仅将 NB-04 替换为规格增量内容，原有 5 个场景标题均保留，合入后 NB-04 共 **14 个场景**；NB-03、NB-05、NB-06 及其余正式规格未改，另外四个活动变更原样保留。归档后全量 `.venv/bin/python -m pytest tests -q -rs`：**889 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 36 项）；Ruff 通过；`openspec validate --all --strict` **10/10 通过**（6 份正式规格 + 4 个活动变更）；`tools/verify_delivery.py --create` 与验证 **317 个文件通过**；`git diff --check` 通过；Schema 与生成帮助未变。
- 剩余限制：两通道第二图像来源仍在首份 PSD 写出后的编码阶段抛 `IndexError: index 2 is out of bounds for axis 2 with size 2`；空 `NamedImageList` 配非空哨兵仍抛 `IndexError: list index out of range` 且不产生文件。真实 ComfyUI 宿主画布连线、PNG 预览界面与 Photoshop 回读按[手动验收清单](../手动验收清单.md)待用户手动验证；PSD-D3、PSD-D4、提示词队列与 LoadPSD 缓存保持未修复，未进入 Phase 3。未操作宿主、未推送、未部署、未调用付费服务。
