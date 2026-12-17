# 07 · 同步正式规格、文档并提交实现

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 07。确认 01～06 均通过且成果实际存在。保留活动目录，归档交给 08。

**读** [提案](../proposal.md)、[设计 §4～5](../design.md#4-依赖和运行约束)、[功能增量](../specs/photoshop-object-selection/spec.md)、[注册增量](../specs/node-package/spec.md) 和仓库规范 §13～15。先核对工作区，区分本变更各轮文件与用户其他改动。

1. 将功能增量写入 `openspec/specs/photoshop-object-selection/spec.md`，补正式 Purpose 和 Requirements。按完整同名条目合并 node-package 的四项 MODIFIED，保留无关条目并同步 Purpose。每条只出现一次。
2. 核对 `openspec/project.md`、`docs/架构与开发规范.md`、README 的现行节点数。保留历史记录。README 说明同解释器安装原版 wheel、连线和临时文件。把设计 §5 转入手动清单，维护已知限制、验证报告及分项记录。区分真实计算、模拟、跳过与未执行的专机验收。
3. 用下列命令验收。文档与测试记录以实际输出为准。若代码测试失败，定位所属轮次，记录未完成项，禁止削弱断言或宣称已交付。

```bash
source .venv/bin/activate
python tools/export_node_help.py
python -m pytest tests -q
python -m ruff check .
openspec validate --all --strict
```

4. 更新交接与 07 勾选，再运行 `python tools/verify_delivery.py --create` 和 `python tools/verify_delivery.py`。用 `git status --short` 核对新增文件，按文件名暂存 01～07 本变更全部实现、测试、生成文件、规格和文档。检查 `git diff --cached --check` 和暂存范围，保证没有混入用户文件。
5. 在含 ef583de 的同一分支本地提交 `feat: 接入 ps-select 实现 Photoshop 对象选择节点`。若提交没有成功，撤销本轮完成标记并同步清单，保留实现改动，明确报告。提交成功后在回复中给出哈希，停在 07。
