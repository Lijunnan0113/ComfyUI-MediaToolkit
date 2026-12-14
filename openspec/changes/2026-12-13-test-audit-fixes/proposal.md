# Change: 修复测试套件形式主义审计发现（T1-T6/S1/C1-C3）

## Why

对 tests/ 的多维审计（2026-12-13，6 维审查 + 逐条对抗验证，47 条指控 33 CONFIRMED / 14 WEAKENED / 0 REFUTED）确认套件主体真实，但存在两类实质问题：

1. **测试自身失效或自证**（形式主义实锤）：
   - T1【HIGH】32 个 colour 库"有/无组合"用例的 `monkeypatch.setattr(color, "colour_library", ...)` 打错模块——M3 重构把 `solve_color_correction`/`apply_color_matrix` 挪到 `core/matrix_protocol.py`，函数体读 matrix_protocol 的全局名，patch 只改 color 模块属性。已机械复现：patch 后 backend 仍走 colour 路径。同源失效波及 `test_color_defects.py::test_dark_uint8_chart_uses_same_normalized_space_as_consumer`。后果：无库回退分支自 M3 重构以来从未被任何环境执行；装有 colour 的环境中 33 个用例必然 FAILED（当前因本机无 colour 而 skip，矛盾被掩盖）。
   - T2【HIGH】`test_image_mask_defects.py::test_connected_or_api_parameter_values_are_checked_at_execution` 的 14 个用例中 12 个传 `media=None`，实际由 M5 的 None 守卫先报错（已逐例执行复现），被测的参数守卫（position/scale_mode/kernel_size 等）零覆盖，且断言无 `match=`——删除被测守卫测试照样通过。
   - T3【MEDIUM】三个零被测代码的自证测试：`test_workflow_io.py::test_e04_old_wrong_range_is_reproduced`（纯 NumPy 恒等式）、`test_video_sdk_boundaries.py::test_relay_fingerprint_does_not_depend_on_resolved_upstream_inputs`（只断言 uuid4 随机性）、`test_color_numeric.py:76-78`（E-02"两种 gamma 等价"仅断言 fixture 预写的 True）。
   - T5【MEDIUM】H3Client 的 HTTP mock 只有"200 成功 + 瞬时网络异常"两种形态，`core/video.py` 约 8 处失败分支（HTTPError、无效 task_id、status≠200、base_resp 业务错误等）零覆盖。
   - T6【MEDIUM】确认服务 `list_index` 维度（批量/list 执行时确认键隔离）零覆盖：节点测试的 `CurrentNodeContext` 全部默认 None。
2. **契约与覆盖缺口**：
   - T4【HIGH】H3 四个付费节点（3 Submit + Fetch）+ 确认中继的 `not_idempotent=True` 契约（防缓存吞掉付费提交的核心保证）没有任何测试绑定真实节点类——祖先缓存模拟用 SimpleNamespace 假注册表，删掉 schema 里的 not_idempotent 全测试仍绿。
   - C2【MEDIUM】`test_native_schemas.py` 契约测试未消费冻结字段 `output_list`/`function`/`special_methods`，改动这些值测试仍过。
   - C1【MEDIUM】覆盖空窗（grep 确认零命中）：`compute_color_matrix` 的 `reverse_rows` 分支（M12 修复）、白平衡 `reverse_patches`/`sample_ratio<1.0`/`custom_ref_values` 正常解析/色块不足状态四分支、smart_crop 空掩码→图像中心回退、`LoadRGBAImage` 的 input 目录路径穿越守卫、H3 `_checked_media` 64 MiB 上限与 `normalize_task_id` 空 task_id。
   - C3【LOW】旧源码路径配置不统一：仅 2 个文件读 `MEDIATOOLKIT_LEGACY_SOURCE`，6 处硬编码 `CHW`——按 skip 提示设置环境变量也启不了那 6 处。
   - S1【HIGH】跳过分布：469 收集 / 297 通过 / 172 跳过（36%），其中 105 条图像掩码回归 + 12 条流程节点对照（需仓库外 CHW 源码）+ 36 条 colour 组合（T1 使其在有库环境会失败）。6 个流程节点与 9 个图像掩码节点的正常路径在公开 checkout 上零无条件断言。

已批准修复后需同步：`docs/验证报告.md` 测试统计口径（432 → 469 收集）、`docs/手动验收清单.md` 无需变更（验收分工不变）。

## What Changes

**测试修复（不改变任何节点行为契约）**：

- **F1（T1）**：`tests/unit/test_color_numeric.py` 与 `tests/unit/test_color_defects.py` 的 patch 目标从 `color.colour_library` 改为 `mediatoolkit.core.matrix_protocol.colour_library`（被测函数实际读取的模块全局）；importorskip 移到读取组合参数之后的问题保持现状（无库环境下组合用例整体跳过是既定纪律），但在用例文档字符串中登记"该组合在有 colour 环境才执行"。
- **F2（T2）**：`test_connected_or_api_parameter_values_are_checked_at_execution` 改为传合法媒体张量 + 非法参数，断言加 `match=` 锁定具体守卫消息；12 个受遮蔽用例逐个改写。
- **F3（T3）**：`test_e04_old_wrong_range_is_reproduced` 改为调用 `LoadRGBAImage` 构造旧错误量程输入并断言新归一化规则；`test_relay_fingerprint...` 改为传入不同 `selected`/未解析上游参数并断言仍不相等（指纹不依赖已解析输入的真实语义）；E-02 gamma 等价断言改为用两种旧 gamma 值分别求解并比对结果一致（复用 color_baseline 输入）。
- **F4（T4）**：新增官方缓存绑定测试——把真实 `SubmitH3TextRegeneration`（或任一 H3 节点）与确认中继注入 `official_cache_types()` 的 NODE_CLASS_MAPPINGS（复用 `test_legacy_workflow_utilities.py:197` 的 DelayData 先例），断言官方 `CacheKeySetInputSignature` 经 SDK `NOT_IDEMPOTENT` classproperty 从真实 schema 派生，突变删除 not_idempotent 会改变缓存签名行为。
- **F5（T5）**：`test_video_services.py` 补 HTTP 失败形态：`status=500`、`HTTPError`、无效 task_id 业务错误、`base_resp` 错误码路径，断言中文错误与不重试边界。
- **F6（T6）**：确认服务测试补 `list_index` 非默认值的确认隔离用例（同 node 不同 list_index 不串确认）。
- **F7（C1）**：补覆盖空窗回归——`reverse_rows` 合法翻转 + 非法项报错、`reverse_patches` 翻转、`sample_ratio<1.0` 降采样、`custom_ref_values` 正常解析路径、色块不足状态返回、smart_crop 空掩码回退图像中心、`LoadRGBAImage` 路径穿越拒绝、`_checked_media` 超限拒绝、`normalize_task_id` 空 task_id 报错。
- **F8（C2）**：`test_native_schemas.py` 补消费 `output_list`（逐输出 `is_output_list` 对齐）与 `function`（execute 存在性已断言，补 `old_widget_ids` 与输入 id 对齐）；`special_methods` 若 fixture 存放则补对应断言。
- **F9（C3）**：6 处硬编码 CHW 路径统一改为 `MEDIATOOLKIT_LEGACY_SOURCE` 环境变量（默认值不变，仍指向 `parents[3]/CHW`）。
- **F10（S1，最小处置）**：为 6 个流程节点正常路径补不依赖旧源码的自包含断言（复用 test_workflow_io.py 现有自包含用例模式扩展参数）；图像掩码 9 节点中已有黄金基线/缺陷测试覆盖 6 个，剩余缺口（detail_fusion/focus_stack/feature_alignment 等）登记为已知限制并在验证报告更新统计口径，不在本 change 强行造基线（避免自冻结基线扩张——M23 模式的已知局限）。
- **F11（文档）**：`docs/验证报告.md` 更新测试统计口径与审计结论登记；不修改 `docs/重构方案.md`（无治理规则变化）。

**不改**：任何 `core/`/`nodes/` 运行代码（本 change 全部是测试与文档；T1 的根因是测试打错 patch 目标，不是被测代码缺陷）。

## Impact

- **specs 受影响**：`node-package`（测试纪律场景扩展）、`h3-video`（付费防重契约绑定场景）、`delivery-verification`（验证记录口径更新）。
- **行为需求**：无节点行为变化；`legacy_contracts.json`、`node_manifest.json`、`schema_manifest.json` 不变。
- **验收**：全量测试通过（有 colour 环境须含组合用例通过；无 colour 环境组合用例跳过数一致）、`ruff check .` 零新告警、`tools/verify_delivery.py --create` 再生清单。
- **风险**：F1 修复后若 colour 可用，历史 432 口径作废（Windows 环境须重跑后更新结果文件）；F2/F3 改写可能暴露被测守卫消息措辞差异——按现有中文守卫消息为准。
