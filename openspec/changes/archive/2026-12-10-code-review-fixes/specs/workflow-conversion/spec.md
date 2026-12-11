# workflow-conversion Delta

## MODIFIED Requirements

### Requirement: Explicit rejection over guessing

遇到子图、未验证版本、未知控件布局、矛盾控件元数据、外接的 `linearize_gamma` 连线（UI 与 API 两种格式）、无法证明协议的旧矩阵时 SHALL 明确拒绝并提示人工处理。

#### Scenario: Linked linearize_gamma in API prompt

- **WHEN** API prompt 中 `linearize_gamma` 的值为外接连线数组
- **THEN** 转换抛出"外部连线"错误，源文件不被修改
