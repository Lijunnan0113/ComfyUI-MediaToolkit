# 08 · 只做归档和最终核对

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 08。不得重新开发节点、重新合并规格或操作专机。

1. 确认 07 实现提交存在，`git status -sb` 无未交付的本变更代码。逐条比对两份增量与正式规格。必须有 PS-01～05 和四项注册修改，60 个 V3 节点、58 条旧映射。确认手动清单已承接设计 §5，专机验收仍待用户执行。
2. 如果 07 未提交或正式规格缺项，停止归档并指出需补的内容。前置满足时将 08 记录为准备归档，勾选后运行下列命令。07 已合并规格，所以这里用 --skip-specs 防止重复合并。

```bash
source .venv/bin/activate
openspec archive add-photoshop-object-selection --skip-specs -y
openspec validate --all --strict
python -m pytest tests -q
python -m ruff check .
```

3. 确认活动目录已移至实际归档日期目录，检查相对链接和清单。若归档后还需修改交接记录，在归档的 tasks.md 写入实测结果，然后执行 `python tools/verify_delivery.py --create` 和 `python tools/verify_delivery.py`。只暂存本次归档移动、必要的链接修复和交付清单。核对暂存范围，执行 `git diff --cached --check` 后本地提交归档。
4. 若中途失败，根据目录实际位置恢复未完成标记，记录阻塞。已移动时从归档目录续做核对，不重新创建变更或再次运行 archive。

最终报告列出实现和归档哈希、测试与跳过数、公开 API 调用证据、未实测的 BOX 接口与 Windows 验收、遗留文件。停止，不推送。
