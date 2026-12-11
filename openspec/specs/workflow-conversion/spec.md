# Workflow Conversion Specification

## Purpose

离线把旧 CHW UI workflow / API prompt 转换为新 ID：只由用户主动运行、只写新副本、不猜测不可证明的语义。

## Requirements

### Requirement: Offline copy-only conversion

转换器 SHALL 只写新副本，不覆盖源文件、不在导入时自动转换、不注册旧 ID 别名、不修改宿主全局表。

#### Scenario: Source unchanged

- **WHEN** 转换任意受支持的 UI workflow 或 API prompt
- **THEN** 源文件字节不变且新副本使用 E-01 映射的新 ID

### Requirement: Explicit rejection over guessing

遇到子图、未验证版本、未知控件布局、矛盾控件元数据、外接的 `linearize_gamma` 连线（UI 与 API 两种格式）、无法证明协议的旧矩阵时 SHALL 明确拒绝并提示人工处理。

#### Scenario: Linked linearize_gamma in API prompt

- **WHEN** API prompt 中 `linearize_gamma` 的值为外接连线数组
- **THEN** 转换抛出"外部连线"错误，源文件不被修改

#### Scenario: Unknown matrix protocol

- **WHEN** 旧校正矩阵缺少可证明的空间/基函数字段
- **THEN** 拒绝转换并要求重新计算，不补推测字段

### Requirement: Semantic change reporting

语义变化节点（E-05 延迟、E-06 RGBA）SHALL 在转换报告中给出提示。

#### Scenario: E-05/E-06 warnings

- **WHEN** 转换 `DelayData` 或 `CreateRGBAFromMask` 节点
- **THEN** `report.warnings` 含对应语义变化说明
