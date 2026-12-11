# delivery-verification Delta

## MODIFIED Requirements

### Requirement: Manifest integrity

`resources/delivery_manifest.json` SHALL 覆盖根入口文件、`nodes/`、`core/`、`tools/`、`docs/`（含生成帮助）、`openspec/`、`web/`、`resources/` 及 `examples/` 示例工作流的 SHA256。

#### Scenario: Verification passes

- **WHEN** 运行 `python tools/verify_delivery.py`
- **THEN** 全部清单记录匹配；任一文件被修改则校验失败并指出路径

#### Scenario: Examples are covered

- **WHEN** 修改任一 `examples/*.json` 示例工作流
- **THEN** 交付校验失败并指出该示例路径

#### Scenario: Manifest regeneration

- **WHEN** 维护者完成验证后运行 `--create`
- **THEN** 清单按当前文件重新生成，且包含 `web/`、`openspec/` 与 `examples/`
