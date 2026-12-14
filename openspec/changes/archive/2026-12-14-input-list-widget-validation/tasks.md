# Tasks: 修复 is_input_list 节点 widget 先校验后解包的顺序缺陷

## 1. 规格

- [ ] 1.1 proposal.md 落盘；`openspec validate --strict` 通过；规格提交（spec: 前缀）

## 2. 实现

- [ ] 2.1 回归测试先落盘并确认 RED（复现宿主报错「文件名前缀必须是文本」）
- [ ] 2.2 `save_psd.py`：widget 解包提前到 `validate_parameters` 之前
- [ ] 2.3 `combine_psd_units.py`：同序修复（layout_mode/spacing/spacing_color）
- [ ] 2.4 规格增量合并至 `openspec/specs/node-package/spec.md`；全量 pytest + Ruff
- [ ] 2.5 `verify_delivery.py --create` 再生交付清单；实现提交（fix: 前缀）

## 3. 收尾

- [ ] 3.1 变更归档至 `openspec/changes/archive/2026-12-14-input-list-widget-validation/`；验证报告三态标注（离线已验 / 待用户宿主验证）
