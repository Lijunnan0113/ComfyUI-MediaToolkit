# 2026-12-17 PSD-D4 效果块按叶层身份写回

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

范围：`fix-psd-effect-blocks`（已归档；见[提案](../../openspec/changes/archive/2026-12-17-fix-psd-effect-blocks/proposal.md)、[任务清单](../../openspec/changes/archive/2026-12-17-fix-psd-effect-blocks/tasks.md)与[规格增量](../../openspec/changes/archive/2026-12-17-fix-psd-effect-blocks/specs/node-package/spec.md)）。基线 `58135c9`（Phase 4 正式归档提交），首轮实现提交 `318f290`（`fix: 按叶层身份写回 PSD 效果块`），复核修正见后续小节。只修改 [core/psd_write.py](../../core/psd_write.py) 的效果注入/校验、[core/psd_save.py](../../core/psd_save.py) 的当前保存调用内编码关联、[效果块回归](../../tests/unit/test_psd_effect_blocks.py) 与两处注入测试桩签名，同步已知问题、手动验收清单、验证报告、任务清单与交付清单；读取侧 `psd_read.py` 的提取/栅格化语义、节点端口、Schema、其他节点及其他活动变更未改。以下实施自测结果与后续独立复核证据分开记录。

## 根因、复现与身份关联证据

原 `inject_raw_effects` 用 `record.tagged_blocks[key] = block` 写入，并先把 `layer_rows` 倒序后与 `layer_records` 按位置配对。固定 pytoshop 1.2.1 的 `LayerRecord` 只有 `blocks` 列表，没有 `tagged_blocks`。

- **原始基线**：真实 SavePSD 写入同名红/蓝两层，仅红层携带合法 `lfx2`（启用、50% DropShadow）。日志记录 `注入效果块失败：'LayerRecord' object has no attribute 'tagged_blocks'`；psd-tools 回读两层均无 `lfx2`/效果。
- **仅替换属性对照**（隔离副本将赋值改成 `record.blocks.append(block)`）：红层（`layer_id` 1，像素 `[255,0,0]`）无 `lfx2`，蓝层（`layer_id` 0，像素 `[0,0,255]`）得到 `lfx2` 与 50% DropShadow，证明倒序位置配对会静默错配。
- **通道身份关联复现**：固定依赖下，编码阶段 `nested_layers.Image` 与最终 `LayerRecord` 保留同一通道数组对象，`record.channels[0].image is encoded_layer.channels[0]` 为真。对 16 种实际保存组合（来源顺序 × 同名/异名 × 无背景/锁定背景 × 无排序/单批次排序，两种有效载荷）逐一验证，每个编码图层均唯一命中一个叶层记录；透明层被编码器省略时无匹配；组标记无通道、Background 不来自源关联，均不会命中。

## 实际修复

- 编码关联只在当前保存调用内建立：`build_encoded_layers`/`encode_batch_layers` 在调用真实 `build_nested_image` 时收集 `(源图层, 编码 Image, 分组标签)`，由 `_save_prepared_single` 传给 `inject_raw_effects`；`build_psd_object` 使用同一批编码对象，不重新编码，不使用模块级缓存、psd 属性或图层名/固定下标/倒序。
- `inject_raw_effects` 为实际 `LayerRecord` 建立全部通道 numpy 数组的对象身份索引；每个源图层必须由其编码对象的所有通道数组共同指向同一唯一叶层记录，且目标非组标记/非 `pixel_data_irrelevant`。无匹配、通道/目标冲突或同一记录被多个来源声明时跳过并记录含图层序号、名称与 uid 的警告。分组内图层跳过并告警分组名（`批次 N`）；分组之外可唯一定位的普通层仍正常注入。
- 校验与追加：严格 Base64（`validate=True`）解码键与载荷；键须为 4 字节且在 `psd_read._RAW_EFFECT_KEYS` 允许集合；`lfx2` 通过 psd-tools `DescriptorBlock2.read` 校验可解析、`classID=Lefx` 且尾部仅允许零填充；其余支持键要求非空载荷。非法键、载荷或格式跳过并告警；同层同键只取首个有效项，后续重复或目标记录已有同键块均跳过并告警；仅以 `GenericTaggedBlock` 追加，不覆盖 `luni`/`lyid`/`lspf`/原有 `lfx2`。psd-tools 与 pytoshop 保持函数内惰性导入，警告不包含载荷内容。
- 无 `raw_effects` 或空列表不进入关联/校验；基线 `58135c9` 与修复版对 flat、锁定背景、分组三种无效果输入输出的 PSD 字节完全一致（SHA256 `5cd34d90…`、`c54d8996…`、`331e8aac…`）。

## 回归、真实回读与兼容性

[效果块回归](../../tests/unit/test_psd_effect_blocks.py) 共 **37 项**：实现前基线 **36 failed / 1 passed**（仅无效果/空列表字节一致通过），实现后 **37 passed**；原有保存基线、编码顺序、准备层、多来源、混合模式、PSD 节点与可选资源共 176 项回归全部通过（含本轮 37 项合计 213 项通过）。

- **16 组真实 SavePSD 矩阵**：两组投影描述符 A（启用、50%、距离 5、模糊 4、角度 120、颜色 0.1/0.2/0.3）与 B（35%、距离 9、模糊 7、角度 60、颜色 0.4/0.5/0.6）。对红/蓝层分别校验键、原始载荷与 `psd-tools` 解析出的 DropShadow 启用状态、不透明度、距离、角度、模糊和颜色；锁定背景无 `lfx2` 且 `lspf`/`locks=7` 保留，普通层名称与层 ID 对照无效果输入一致。
- **同名/排序/载荷**：同名红蓝各带不同载荷的来源反转与单批次 `layer_order` 排序均按像素身份得到各自效果；每层每键仅一份记录。
- **不可安全注入**：全透明层效果跳过并给出含图层名与“全透明”的可定位警告，其他有效层效果不受损；10 种异常（键/载荷损坏 Base64、不支持键、短键、不可解析 `lfx2`、错误描述符类、空载荷、缺字段、非字典项、`raw_effects` 非列表）均跳过并告警，其他有效层仍注入，日志无载荷内容。
- **重复键与已有块**：同层冲突重复键保留首个并告警，直接块列表也仅 1 份；预先存在的 `lfx2` 不被覆盖/重复追加并告警；失配/过期编码关联、跨记录共用通道数组的歧义身份、两名来源指向同一目标记录均跳过且不注入并告警。
- **分组与无效果**：多批次分组内带效果层按批次告警跳过，分组外普通公共层效果仍正确注入；缺失与空 `raw_effects` 输出字节一致；缺少可选依赖的既有注册/失败边界测试保持通过。

## 反向变异

在隔离临时副本（`git archive HEAD` 加本轮固定实现与测试，未写项目工作区）验证：

| 变异 | 效果块回归结果 |
|---|---|
| 恢复倒序位置配对 | **36 failed / 1 passed**（仅无效果字节测试通过） |
| 忽略透明层省略（无匹配回退首记录） | **2 failed / 35 passed**（透明层与失配关联测试失败） |
| 向错误记录注入（所有来源指向最后记录并关闭冲突保护） | **29 failed / 8 passed** |
| 取消重复/已有块保护（重复追加） | **3 failed / 34 passed**（重复键与已有块测试失败） |

## 验证与剩余限制

- 全量 `.venv/bin/python -m pytest tests -q -rs`：**983 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项）；`ruff check .` 通过；`openspec validate --all --strict` **8/8 通过**（6 份正式规格 + 2 个活动变更，本项正式规格尚未合入）；`tools/export_node_help.py` 无生成差异；交付清单已更新并验证（317 个文件）；`git diff --check` 通过。
- 未操作用户 ComfyUI、未部署、未调用付费服务。多批次分组效果注入仍跳过并告警；仅处理显式携带 `raw_effects` 的图层，不新增 LoadPSD → BuildPSDLayers 自动数据通路；Photoshop 中效果实际显示、可编辑性与是否重复栅格化待用户按[手动验收清单](../手动验收清单.md)验证。LoadPSD 文件缓存保持未修复；本项任务 2.2 未勾选，未归档，待独立复核；未进入 Phase 6。

## 独立复核修正（318f290 后）

独立复核在 `318f290` 上发现效果载荷校验遗漏：可写键沿用读取侧的 `_RAW_EFFECT_KEYS`，除 `lfx2` 外未校验载荷；非法投影会先占用同键位置，阻止后续有效项；非列表 `raw_effects` 异常还可能中断其他图层的注入。本轮按复核提供的补丁修正，保持编码关联架构不变。规格修订提交 `ee11972`（`spec: 限定 PSD 效果块可写键并先校验后去重`），实现提交 `2540868`（`fix: 校验 PSD 效果载荷后再保留键位`）。仅修改 [core/psd_write.py](../../core/psd_write.py) 的可写键集合、载荷校验与容器判断、[效果块回归](../../tests/unit/test_psd_effect_blocks.py)、任务清单、本文档、已知问题、手动验收清单及交付清单；`psd_read.py` 读取侧、`core/psd_save.py` 编码关联、背景锁定、透明层省略与分组规则未改。

- **复现与修复结果**：本轮在 `318f290` 应用测试补丁，效果专项 **7 failed / 39 passed**（截断 `lrFX`、异常 `iOpa`、未验证键 `dsdw`、非列表 `np.array` 容器各 1 项，非法投影 3 类各 1 项）；应用实现补丁后 **46 passed**。相关保存基线、编码顺序、准备层、多来源、混合模式、PSD 节点与可选资源回归连同本专项共 **222 passed**。
- **当前可写范围**：写入仅接受具备对应载荷校验的 `lfx2`、`lrFX`、`iOpa`。读取侧保留 `_RAW_EFFECT_KEYS` 的十类键，其他键（如 `dsdw`）读取行为不变，写入会告警跳过。
  - `lfx2`：须可解析为 `classID=Lefx` 的描述符。若包含投影，该项须为 `DrSh` 描述符；其中存在的启用标志须为布尔值，不透明度须为 0–100 的百分比。合法效果无需包含投影；不保证所有 Photoshop 子效果的语义完整性。解析后尾部仅允许至多 3 字节零填充，非零或更多尾部数据拒绝。
  - `lrFX`：`EffectsLayer` 须可完整解析且回写结果与输入核对一致，版本须为 0；允许省略末尾至多 3 字节对齐零填充，截断、多余数据或版本不符均跳过。
  - `iOpa`：仅接受单字节值，或其后三个字节均为零的四字节形式；其他长度或非零尾部跳过。
- **校验顺序与容器**：先校验载荷再去重，损坏项不占用同键后续有效项的位置；首个有效项胜出，已有块不覆盖。非列表 `raw_effects` 容器只告警并跳过所属图层，其他图层的有效块仍写入。
- **边界核对**：损坏 `lrFX`/`iOpa` 不写入且图层 `fill_opacity` 保持 255，告警不包含载荷；非法投影（错误类型、非布尔启用标志、101% 不透明度）不抢占后续有效 `lfx2`；`np.array` 容器不影响其他图层的有效 `lfx2`；合法 `lrFX`、`iOpa` 与 `lfx2` 可共同写入并回读（`fill_opacity=128`、`lrFX` 解析为 `EffectsLayer`、原始块与三类输入一致、DropShadow 不透明度 50）。补充探针确认无投影与空 `DrSh` 的 `Lefx`、0%/100% 不透明度可接受，-1% 与像素单位、版本 1 的 `lrFX`、2/5 字节的 `iOpa` 被拒绝。
- **反向变异**：隔离副本单独移除 `ambiguous_channels` 保护后，效果专项 **1 failed / 45 passed**，失败项为新增的 `test_ambiguous_channel_identity_skips_without_injection[True]`（目标先入索引）；既有效果身份关联、背景锁定、透明层与分组测试保持通过。
- **验证与剩余限制**：全量 `.venv/bin/python -m pytest tests -q -rs` **992 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项；与独立复核方隔离副本的 992 passed / 172 skipped 一致）；`ruff check .` 通过；`openspec validate --all --strict` **8/8 通过**（6 份正式规格 + 2 个活动变更）；`tools/export_node_help.py` 无生成差异；交付清单已更新并验证；`git diff --check` 通过。未操作用户 ComfyUI、未部署、未调用付费服务；本项任务 2.2 仍未勾选，未归档，未进入 Phase 6；Photoshop 中效果显示、可编辑性与是否重复栅格化仍待用户按[手动验收清单](../手动验收清单.md)验证。

## 独立复核与正式归档（2540868 后）

以下为独立复核方执行的证据，与本报告前文本轮自行执行的结果分开记录。

- 独立复核通过 `2540868` 并批准正式归档：重现旧版效果测试 **7 failed / 39 passed**，修复后 **46 passed**，相关回归 **222 passed**；移除歧义保护后 **1 failed / 45 passed**。另用同名公共层、异常载荷、锁定背景与两种来源顺序回读 **4 份 PSD**，50% 与 35% 投影均定位正确。
- 归档与最终验证：已勾选任务 2.2，并执行 `openspec archive fix-psd-effect-blocks --yes`，归档至 [2026-12-17-fix-psd-effect-blocks](../../openspec/changes/archive/2026-12-17-fix-psd-effect-blocks/tasks.md)。正式 [node-package 规格](../../openspec/specs/node-package/spec.md) 仅新增 `Retain supplied PSD effect blocks on the intended layer` 要求（3 个场景），原有 19 条要求逐项保留且文本未变（合并后共 20 项）；其余正式规格未改，剩余一个活动变更 `fix-load-psd-cache` 原样保留。归档后全量 `.venv/bin/python -m pytest tests -q -rs`：**992 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 36 项）；Ruff 通过；`openspec validate --all --strict` **7/7 通过**（6 份正式规格 + 1 个活动变更）；`tools/verify_delivery.py --create` 与验证 **317 个文件通过**；`git diff --check` 通过；Schema 与生成帮助未变。
- 剩余限制：当前写入只接受带校验的 `lfx2`、`lrFX`、`iOpa` 三类键；多批次分组效果注入仍跳过并告警；不新增 LoadPSD → BuildPSDLayers 自动效果数据通路；Photoshop 中效果显示、可编辑性与是否重复栅格化按[手动验收清单](../手动验收清单.md)待用户手动验证；LoadPSD 文件缓存保持未修复（进入 Phase 6 前）。未操作宿主、未推送、未部署、未调用付费服务。
