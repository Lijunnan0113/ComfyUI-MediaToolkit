# Delivery Verification Specification — 变更增量（2026-12-13-migrate-haigc-psd）

## MODIFIED Requirements

### Requirement: Manifest integrity

`resources/delivery_manifest.json` SHALL 覆盖根入口文件、`nodes/`（含 `nodes/psd/`）、`core/`（含 `core/psd_*.py`）、`tools/`、`docs/`（含生成帮助）、`openspec/`、`web/`（含 `web/psd_upload.js`）、`resources/` 的 SHA256。

#### Scenario: Verification passes

- **WHEN** 运行 `python tools/verify_delivery.py`
- **THEN** 全部清单记录匹配；任一文件被修改则校验失败并指出路径

#### Scenario: Manifest regeneration

- **WHEN** 维护者完成验证后运行 `--create`
- **THEN** 清单按当前文件重新生成，且包含 `web/` 与 `openspec/`

### Requirement: Honest verification records

验证报告 SHALL 区分离线执行、模拟 API 与用户宿主待验证项；未实际执行的 GPU、模型、线上服务与 UI 效果不得标记为通过。PSD 实际文件读写、上传按钮与路由在真实 PromptServer 的行为、100GB body 上限的实际影响 SHALL 标注「待用户手动验证」。

#### Scenario: Pending user acceptance

- **WHEN** 实际 ComfyUI 加载、界面渲染或付费 API 未执行
- **THEN** 对应条目在 `docs/验证报告.md` 中标注"待用户手动验证"

#### Scenario: PSD acceptance boundaries

- **WHEN** 汇总本轮验证证据
- **THEN** 离线证据包含 Schema/契约/降级/上传路由 mock 测试；PSD 真实读写与前端按钮实际交互标注为用户宿主待验证
