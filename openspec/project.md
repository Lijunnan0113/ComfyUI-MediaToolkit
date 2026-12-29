# ComfyUI-MediaToolkit

## Purpose

62 个原生 ComfyUI V3 节点的本地节点包：色彩、图像、掩码、流程、输入输出、分割、视频、PSD（49 项 CHW + 9 项 HAIGC-PSD = 58 项迁移 + 4 项原生新增：API 图像生成、Photoshop 对象选择、Gemini 图像尺寸适配与 Gemini 画面比例匹配）。交付形态为源码目录 + 离线验证证据；实际宿主加载、界面与 GPU/线上服务效果由用户手动验收。

## Tech Stack

- Python ≥3.11；宿主提供 torch、ComfyUI V3 SDK（`comfy_api.latest`）与 `folder_paths`
- 固定官方 SDK 参考源码：`.agents/sdk-reference/`（ComfyUI 08ff3c11），由 `tests/sdk_harness.py` 在测试中装载
- 前端：无构建依赖原生 JS（`web/`，`WEB_DIRECTORY`）
- 测试：pytest（离线，禁止真实网络；HTTP/模型/mock 边界见 `tests/sdk_harness.py`）；静态检查 Ruff
- 交付校验：`tools/verify_delivery.py` + `resources/delivery_manifest.json`

## Project Conventions

- [架构与开发规范](../docs/架构与开发规范.md)维护项目范围、架构、兼容性例外与验收分工，冲突以规范为准。变更前查[已知问题](../docs/已知问题.md)并按[规范 §13](../docs/架构与开发规范.md#13-规格驱动开发与缺陷修复)处理。
- [维护入口](../AGENTS.md)列出规格提交顺序、文档分工、生成和验证命令。使用 Conventional Commits，按文件名暂存，避免纳入沙箱占位文件。
- [正式规格](specs/)维护当前可测试的行为。[变更目录](changes/)保存活动提案、任务与增量，[归档](changes/archive/)保留当时决策及验收背景。

## Capability Index

| 变更涉及 | 对照规格 |
|---|---|
| 注册、Schema、生成帮助、依赖、缓存、PSD 和提示词队列 | [node-package](specs/node-package/spec.md) |
| Gemini 3.1 Flash Image 尺寸表、自动匹配、补边与源尺度副本 | [gemini-image-resize](specs/gemini-image-resize/spec.md) |
| 基准图或遮罩包围框、Gemini 固定比例匹配与局部重绘目标宽高 | [gemini-aspect-ratio](specs/gemini-aspect-ratio/spec.md) |
| Photoshop 对象选择、原图坐标转换、PNG 交接与中断 | [photoshop-object-selection](specs/photoshop-object-selection/spec.md) |
| 图像协议、参考图、调度、凭据和诊断 | [api-image-generation](specs/api-image-generation/spec.md) |
| 视频提交、确认、下载和暂缓风险 | [h3-video](specs/h3-video/spec.md) |
| 分类配色和前端边界 | [canvas-branding](specs/canvas-branding/spec.md) |
| 旧工作流转换与副本保护 | [workflow-conversion](specs/workflow-conversion/spec.md) |
| 文件覆盖、校验和证据分级 | [delivery-verification](specs/delivery-verification/spec.md) |
