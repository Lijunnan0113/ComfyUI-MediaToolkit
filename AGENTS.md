# 维护规则

先阅读 `docs/重构方案.md`；它维护范围、例外和验收分工。

实现、修复和文档编辑遵守 pristine 原则：每次修改以最终形态落盘，修根因不留补丁残留，规则单一来源原地更新。ComfyUI 开发依据 `.agents/sdk-reference/` 中固定官方 SDK 源码与官方文档校正示例。

节点参数帮助只维护于 Schema，使用 `tools/export_node_help.py` 重新生成（输出至 `docs/nodes/`），不手动维护第二份参数规则。验证结论必须区分离线执行、mock 与用户实际宿主验收。

## 开发流程

- 使用 `comfy` CLI 辅助开发：`comfy --json knowledge authoring <class>` 查询官方知识（invocation、api-schema、validation、frontend-extension、packaging-publishing 等）；`comfy code-search` 检索 ComfyUI 生态参考实现。本仓库节点包任务调用 comfy 相关 skills（`comfy-custom-nodes` 等）。
- 采用 SDD（规格驱动开发），OpenSpec 结构见 `openspec/`：项目上下文在 `openspec/project.md`，可测试行为需求在 `openspec/specs/<capability>/spec.md`，变更提案在 `openspec/changes/<change-id>/`（proposal.md + tasks.md + specs 增量），完成后归档至 `openspec/changes/archive/YYYY-MM-DD-<change-id>/`。
- 严格顺序：规格提交在前，实现提交在后（同一分支至少两个提交）。行为需求变化同步更新 `openspec/specs/`；治理规则与例外仍只维护于 `docs/重构方案.md`，冲突以方案为准。
- 缺陷修复先复现再修：复现证据、正确规则与回归测试按 `docs/重构方案.md` §5 记录。
- 结构整理前先核对 `tests/fixtures/legacy_contracts.json`、`resources/node_manifest.json` 与 `resources/delivery_manifest.json` 的引用面；冻结契约的语义不随目录整理改变。

## 前端（E-08）

- 画布品牌化只经 `web/` + `WEB_DIRECTORY`，在 `beforeRegisterNodeDef` 设置节点类默认 `color`/`bgcolor`；不改实例颜色，不写工作流 JSON。
- 配色表以 `resources/schema_manifest.json` 的 category 为唯一来源，测试锁定两者一致；前端 JS 用 `node --check` 与最小 stub 验证加载。
- 前端实际渲染效果、搜索面板徽标与 Registry 发布元数据（pack logo）待用户发布/验证，不在离线验收范围内。
