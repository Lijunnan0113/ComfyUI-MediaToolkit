## ADDED Requirements

### Requirement: Discoverable engineering rules and outstanding issues

本次文档交付 SHALL 让维护者从项目入口找到现行规则和独立的问题登记，历史证据可追溯。

#### Scenario: Navigate from a maintained entry point

- **WHEN** 从 AGENTS.md、README.md 或 OpenSpec 项目上下文查阅规范与问题
- **THEN** 仓库内链接可解析，E-01 至 E-09 和 AC-01 至 AC-17 保留，E-07 明示未实施，PSD-D1 至 PSD-D4 和 API-D1 可定位

#### Scenario: Check the effect on the node package

- **WHEN** 对照变更前的注册、Schema、生成帮助、迁移清单与冻结契约
- **THEN** 仅允许构建 PSD 图层节点的说明更新文档引用，节点行为与接口保持原样，重新导出和交付校验均可通过
