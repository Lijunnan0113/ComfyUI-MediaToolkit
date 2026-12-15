# Tasks: 保存PSD文件在自定义输出路径下不再生成PNG预览

## 1. 规格（先于实现）

- [ ] 1.1 proposal.md 落盘（用户 2026-12-14 决定，方案 A）
- [ ] 1.2 node-package 规格增量（MODIFIED：自定义路径不生成预览）
- [ ] 1.3 `openspec validate --strict` 通过；规格提交（spec: 前缀）

## 2. 实现

- [ ] 2.1 `save_psd.py`：`_save_single` 接受 `save_preview` 标志（`output_path` 非空 → False），跳过预览渲染与 PNG 写入，`images` 仅含 PSD
- [ ] 2.2 `test_psd_nodes.py`：自定义路径用例断言仅 PSD、无 PNG；留空用例断言仍有 PNG；多批次自定义路径断言每批仅 PSD
- [ ] 2.3 Schema description/tooltip 同步；`export_node_help.py` 再生文档与 schema 清单
- [ ] 2.4 全量 pytest + Ruff；`verify_delivery.py --create` 再生交付清单
- [ ] 2.5 验证报告补小节（三态标注）；实现提交（feat: 前缀）

## 3. 收尾

- [ ] 3.1 规格增量合并至 `openspec/specs/node-package/spec.md`；变更归档至 `openspec/changes/archive/2026-12-14-savepsd-no-preview-on-custom-path/`
