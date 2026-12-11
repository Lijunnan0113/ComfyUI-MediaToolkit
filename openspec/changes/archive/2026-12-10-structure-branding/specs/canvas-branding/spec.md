# canvas-branding Delta

## ADDED Requirements

### Requirement: Category palette

前端扩展 SHALL 在 `beforeRegisterNodeDef` 为每个 MediaToolkit 分类设置节点类默认 `color`/`bgcolor`，未知分类回退默认色且不抛异常。

#### Scenario: Register with palette

- **WHEN** 前端注册 category 为 `MediaToolkit/色彩` 的节点
- **THEN** 节点类获得该分类配色，七个分类配色互不相同

### Requirement: Instance state untouched

系统 SHALL NOT 定义 `nodeCreated`/`loadedGraphNode` 等写实例颜色的钩子。

#### Scenario: No instance hooks

- **WHEN** 检查注册的扩展对象
- **THEN** 不存在 `nodeCreated` 或 `loadedGraphNode`

### Requirement: Palette-schema parity

配色表 key SHALL 与 `resources/schema_manifest.json` 的 category 集合完全一致，并由测试锁定。

#### Scenario: Drift detection

- **WHEN** schema_manifest 出现配色表未覆盖（或多余）的分类
- **THEN** `tests/unit/test_web_branding.py` 失败
