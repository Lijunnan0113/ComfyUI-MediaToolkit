# Tasks: 保存PSD文件支持自定义输出路径

## 1. 规格

- [ ] 1.1 proposal.md 落盘（方案 1 语义与已知限制）
- [ ] 1.2 `openspec validate --strict` 通过；规格提交（spec: 前缀）

## 2. 实现

- [ ] 2.1 `save_psd.py`：Schema 加可选 `output_path`；execute 解包 + `%date`/`%time` 替换；非空时绕过 output 约束（normpath、makedirs、失败中文报错）
- [ ] 2.2 `_save_single`/`_execute_batched` 接受显式输出目录（None = 宿主 output）
- [ ] 2.3 契约测试新增输入豁免；单元测试（替换/创建/失败报错/留空不变）
- [ ] 2.4 `export_node_help.py` 再生；`verify_delivery.py --create`；全量 pytest + Ruff

## 3. 收尾

- [ ] 3.1 验证报告补小节（三态标注）；实现提交（feat: 前缀）
