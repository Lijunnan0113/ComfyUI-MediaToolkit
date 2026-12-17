# 分开维护工程规则、已知问题与历史记录

## Why

原维护入口以一次重构命名，架构约束、迁移步骤和缺陷状态混在一起。开发者需要能直接判断现行规则、已登记的行为限制，以及某项决定的历史依据。

## What Changes

- 用《架构与开发规范》承载长期约束、兼容性例外和验收分工。用《已知问题》集中登记未解决问题与验证限制。
- 修复证据和迁移历史沿用验证报告、生成映射与 OpenSpec 归档。更新维护入口、用户入口、代码说明及归档导航。
- 只改说明与派生产物，不改节点执行、工作流接口、冻结契约、生产依赖或正式行为规格。

## 迁移与决策索引

以下记录供查阅历史依据。旧审查记录中的文件名和行号对应当时的版本。重命名前的原文可用 `git show 895bdad:docs/重构方案.md` 查看。

| 来源 | 背景与证据 |
|---|---|
| CHW | 主入口 42 个模块、45 个节点，另迁入拼接文本、延迟透传、掩码白色像素检测和掩码转 RGBA 四项工具，共 49 项。旧入口可能因 H3 导入失败漏掉 4 个视频节点。E-01 至 E-06 对应首批批准的接口例外 |
| 画布扩展 | 2026-12-10 批准 E-08，见 `2026-12-10-structure-branding`。目录参考 [KJNodes](https://github.com/kijai/ComfyUI-KJNodes)，第三方来源标注线索见 [Workflow Encrypt 入口](https://github.com/jtydhr88/ComfyUI-Workflow-Encrypt/blob/master/__init__.py) |
| HAIGC-PSD | 2026-12-13 批准迁入 8 个 PSD 节点、流程类 PromptBatchQueue 及 E-09，保留 58 条迁移映射。见 `2026-12-13-migrate-haigc-psd` |
| API 图像生成 | 2026-12-15 原生新增第 59 个注册节点。协议逻辑复用 ComfyUI-relayapi 提交 `aa5173f` 的 MIT 实现，见 `2026-12-15-add-api-image-generation` |
| 节点分层 | `2026-12-16-refactor-node-responsibilities` 记录职责分离与 IteratePSDLayers 解析行为的复核。2026-12-16 确认保留有效数组裁剪和正常直连不裁剪的行为 |
