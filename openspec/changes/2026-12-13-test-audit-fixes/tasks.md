# Tasks

## 1. 规格

- [ ] 1.1 proposal.md + tasks.md + specs 增量（node-package / h3-video / delivery-verification MODIFIED）
- [ ] 1.2 规格提交（openspec validate --strict 通过后提交）

## 2. F1 patch 失效修复（T1，P0）

- [ ] 2.1 `tests/unit/test_color_numeric.py`：4 处 `monkeypatch.setattr(color, "colour_library", ...)` 改为 patch `matrix_protocol.colour_library`（import matrix_protocol 模块对象）；用例 docstring 登记"组合在有 colour 环境才执行"
- [ ] 2.2 `tests/unit/test_color_defects.py::test_dark_uint8_chart_uses_same_normalized_space_as_consumer` 同源 patch 修正
- [ ] 2.3 机械验证：用 fake colour 模块模拟"库存在"，断言 producer_has_library=False 组合的 backend 断言通过（修复前该断言失败）

## 3. F2 None 守卫遮蔽修复（T2，P0）

- [ ] 3.1 `test_connected_or_api_parameter_values_are_checked_at_execution` 14 个用例逐个改写：合法媒体张量 + 非法参数，`match=` 锁定具体守卫消息（对照 core/validation.py 与各节点守卫的实际中文消息）
- [ ] 3.2 变异验证：临时删除一个被测守卫（如 alpha_blend scale_mode），确认对应用例失败

## 4. F3 自证测试改写（T3）

- [ ] 4.1 `test_e04_old_wrong_range_is_reproduced`：改为构造旧错误量程 RGBA 数组写入宿主 input 目录，调用 `LoadRGBAImage.execute`，断言新归一化规则（max=1、alpha 极性），并保留旧缺陷数值对照注释
- [ ] 4.2 `test_relay_fingerprint_does_not_depend_on_resolved_upstream_inputs`：传入不同 selected/含未解析 None 的上游参数组合，断言指纹互不相等（非默认参数下）且与上游解析值无关
- [ ] 4.3 E-02 gamma 等价断言：`test_color_numeric.py` 用两种旧 linearize_gamma 值分别走 ComputeWhiteBalance 求解路径（旧值已无控件，按重构方案 E-02 的等价映射构造），断言矩阵一致；fixture 中 `white_balance_both_gamma_values_equal` 保留为出处记录

## 5. F4 付费防重契约绑定（T4，P0）

- [ ] 5.1 新增官方缓存绑定测试（test_video_ancestor_cache.py 或独立文件）：真实 `SubmitH3TextRegeneration` + `FetchH3Regeneration` + `SelectVideoWithConfirmation` 注入 `official_cache_types()` 注册表，断言 `NOT_IDEMPOTENT` classproperty 从真实 schema 派生为 True，缓存签名行为与官方 caching.py 一致
- [ ] 5.2 变异验证：临时删除 schema 的 not_idempotent=True，确认绑定测试失败

## 6. F5 HTTP 失败形态（T5）

- [ ] 6.1 `test_video_services.py` 补：status=500、HTTPError、无效 task_id、base_resp 业务错误码、poll_interval 非法值；断言中文错误消息与重试边界（POST 失败不自动重试、GET 受 10 次上限）

## 7. F6 list_index 确认隔离（T6）

- [ ] 7.1 确认服务/中继测试补 list_index 非默认值用例：同节点不同 list_index 的确认互不串扰，缺 list_index 行为符合契约

## 8. F7 覆盖空窗（C1）

- [ ] 8.1 色彩：reverse_rows 合法翻转 + 非法项报错；reverse_patches；sample_ratio<1.0 降采样；custom_ref_values 正常解析；色块不足状态返回
- [ ] 8.2 图像：smart_crop 空掩码→图像中心回退
- [ ] 8.3 IO：LoadRGBAImage 路径穿越拒绝（对照 _logo_path 守卫测试模式）
- [ ] 8.4 视频：_checked_media 64 MiB 超限拒绝；normalize_task_id 空 task_id 报错

## 9. F8 契约字段消费（C2）

- [ ] 9.1 `test_native_schemas.py` 补 `output_list` 逐输出断言；`old_widget_ids` 与输入 id 对齐断言；fixture 存有 `special_methods` 的条目补对应检查

## 10. F9 路径配置统一（C3）

- [ ] 10.1 6 处硬编码 CHW 路径（test_video_services.py、test_video_legacy_defects.py、test_model_loading.py、test_model_numeric.py 等）改读 `MEDIATOOLKIT_LEGACY_SOURCE`，默认值不变

## 11. F10 流程节点自包含断言（S1 最小处置）

- [ ] 11.1 `test_workflow_io.py` 自包含用例扩展：12 个流程节点正常路径不依赖旧源码的断言补齐（复用现有 test_transparency_and_batch_are_not_changed / test_api_values_obey_schema 模式）
- [ ] 11.2 detail_fusion/focus_stack/feature_alignment 等图像掩码缺口登记至验证报告"已知限制"（不造自冻结基线）

## 12. F11 文档同步

- [ ] 12.1 `docs/验证报告.md`：测试统计口径更新（469 收集 / 297+新增 通过 / 172-新增 跳过）、审计结论与 T1-T6 处置登记
- [ ] 12.2 README "离线验证与测试"段落核对（统计口径引用验证报告，不写死数字）

## 13. 验收与提交

- [ ] 13.1 全量 `pytest tests -q`（无 colour：新增用例全部通过，skip 分布与预期一致）；本机无 colour 环境如实登记
- [ ] 13.2 `ruff check .` 零新告警
- [ ] 13.3 `python tools/verify_delivery.py --create` 再生清单并复核
- [ ] 13.4 实现提交（Conventional Commits，按文件名暂存）
- [ ] 13.5 归档 change 至 `openspec/changes/archive/`
