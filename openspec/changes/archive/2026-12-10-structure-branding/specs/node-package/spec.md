# node-package Delta

## MODIFIED Requirements

### Requirement: Generated help stays in sync

节点帮助与 `resources/schema_manifest.json` SHALL 由 `tools/export_node_help.py` 从 Schema 生成至 `docs/nodes/`，生成结果是唯一参数说明副本。

#### Scenario: Regeneration is stable

- **WHEN** Schema 未变时重跑生成器
- **THEN** `docs/nodes/*.md` 与 `schema_manifest.json` 字节不变

## ADDED Requirements

### Requirement: Test host isolation

测试宿主目录 SHALL 每进程独立（`tempfile.mkdtemp`），不得跨进程残留测试文件或污染生成的文件选项。

#### Scenario: No cross-run residue

- **WHEN** 运行测试套件后独立执行 `tools/export_node_help.py`
- **THEN** 生成的文件选项中不包含测试产生的临时文件
