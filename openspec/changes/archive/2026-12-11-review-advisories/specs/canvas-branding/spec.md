# canvas-branding Delta

## MODIFIED Requirements

### Requirement: Category palette

前端扩展 SHALL 在 `beforeRegisterNodeDef` 仅对 category 以 `MediaToolkit/` 开头的节点设置类默认 `color`/`bgcolor`；其他分类（宿主核心节点、第三方包）不写任何颜色，不抛异常。

#### Scenario: Register with palette

- **WHEN** 前端注册 category 为 `MediaToolkit/色彩` 的节点
- **THEN** 节点类获得该分类配色，七个分类配色互不相同

#### Scenario: Foreign categories untouched

- **WHEN** 注册 category 为 `Other/Vendor` 或无 category 的节点
- **THEN** 节点类不获得任何颜色赋值（保持宿主原值），不抛异常
