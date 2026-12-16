# 实施任务

逐项证据见[验证报告](../../../../docs/验证报告.md)，编号对应[验收矩阵](acceptance.md)。

## 0. 确认基线

- [x] 0.1 阅读 [proposal.md](proposal.md)、[design.md](design.md) 和 [规格增量](specs/api-image-generation/spec.md)。核对基线后的代码变化、当前分支和工作区，保留用户修改。
- [x] 0.2 用仓库虚拟环境跑基线，记录跳过项。按阶段先复现再修复，按重构方案 §5 留存证据。查阅 comfy-custom-nodes 技能、固定 SDK 及需要的 CLI 指引，记录降级情况。
- [x] 0.3 核对本提案规格提交已经位于实现提交之前。拟增行为有变化时先修订并提交规格，再写对应实现。

## 1. 阶段 A · 可靠性

- [x] 1.1 P0 / A01–A02。先补同画布换地址和旧遮罩重载的独立回归，修复明文绑定，区分切换失效和主动清空。
- [x] 1.2 P0 / A03。经节点生命周期清除全局事件、控件引用和延迟任务，验证删除、重建与撤销。测试不依赖手动清理才能通过。
- [x] 1.3 P1 / A04。修复有上限的下载短读校验，核对 POST、分块、未知长度和大小边界。
- [x] 1.4 P1 / A05–A06。分类 RunningHub 查询错误，验证计数、预算、取消及最后可用原因。
- [x] 1.5 P1 / A07。记录生成端拒绝后的补位现状及 DEC-01 结论。按已确认的停止补位策略（含 429）独立提交规格和验收增量，再实施。
- [x] 1.6 P2 / A08。分开验证宿主中断和传输错误，纠正接受普通 RuntimeError 即通过的取消断言。
- [x] 1.7 P2 / A09–A10。核对超时、auto 与分辨率的实际请求和日志，仅校正说明及可见反馈，按 Schema 重新导出。
- [x] 1.8 独立验收 A 并提交，记录 A 的提交作为 B 的性能基线。

## 2. 阶段 B · 性能

- [x] 2.1 B01、B03。先测编码、序列化、请求数量和峰值内存，记录测量环境与对照数据。
- [x] 2.2 B01。为同批相同载荷复用不可变字节，保留每次独立传输。覆盖五个分支、纯文本与参考图、上传与查询。
- [x] 2.3 B02。复测取消、失败隔离、跨批隔离、原尺寸图片和记账，明确迁移受构造次数变化影响的测试。
- [x] 2.4 B03。按同条件重测，记录前后数据、可解释的差异与限制。独立验收 B 并提交。

## 3. 阶段 C · 结构

- [x] 3.1 C01–C02。先检查 `tests/fixtures/legacy_contracts.json`、`resources/node_manifest.json`、`resources/delivery_manifest.json`，记录 B 阶段接口与行为快照。
- [x] 3.2 按设计提取媒体处理和批次调度。统一使用 B 阶段的请求表示和显式结果记录，减少隐式元组及多组同步数组。
- [x] 3.3 C01–C03。复查依赖、打包、帮助、旧工作流兼容和取消边界。核对与 B 的差异，独立验收 C 并提交。

## 4. 每阶段检查与最终交付

- [x] 4.1 各阶段验收后仅将已落实的需求同步至 `openspec/specs/api-image-generation/spec.md`。已逐条比对增量中的 9 个需求。
- [x] 4.2 将按阶段的基线、复现、测试及未验证项写入验证报告，按需更新手动验收清单。不手工编辑生成帮助和 Schema 清单。
- [x] 4.3 全部阶段完成后归档至 `openspec/changes/archive/2026-12-16-improve-api-image-reliability/`。按实际日期修正归档后相对链接，重新生成交付清单，再做最终检查。按文件名暂存。不自动推送。

在仓库根目录使用以下检查。Schema 或帮助变化时先跑导出。JS 语法检查不能替代 stub 行为测试。交付清单覆盖 OpenSpec 文档，任务勾选、归档和报告变化后也要重新生成。

```bash
source .venv/bin/activate
python tools/export_node_help.py
python -m pytest -q tests/integration/test_api*.py tests/unit/test_api_image.py
python -m pytest -q -s tests/integration/benchmark_api_image.py
python -m pytest -q -s tests/integration/snapshot_api_image.py
node --check web/api_key.js
node --check web/api_linkage.js
python -m pytest -q
ruff check .
python -m compileall -q core nodes
openspec validate --all --strict
python tools/verify_delivery.py --create
python tools/verify_delivery.py
git diff --check
git status -sb
```

## 提交与验证记录

| 阶段 | 状态 | 提交及离线证据 |
|---|---|---|
| 规格 | 已提交 | 6d0b4ce 与 DEC-01 ac3b83d |
| A | 已验证 | cdc84be，A01–A10 |
| B | 已验证 | ff71a0f，B01–B03，五轮数据见验证报告 |
| C | 已验证 | 97eee60，C01–C03，10 组快照一致 |
