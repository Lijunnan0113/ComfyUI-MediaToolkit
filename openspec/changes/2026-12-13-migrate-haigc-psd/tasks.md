# Tasks: 迁入 HAIGC-PSD 节点

## 1. 规格（先于实现）

- [ ] 1.1 proposal.md 四项范围决策与 E-09 收窄项确认落盘
- [ ] 1.2 node-package / canvas-branding / delivery-verification 规格增量编写
- [ ] 1.3 `openspec validate --strict` 通过
- [ ] 1.4 `docs/重构方案.md` 原地更新（范围计数、E-09 行、目录树、缺陷登记）
- [ ] 1.5 规格提交（spec: 前缀）

## 2. 契约冻结

- [ ] 2.1 `tools/freeze_legacy_contracts.py` 增加 `--manifest`/`--output` 参数（默认行为不变）
- [ ] 2.2 `resources/node_manifest.json` 追加 9 行（含 `input_id_map`）
- [ ] 2.3 以 HAIGC 源目录冻结 `tests/fixtures/haigc_contracts_extended.json`（包含既有 49 行 + 9 行 HAIGC，或拆分——以工具实现最小改动为准）
- [ ] 2.4 契约测试改为按 manifest 分组比对两个 fixture

## 3. 核心与节点实现

- [ ] 3.1 `core/psd_layers.py`：图层协议常量、`io.Custom` 三类型、双模解包 helper
- [ ] 3.2 `core/psd_write.py`：pytoshop 惰性导入、混合模式映射、背景适配、画布计算
- [ ] 3.3 `core/psd_read.py`：psd-tools 惰性导入、叶层收集、效果序列化、图层信息 JSON
- [ ] 3.4 8 个 `nodes/psd/*.py` V3 节点（Schema 中文 tooltip 全覆盖、execute classmethod、validate_parameters）
- [ ] 3.5 `nodes/workflow/prompt_batch_queue.py` V3 节点（IS_CHANGED → fingerprint_inputs 保留旧哈希语义）
- [ ] 3.6 `extension.py` 导入并加入 NODE_CLASSES（58 个）；E-09 路由注册函数（惰性，PromptServer 缺失时不炸）

## 4. 前端与依赖（E-09）

- [ ] 4.1 `web/psd_upload.js`：下载按钮 + 分块上传按钮（serialize=false；进度提示；端点探测）
- [ ] 4.2 `pyproject.toml` 新增 `psd` optional 依赖组；`requirements.txt` 不变
- [ ] 4.3 `web/media_toolkit_branding.js` 补 `MediaToolkit/PSD` 配色；`test_web_branding.py` EXPECTED_CATEGORIES 同步

## 5. 测试

- [ ] 5.1 单元：psd_layers 协议（扁平/哨兵二形、双模解包）、psd_write 混合模式映射与画布、psd_read 图层信息（mock psd-tools）
- [ ] 5.2 单元：8 个 PSD 节点 Schema/executable 行为（无依赖环境跑通主干分支，依赖路径 mock）
- [ ] 5.3 单元：PromptBatchQueue 行为（分割/过滤/前后缀/随机语义冻结）
- [ ] 5.4 集成：58 计数、manifest 对照、无 print/V1 扫描扩展到 nodes/psd 与路由代码
- [ ] 5.5 集成：缺 psd-tools/pytoshop 屏蔽集降级测试（9 节点注册、执行报错）
- [ ] 5.6 E-09：上传路由 mock 测试（init/chunk/finish、后缀拒绝、TTL 清理、路径安全）
- [ ] 5.7 全量 pytest + Ruff 通过；`tools/export_node_help.py` 重生成（manifest new_id 先行存在）
- [ ] 5.8 `tools/verify_delivery.py --create` 更新交付清单

## 6. 文档与收尾

- [ ] 6.1 README 分类表补 PSD 分类与 9 个新节点；project.md 计数更新
- [ ] 6.2 验证报告补充（离线/mock/待宿主验证三态标注）
- [ ] 6.3 实现提交（feat: 前缀）；openspec change 归档另行处理
