## ADDED Requirements

### Requirement: 固定 SDK 缓存测试的注解解析

测试环境 SHALL 为提取的固定 SDK 缓存代码提供其模块级类型注解所需的名称。

#### Scenario: 执行 NB-02 缓存签名回归

- **WHEN** CI 在 Python 3.11、3.12 或 3.13 加载含 `NODE_CLASS_CONTAINS_UNIQUE_ID` 的缓存代码
- **THEN** `Dict[str, bool]` 可解析，原有 PSD、提示词队列与隐藏输入的缓存断言均能执行
