# Delivery Verification Specification

## Purpose

交付完整性由清单校验保证：维护的源文件、生成文档、前端资产与资源逐项记录 SHA256。验证报告如实区分离线执行、模拟 API 与用户宿主待验证项，未执行内容不得标记为通过。

## Requirements

### Requirement: Manifest integrity

`resources/delivery_manifest.json` SHALL 覆盖根入口文件、`nodes/`、`core/`、`tools/`、`docs/`（含生成帮助）、`openspec/`、`web/`、`resources/` 的 SHA256。

#### Scenario: Verification passes

- **WHEN** 运行 `python tools/verify_delivery.py`
- **THEN** 全部清单记录匹配；任一文件被修改则校验失败并指出路径

#### Scenario: Manifest regeneration

- **WHEN** 维护者完成验证后运行 `--create`
- **THEN** 清单按当前文件重新生成，且包含 `web/` 与 `openspec/`

### Requirement: Honest verification records

验证报告 SHALL 区分离线执行、模拟 API 与用户宿主待验证项；未实际执行的 GPU、模型、线上服务与 UI 效果不得标记为通过。

#### Scenario: Pending user acceptance

- **WHEN** 实际 ComfyUI 加载、界面渲染或付费 API 未执行
- **THEN** 对应条目在 `docs/验证报告.md` 中标注"待用户手动验证"
