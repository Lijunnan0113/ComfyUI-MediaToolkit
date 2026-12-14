# delivery-verification Delta

## MODIFIED Requirements

### Requirement: Honest verification records

验证报告 SHALL 区分离线执行、模拟 API 与用户宿主待验证项；未实际执行的 GPU、模型、线上服务与 UI 效果不得标记为通过。测试统计口径 SHALL 与可复现的收集/通过/跳过计数一致，不得沿用与本机行为不符的历史总数。

#### Scenario: Pending user acceptance

- **WHEN** 实际 ComfyUI 加载、界面渲染或付费 API 未执行
- **THEN** 对应条目在 `docs/验证报告.md` 中标注"待用户手动验证"

#### Scenario: Test statistics match reproducible runs

- **WHEN** 验证报告引用测试结果
- **THEN** 引用收集/通过/跳过的分解口径（如 469 收集 / 通过 / 跳过，按环境注明 colour 与旧源码依赖的影响），历史总数（如 Windows 432）仅作历史记录并标注其运行前提
