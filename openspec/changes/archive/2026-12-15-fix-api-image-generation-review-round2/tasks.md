# 实施任务 · fix-api-image-generation-review-round2

每项先复现（`tests/artifacts/review-6b22e88/review.py` 对照 review.log），再写失败回归，再修复，最后用 `tests/artifacts/review-round2-fixed/probe.py` 比对。证据见文末。

## 1. 基线

- [x] 1.1 基线 `6b22e88`、规格提交 `ff44415` 在分支；`openspec validate fix-api-image-generation-review-round2 --strict` 通过；复跑 review.py 18 项观察全部复现（见 review.log）。

## 2. P1

- [x] 2.1 R1 中断：`test_r1_one_shot_worker_interrupt_propagates_without_second_submission`、`test_r1_coordinator_interrupt_blocks_late_download`、`test_r1_upload_wait_is_stoppable_before_release`（≤0.5 s）、`test_r1_batch_exit_is_bounded_after_interrupt`（8 线程 <0.5 s）。
- [x] 2.2 R2 前端：`tests/verify_api_linkage_js.js` 以 `GET_NODE_INFO_V1` 结构 + ComboWidget `options.values` 触发 nodeCreated；回调绑定、4:5 保持、1:3 保留并标记待重选、延迟子控件、重载、多实例、零服务调用；`node --check` 通过。
- [x] 2.3 R3 诊断：`test_r3_generic_exception_text_never_reaches_status[upload/create/download]`、`test_r3_url_parser_text_not_in_diagnostics`、`test_r3_upload_non_object_json_is_controlled`。
- [x] 2.4 R4 已发：`test_r4_upload_timeout_is_zero_sent_without_billing_hint`、`test_r4_pre_transport_failure_is_zero_sent`、`test_r4_sent_count_matches_opener_calls`。

## 3. P2

- [x] 3.1 R5 `test_r5_mixed_valid_and_empty_batch_rejected_before_any_network`。
- [x] 3.2 R6 `test_r6_pixel_limit_checked_before_convert`。
- [x] 3.3 R7 `test_r7_chat_sources_ordered_by_text_offset`、`test_r7_bare_link_requires_path_extension`、`test_r7_bare_link_with_image_path_and_query_is_selected`。
- [x] 3.4 R8 `test_r8_progress_updates_through_sdk_registry`、`test_r8_progress_uses_executing_context_node_id`（patch 注册表，不替换 `_progress`）。

## 4. 范围回归

- [x] 4.1 R9 `test_r9_quantization_keeps_baseline_truncation`（0.5→127）、`test_r9_no_single_image_pixel_cap`；删除 `REFERENCE_MAX_PIXELS` 与 `aspect_ratio.ratios_by_branch`。

## 5. 交付

- [x] 5.1 既有测试更新：中断桩 BaseException 继承（pipeline_b 三处）、b06 捕获 BaseException、b09 进度 patch 注册表、限流 HTTP 429、a06 锁定基线截断值、a02 单一来源断言、c05 受控地址原因。
- [x] 5.2 全量 pytest 586 通过 / 172 跳过；Ruff 通过；`node --check` api_key.js、api_linkage.js；帮助文档两次生成无漂移；`verify_delivery --create` 后校验 230 文件通过；`openspec validate --all --strict`；`git diff --check`。
- [x] 5.3 修复后探针 `tests/artifacts/review-round2-fixed/probe.log`，18 项逐条对照见下表。
- [x] 5.4 规格增量已合并到正式规格（IMG-08/09/11/12/14/15 各一次），变更归档至 openspec/changes/archive/2026-12-15-fix-api-image-generation-review-round2/。

## 修复前后证据

| 项 | 修复前（review.log） | 修复后（probe.log） | 回归测试 |
|---|---|---|---|
| R1 工作线程一次性中断 | `已发 2，成功 1，失败 1`，调用 1 | `interrupt propagated` | r1_one_shot_worker… |
| R1 协调线程中断与迟到下载 | `download after cancellation True`，调用 2 | `False calls 1` | r1_coordinator… |
| R1 上传阶段停止 | 350 ms 后存活 True | `False`，outcome 中断 | r1_upload_wait… |
| R1 全批退出时限 | 逐线程 join 累加 | 8 线程 <0.5 s | r1_batch_exit… |
| R2 真实结构绑定 | `sdk+combo callback undefined` | `callback function ratio 4:5` | verify_api_linkage_js |
| R2 无效比例 | `invalid ratio after refresh auto` | `1:3 true`（保留并标记） | verify_api_linkage_js |
| R3 传输异常原文 | 状态含标记 | `生成请求传输失败（ValueError）` | r3_generic… |
| R3 URL 解析原文 | 含 IPv4/IPv6 原文 | `结果图片地址不合法：已拒绝下载` | r3_url_parser… |
| R3 上传顶层 JSON 数组 | `AttributeError` | `形态不符合预期`，已发 0 | r3_upload_non_object… |
| R4 构造阶段失败 | `已发 1`，opener 0 | `已发 0` | r4_pre_transport… |
| R4 上传超时计费提示 | `可能已计费` | `未创建任何生成任务`，无计费 | r4_upload_timeout… |
| R5 混合空批次 | `已发 1，成功 1`，调用 1 | `第 2 张收到空批次`，调用 0 | r5_mixed… |
| R6 像素检查顺序 | `['convert', 'pixel rejection']` | `['pixel rejection']` | r6_pixel_limit… |
| R7 Chat 顺序 | `[second, first]` | `[first, second]` | r7_chat_sources… |
| R7 路径扩展名 | `/help?example=demo.png` 选中 | `[]`，正文保留 | r7_bare_link… |
| R8 SDK 进度 | `SDK progress events 0` | `SDK progress events 2` | r8_progress… |
| R9 量化 | `[128, 128, 128]` | `[127, 127, 127]` | r9_quantization… |
| R9 像素上限 | 新增 5000 万上限 | 已删除（`test_r9_no_single_image_pixel_cap`） | r9_no_single_image… |
