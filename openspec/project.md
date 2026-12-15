# ComfyUI-MediaToolkit

## Purpose

59 个原生 ComfyUI V3 节点的本地节点包：色彩、图像、掩码、流程、输入输出、分割、视频、PSD（58 项迁移 + 1 项原生新增 API 图像生成）。交付形态为源码目录 + 离线验证证据；实际宿主加载、界面与 GPU/线上服务效果由用户手动验收。

## Tech Stack

- Python ≥3.11；宿主提供 torch、ComfyUI V3 SDK（`comfy_api.latest`）与 `folder_paths`
- 固定官方 SDK 参考源码：`.agents/sdk-reference/`（ComfyUI 08ff3c11），由 `tests/sdk_harness.py` 在测试中装载
- 前端：无构建依赖原生 JS（`web/`，`WEB_DIRECTORY`）
- 测试：pytest（离线，禁止真实网络；HTTP/模型/mock 边界见 `tests/sdk_harness.py`）；静态检查 Ruff
- 交付校验：`tools/verify_delivery.py` + `resources/delivery_manifest.json`

## Project Conventions

- **治理规则与例外**唯一维护于 `docs/重构方案.md`（范围、E-01～E-09 例外、验收分工）。本目录 `specs/` 只维护**可测试的行为需求**，不重复治理决策；两者冲突时以 `docs/重构方案.md` 为准。
- 节点参数帮助只维护于 Schema，`tools/export_node_help.py` 生成至 `docs/nodes/`；不手改生成文档。
- 缺陷修复遵循 `docs/重构方案.md` §5：先独立复现 → 说明正确规则与影响 → 修复并配回归测试。
- 验证结论必须区分：离线执行 / mock / 用户宿主待验证。未执行项不得标为通过。
- 变更流程（SDD）：先写变更规格（`openspec/changes/<change-id>/`），实现后按验收标准核对，再归档；行为需求变化同步更新 `openspec/specs/`。
- 提交：Conventional Commits；按文件名暂存（工作区存在沙箱占位文件）；提交前重跑全量测试、Ruff 与交付校验。

## Domain Context

- ComfyUI 工作流 JSON/API prompt 中的 `class_type` 即 Schema `node_id`；旧 ID 不做运行时别名（E-01），离线转换工具只写新副本。
- V3 注册：`ComfyExtension.get_node_list` / `comfy_entrypoint`；禁止 V1 注册字典。
- 画布配色由前端扩展设置节点类默认 `color`/`bgcolor`（E-08），不改实例颜色，不写入工作流 JSON。
- 测试宿主目录每进程独立（`tempfile.mkdtemp`），避免跨进程残留污染生成的帮助与 schema 清单。
