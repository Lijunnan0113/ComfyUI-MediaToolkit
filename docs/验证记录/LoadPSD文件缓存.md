# 2026-12-17 LoadPSD 文件缓存按所选文件身份失效

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

范围：`fix-load-psd-cache`（已归档；见[提案](../../openspec/changes/archive/2026-12-17-fix-load-psd-cache/proposal.md)、[任务清单](../../openspec/changes/archive/2026-12-17-fix-load-psd-cache/tasks.md)与[规格增量](../../openspec/changes/archive/2026-12-17-fix-load-psd-cache/specs/node-package/spec.md)）。规格提交 `74ca5b5`（`spec: 确认 LoadPSD 路径未求值时逐次重读及下游执行规则`）与复核规格补充 `14df9b7`（`spec: 规定 LoadPSD 检查失败时不复用成功结果`），实现基线 `13f8141`（Phase 5 正式归档提交），首轮实现提交 `fa17816`（`fix: 按文件身份缓存 LoadPSD 并重读未知路径`），复核修正提交 `150dd29`（`fix: 不复用 LoadPSD 检查失败时的缓存结果`）。只修改 [nodes/psd/load_psd.py](../../nodes/psd/load_psd.py)、[LoadPSD 缓存回归](../../tests/unit/test_load_psd_cache.py)、[接口基线](../../tests/integration/test_workflow_surface_baseline.py)、Schema 生成物（[节点帮助](../nodes/MediaToolkit_LoadPSD.md)、[Schema 清单](../../resources/schema_manifest.json)）、[架构规范 §8](../架构与开发规范.md)、已知问题、手动验收清单、本报告、任务清单与交付清单；`core/psd_read.py`、`core/psd_write.py`、`core/files.py`、`core/psd_save.py`、其他六个缓存钩子、PromptBatchQueue 十字段指纹、视频、上传路由与付费节点未改。NB-02 差异复核仅把 `fingerprint_inputs` 精确集合由六个增加为七个（LoadPSD），保留队列十字段指纹与视频要求。以下均为本轮实施自测结果，独立复核与归档见后续小节。

## 旧实现复现与方案 A 行为

固定 SDK 的 `CacheKeySetInputSignature`、`BasicCache` 加真实 `LoadPSD.execute` 与本地计数节点模拟四次独立排队（不直接调用 execute 替代缓存验证）。红/蓝单层 PSD 均为 238 字节；第三次前覆盖同路径并用 `os.utime` 恢复相同修改时间。

| 缓存检查时输入 | LoadPSD 累计执行 | 下游计数累计执行 | 四次读取 | 文件身份检查次数 |
|---|---|---|---|---|
| 已知文件路径 | 1,1,2,2 | 1,1,2,2 | 红,红,蓝,蓝 | 4 |
| 已知非空文件路径 + 未求值备用目录 | 1,1,2,2 | 1,1,2,2 | 红,红,蓝,蓝 | 4 |
| 未求值文件路径（目录字面量已知） | 1,2,3,4 | 1,2,3,4 | 红,红,蓝,蓝 | 0 |
| 空文件路径 + 未求值目录 | 1,2,3,4 | 1,2,3,4 | 红,红,蓝,蓝 | 0 |

- 旧无指纹路径（隔离副本移除 `fingerprint_inputs`）在四场景中首次排队实际执行，随后三次命中缓存，四次均返回红层；加载与下游累计均为 1、1、1、1，蓝层覆盖未被读取。新增回归因此失败。文件内容检查次数与节点执行次数分开记录：已知路径每次指纹各做 1 次流式身份检查（4 次），未求值分支 0 次且不扫描目录。
- 文件身份为路径 + `core/files.file_identity` 的 SHA-256 流式内容摘要；目录身份为按现有字符串排序的非递归 `.psd`（扩展名大小写不敏感）有序 `(文件名, 内容身份)` 序列，不含目录路径且与读取共用路径清理/选择规则。文件路径去首尾空白和双引号后非空时只选该文件，即使备用目录有效/变化或链接未求值也不扫描；文件路径为空时才按目录。无效非空文件路径不回退目录，执行时报原「PSD文件路径无效」。
- 文件路径为 `None`（链接未求值），或清理后为空且目录为 `None` 时返回每次调用唯一的未求值标记（不作为稳定键）；不得把 `None` 当空字符串扫描目录。已知非空路径配未求值目录仍按文件身份稳定生成。模式与索引由固定 SDK 完整签名纳入，切换后完整键变化。

## 流式身份、目录成员与失败恢复

- 执行与指纹侧共用路径清理（`_clean_psd_path`）和非递归目录枚举与排序（`_directory_psd_files`）；`_select_psd_files` 仅由 `execute` 调用，负责文件优先与无效路径报错。`fingerprint_inputs` 复用 `file_identity`（`hashlib.file_digest`），不调用 `import_psd_image`、不解码 PSD、不写盘、不加载可选库（屏蔽 psd_tools/pytoshop 的子进程仍可计算指纹）。
- 目录增删、同内容改名、同名改内容、列表枚举顺序变化与无关后缀/子目录变化均有回归；真实 `LoadPSD.execute` 回读的文件名、顺序、元数据与像素与最新文件集一致。删除/清空/不可读/损坏后不返回旧成功结果，执行保留原错误；恢复有效内容后重新读取。
- 模式/索引切换完整键变化；索引越界与原有错误消息保持；`LoadPSD → IteratePSDLayers` 既有真实链路测试通过；原六个缓存钩子仍保持（新增 LoadPSD 为第七个）。
- **读取成本**（本地临时文件，`tracemalloc`）：64 MiB 单文件指纹 `137.47 ms`、峰值 0.377 MiB（总计读取 64 MiB）；200 个 256 KiB 文件（共 50 MiB）目录指纹 `120.12 ms`、峰值 0.437 MiB。

## 回归、反向变异与跨项回归

- [LoadPSD 缓存回归](../../tests/unit/test_load_psd_cache.py) 共 **17 项**，另更新[接口基线](../../tests/integration/test_workflow_surface_baseline.py)钩子精确集合。实现前旧实现运行新回归失败；修复后全量 `.venv/bin/python -m pytest tests -q -rs` **1009 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项）。
- 反向变异（隔离副本，未写项目工作区）：

| 变异 | 新回归结果 | 失败测试名 |
|---|---|---|
| 移除 `fingerprint_inputs`（恢复旧无指纹路径） | **15 failed / 8 passed** | `test_queue_reloads_and_downstream_executions`（4 场景）、`test_same_size_same_mtime_replacement_changes_fingerprint_and_readback`、`test_directory_fingerprint_tracks_members_rename_replacement_and_ignores_unrelated`、`test_directory_fingerprint_ignores_listdir_enumeration_order`、`test_nonempty_file_path_takes_priority_and_invalid_path_never_falls_back`、`test_unresolved_paths_use_unique_fingerprints_without_scanning`、`test_failure_and_recovery_do_not_reuse_stale_success`、`test_directory_failure_and_recovery_change_key_without_stale_success`、`test_fingerprint_handles_unreadable_identity`、`test_fingerprint_does_not_decode_psd_or_require_decoder`、`test_fingerprint_streams_identity_without_read_bytes`、`test_cache_hook_hidden_and_not_idempotent_sets_are_frozen` |
| 仅用大小+修改时间替代内容身份 | **7 failed / 16 passed** | `test_queue_reloads_and_downstream_executions[known-file]`、`[known-file-unresolved-dir]`、`test_same_size_same_mtime_replacement_changes_fingerprint_and_readback`、`test_directory_fingerprint_tracks_members_rename_replacement_and_ignores_unrelated`、`test_unresolved_paths_use_unique_fingerprints_without_scanning`、`test_failure_and_recovery_do_not_reuse_stale_success`、`test_fingerprint_handles_unreadable_identity` |
| 未求值路径返回固定标记 | **3 failed / 20 passed** | `test_queue_reloads_and_downstream_executions[unresolved-file]`、`[empty-path-unresolved-dir]`、`test_unresolved_paths_use_unique_fingerprints_without_scanning` |

上表为初版 17 项回归时的反向变异记录；复核修正后 LoadPSD 缓存回归增至 23 项，定向范围 29 项，重新复测见下节。

- **六项跨项回归**（同一临时目录、真实节点与临时文件）：PSD-D1/D2 RGBA 多来源图像列表+遮罩保存默认路径两次，输入张量/alpha/mask 快照不变、两次 PNG 预览一致，回读两层 alpha 191/63；LoadPSD→IteratePSDLayers 2 层尺寸像素保持；PSD-D3/D4 显式图层「正片叠底」+`screen` 回读 `MULTIPLY`/`SCREEN`，`lfx2` 50% DropShadow 距离 5 回读正确；PSD-D2 公共层+双批次哨兵生成 `batch_1/2_00001_.psd` 各含公共层与 A/B；覆盖同一路径并恢复大小/时间戳后 LoadPSD 缓存模拟读取红、红、蓝、蓝，LoadPSD/本地计数节点累计执行均 1、1、2、2；PromptBatchQueue 指纹随前缀变化，种子 7 洗牌顺序不变且全局 random 状态未改。

## 验证与剩余限制

- 全量 `.venv/bin/python -m pytest tests -q -rs`：**1009 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项）；`ruff check .` 通过；`openspec validate --all --strict` **7/7 通过**（6 份正式规格 + 1 个活动变更，本项尚未合入）；`tools/export_node_help.py` 仅更新 `docs/nodes/MediaToolkit_LoadPSD.md` 与 `resources/schema_manifest.json` 的说明文字；`tools/verify_delivery.py --create` 与验证 **317 个文件通过**；`git diff --check` 通过。
- 未操作用户 ComfyUI、未部署、未调用付费服务；缓存行为用固定 SDK 模拟与本地临时 PSD 回读验证，不代表真实宿主队列。路径未知时每次排队重读可能使下游再次执行并导致付费请求重复提交；仅使用本地计数节点记录风险。真实宿主缓存命中、画布展示及 Photoshop 中 PSD 读取表现待用户按[手动验收清单](../手动验收清单.md)验证。本项任务 2.2 未勾选，未归档，未进入下一阶段；其他缺陷状态保持。

## 独立复核修正（fa17816 后）

独立复核在 `fa17816` 上发现缓存检查与实际读取之间存在时间差：检查时文件缺失、目录不存在或为空，执行前文件才生成，成功结果会被缓存到固定的失败标记下；下次排队真正缺失或已换蓝图时仍复用红层。独立复核已用临时文件复现缺失、空目录和暂不可读三类用例，并在隔离副本验证三份补丁。本轮按指示原样应用并独立复测，以下为本轮自测结果。

- **规格与修复**：规格提交 `14df9b7`（`spec: 规定 LoadPSD 检查失败时不复用成功结果`），新增场景 `Do not cache successful loads under a failed file check`，使文件身份要求达到 6 个场景。实现补丁仅修改 [nodes/psd/load_psd.py](../../nodes/psd/load_psd.py) 的 `_fresh_fingerprint`、`_streaming_identity`、`_directory_fingerprint` 与未求值分支：文件缺失、目录缺失/为空、文件或目录身份暂不可读时返回每次调用唯一的 `(reason, uuid)` 指纹；可读文件与非空目录仍按路径 + 流式内容或有序成员生成稳定身份。`execute` 的路径选择、错误消息与读取语义未改，不扫描备用目录。
- **两处原报告勘误**：旧无指纹路径四场景复测为首次排队执行、随后三次命中缓存，四次均返回红层，加载与下游累计均 1、1、1、1（此前“缓存全部命中”不准确）；执行与指纹共用的是 `_clean_psd_path` 与 `_directory_psd_files`，`_select_psd_files` 仅由 `execute` 调用（此前称 `_select_psd_files` 共享两侧不准确）。
- **定向验证**：在原实现应用测试补丁后运行 `tests/unit/test_load_psd_cache.py` 与 `tests/integration/test_workflow_surface_baseline.py`，结果 **6 failed / 23 passed**，恰为新增 6 个参数化场景（缺失文件/缺失目录/空目录恢复 3 项，文件/目录成员/目录枚举暂不可读 3 项）。文件路径优先测试改为禁止枚举备用目录并核对原错误消息。应用实现补丁后 **29 passed**：缺失文件/目录/空目录恢复为红、原 ValueError、蓝、蓝，加载累计 1、2、3、3，下游累计 1、1、2、2；前两次指纹暂不可读但执行可读时为红、蓝、蓝、蓝，加载与下游累计均 1、2、3、3；已有可读静态路径仍为 1、1、2、2，路径未求值仍为 1、2、3、4。
- **反向变异（隔离副本，29 项定向范围）**：

| 变异 | 定向结果 | 失败测试 |
|---|---|---|
| 恢复旧失败标记（缺失/不可读与空目录固定值） | **6 failed / 23 passed** | `test_recovery_after_cache_check_cannot_hide_next_missing_input`（3 项）、`test_unreadable_fingerprint_cannot_reuse_previous_success`（3 项） |
| 移除 `fingerprint_inputs` | **21 failed / 8 passed** | 原有 15 项失败及 6 项新增恢复/不可读场景，另含接口基线钩子集合 |
| 仅用大小+修改时间替代内容身份 | **9 failed / 20 passed** | `test_queue_reloads_and_downstream_executions`（已知文件两场景）、`test_same_size_same_mtime_replacement_changes_fingerprint_and_readback`、`test_directory_fingerprint_tracks_members_rename_replacement_and_ignores_unrelated`、`test_unresolved_paths_use_unique_fingerprints_without_scanning`、`test_failure_and_recovery_do_not_reuse_stale_success`、`test_fingerprint_handles_unreadable_identity`、`test_unreadable_fingerprint_cannot_reuse_previous_success`（文件/成员） |
| 未求值路径返回固定标记 | **3 failed / 26 passed** | `test_queue_reloads_and_downstream_executions`（未求值两场景）、`test_unresolved_paths_use_unique_fingerprints_without_scanning` |

- **验证与剩余限制**：全量 `.venv/bin/python -m pytest tests -q -rs`：**1015 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项）；`ruff check .` 通过；`openspec validate --all --strict` **7/7 通过**（6 份正式规格 + 1 个活动变更）；`tools/export_node_help.py` 无生成差异；`tools/verify_delivery.py --create` 与验证 **317 个文件通过**；`git diff --check` 通过。独立复核方在三份补丁上报告相同的 1015 通过 / 172 跳过与 317 文件结果，与本轮自测一致。短暂读取故障可能使下游再次执行，接入付费节点仍有重复计费风险；不保证对正在并发改写的文件进行原子快照读取。真实宿主缓存命中与 Photoshop 读取仍待用户按[手动验收清单](../手动验收清单.md)验证；本项任务 2.2 在实现提交时未勾选，正式归档见后节。

## 正式归档与六项交付核对（150dd29 后）

独立复核方已隔离验证三份补丁：1015 通过 / 172 跳过、Ruff、OpenSpec 7/7、交付清单 317 文件通过；本轮原样应用复验全部一致（见上节），按用户授权执行正式归档。

- **归档**：勾选任务 2.2 后执行 `openspec archive fix-load-psd-cache --yes`，归档至 [2026-12-17-fix-load-psd-cache](../../openspec/changes/archive/2026-12-17-fix-load-psd-cache/tasks.md)（含提案、任务与规格增量）。正式 [node-package 规格](../../openspec/specs/node-package/spec.md) 仅修改 NB-02 的缓存钩子集合由六个增至七个（保留 PromptBatchQueue 十字段指纹与视频规则），并新增 `LoadPSD cache follows the selected files` 要求（6 个场景）；原有 20 条要求逐项保留，合并后共 21 条。其余 5 份正式规格未改，活动变更目录为 0。
- **六项交付核对**：PSD-D1（[2026-12-16-fix-psd-preview-mutation](../../openspec/changes/archive/2026-12-16-fix-psd-preview-mutation/tasks.md)）、PSD-D2（[2026-12-17-fix-psd-save-multiple-sources](../../openspec/changes/archive/2026-12-17-fix-psd-save-multiple-sources/tasks.md)）、PSD-D3（[2026-12-17-fix-psd-blend-mode-mapping](../../openspec/changes/archive/2026-12-17-fix-psd-blend-mode-mapping/tasks.md)）、PromptBatchQueue（[2026-12-17-fix-prompt-queue-fingerprint-and-rng](../../openspec/changes/archive/2026-12-17-fix-prompt-queue-fingerprint-and-rng/tasks.md)）、PSD-D4（[2026-12-17-fix-psd-effect-blocks](../../openspec/changes/archive/2026-12-17-fix-psd-effect-blocks/tasks.md)）与本项均已归档；0 个活动变更、6 份正式规格、node-package 21 条要求；59 个正式节点、58 条迁移映射未变（接口基线与旧来源契约测试通过）；交付清单 317 文件生成与验证通过；文档链接指向实际归档目录，未发现悬空的活动变更链接；工作区受跟踪文件无未提交修改。六项跨项回归记录保持通过（见上文）。
- **验证与剩余限制**：归档后全量 `.venv/bin/python -m pytest tests -q -rs`：**1015 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项）；`ruff check .` 通过；`openspec validate --all --strict` **6/6 通过**（6 份正式规格、0 个活动变更）；`tools/export_node_help.py` 无生成差异；`tools/verify_delivery.py` 验证 **317 个文件通过**；`git diff --check` 通过。短暂读取故障与路径未知仍可能使下游再次执行并导致付费请求重复提交；不保证并发改写文件的原子快照读取。真实宿主缓存/画布与 Photoshop 中 PSD 读取、效果显示等仍待用户按[手动验收清单](../手动验收清单.md)验证。未操作用户宿主、未推送、未部署、未调用付费服务。
