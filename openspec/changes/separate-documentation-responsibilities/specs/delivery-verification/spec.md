## ADDED Requirements

### Requirement: Documentation separates current guidance from historical evidence

本次文档交付 SHALL 让用户与维护者按任务查到现行依据、未解决限制、验证证据及手动验收步骤。

#### Scenario: Trace a repaired behavior

- **WHEN** 从验证报告查找 PSD-D1 至 PSD-D4、PromptBatchQueue 或 LoadPSD 的修复
- **THEN** 能定位原始复现、回归证据、归档任务与现行规格，历史记录不作为当前操作指令

#### Scenario: Check remaining work

- **WHEN** 从使用或维护入口查看当前限制和验收范围
- **THEN** 能区分离线执行、模拟、跳过和待用户手动验证，保留 E-01 至 E-09 与 AC-01 至 AC-17，E-07 明示未实施

#### Scenario: Preserve the package

- **WHEN** 重导出节点帮助并对照整理前的代码、测试、正式规格、生成文件与迁移映射
- **THEN** 上述内容无差异，整理后的本地链接和交付清单可核验
