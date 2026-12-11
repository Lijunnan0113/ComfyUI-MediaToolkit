# Canvas Branding Specification

## Purpose

画布按功能分类着色（E-08）。该能力只影响画布呈现：为七个功能分类设置节点类默认标题与背景色，未知分类回退默认色；不改变 Schema、输入输出、缓存语义，也不写入用户工作流 JSON。

## Requirements

### Requirement: Category palette

前端扩展 SHALL 在 `beforeRegisterNodeDef` 为每个 MediaToolkit 分类设置节点类默认 `color`/`bgcolor`，未知分类回退默认色且不抛异常。

#### Scenario: Register with palette

- **WHEN** 前端注册 category 为 `MediaToolkit/色彩` 的节点
- **THEN** 节点类获得该分类配色，七个分类配色互不相同

### Requirement: Instance state untouched

系统 SHALL NOT 定义 `nodeCreated`/`loadedGraphNode` 等写实例颜色的钩子；用户手改颜色不被覆盖，保存的工作流 JSON 不新增包内配色字段。

#### Scenario: No instance hooks

- **WHEN** 检查注册的扩展对象
- **THEN** 不存在 `nodeCreated` 或 `loadedGraphNode`

### Requirement: Palette-schema parity

配色表 key SHALL 与 `resources/schema_manifest.json` 的 category 集合完全一致，并由测试锁定（集合相等，而非子串包含）。

#### Scenario: Drift detection

- **WHEN** schema_manifest 出现配色表未覆盖（或多余）的分类
- **THEN** `tests/unit/test_web_branding.py` 失败

### Requirement: Loadable declaration and offline check

包 SHALL 以 `WEB_DIRECTORY` 与 `[tool.comfy] web` 指向同一 `web` 目录；JS SHALL 通过 `node --check` 与离线 stub 加载验证。

#### Scenario: Offline verification

- **WHEN** 运行 `node tests/verify_branding_js.js`
- **THEN** 恰好注册一个扩展 `MediaToolkit.Branding` 并完成配色与回退断言
