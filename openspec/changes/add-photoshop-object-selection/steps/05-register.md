# 05 · 注册并证明缺少原库仍能加载

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 05。先确认 04 的类可导入。

**读** [注册增量](../specs/node-package/spec.md)、[PS-01、PS-03](../specs/photoshop-object-selection/spec.md) 和 `extension.py` 的同类注册方式。

**改动范围** `extension.py`、下列命令中的注册基线测试、生成器的实际产物。Schema 说明有误时只回到 04 的节点文件修正。不要改冻结契约、迁移源清单、web 或全包依赖。

1. 先写新节点注册断言并扩展缺依赖测试。更新 NATIVE_ADDITIONS，保留原有 59 个节点的断言。再显式注册 04 的类。
2. 验证 60 个唯一 ID，迁移映射仍为 58 条。差集恰为 MediaToolkit_GenerateImageByAPI 和 MediaToolkit_PhotoshopObjectSelection。缓存钩子、隐藏值与输出根集合不变。
3. 屏蔽 ps_select、pythoncom 和 win32com，确认全部 Schema 可发现，只有使用缺失能力时明确失败。执行生成器，核对新增帮助与分割配色。若发现其他硬编码注册数，逐处证实关联，不能全仓替换数字。

**跑**

```bash
.venv/bin/python tools/export_node_help.py
.venv/bin/python -m pytest -q tests/integration/test_native_schemas.py tests/integration/test_optional_resources.py tests/integration/test_workflow_surface_baseline.py tests/unit/test_psd_upload.py tests/unit/test_web_branding.py tests/integration/test_photoshop_selection.py
```

交接写注册数、差集、缺依赖结果和生成文件，停在 05。
