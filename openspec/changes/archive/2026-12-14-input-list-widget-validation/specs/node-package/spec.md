# Node Package Specification — 变更增量（2026-12-14-input-list-widget-validation）

## MODIFIED Requirements

### Requirement: Schema contract fields

每个节点 SHALL 声明中文 `display_name` 与 `description`、每个输入输出的中文 tooltip、与 `tests/fixtures/legacy_contracts.json` 一致的输入顺序/可选性/默认值/范围/枚举、输出类型与槽位、输出根与 list 标志；已批准例外（E-01～E-06）除外。

#### Scenario: Contract test passes

- **WHEN** 运行 `tests/integration/test_native_schemas.py`
- **THEN** 49 个 Schema 与冻结契约逐字段一致，描述与 tooltip 覆盖全部字段

#### Scenario: Runtime input validation

- **WHEN** 通过连线或 API 传入非法参数（类型错误、越界、未声明枚举）
- **THEN** 节点抛出带中文说明的 `ValueError`，不静默选择其他算法

#### Scenario: Host list wrapping unwrapped before validation

- **WHEN** `is_input_list=True` 节点在宿主 `INPUT_IS_LIST` 下执行，widget 标量（STRING/COMBO/INT/FLOAT/BOOLEAN）以 `[值]` 包装形态到达 execute
- **THEN** 节点先解包 widget 标量再进入 schema 校验，合法填写正常执行；不解包直接校验导致「XX必须是文本」等恒误报属缺陷
