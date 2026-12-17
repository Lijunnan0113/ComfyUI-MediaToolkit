# 04 · 实现节点入口，暂不注册

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 04。先核对 02、03 的实际函数签名。

**读** [PS-01 与 PS-05](../specs/photoshop-object-selection/spec.md)、[设计 §1、§3 首段](../design.md)、`nodes/color/apply_white_balance.py`、`core/workflow.py`、`tests/sdk_harness.py`。用固定 SDK 的 `_io.py` 和 `execution.py` 核对列表与类型。

**只改** `nodes/segmentation/photoshop_object_selection.py` 和 `tests/integration/test_photoshop_selection.py`。若中断检查确需公开，可原地调整 `core/workflow.py` 同一函数与直接引用，保留旧调用行为。不要改 extension.py。

1. 测试直接导入新类，按 PS-01 逐项核对 V3 Schema。类型用 `io.Custom("BOX")`，维持原图和单框两个必接输入、一个普通 MASK 输出。中文提示说明坐标、单图、桌面鼠标和掩码极性。
2. 实现 `PhotoshopObjectSelection`。宿主传 `image=[tensor]`、`crop_box=[[x1,y1,x2,y2]]`。只去一层包装，传宿主 temp 根目录及已有中断检查给核心服务。一次调用，一次 io.NodeOutput。坐标、PNG、原库错误继续由核心模块处理。
3. 用两张不同像素图分别构造双项列表与 B=2 张量，再测空列表、双框和单值嵌套多框。验证零次写图、零次原库调用。合法输入用公开 API 替身和真实 PNG，核对 MASK 内容。执行器调度留给 06。

**跑** `.venv/bin/python -m pytest tests/unit/test_photoshop_selection.py tests/integration/test_photoshop_selection.py tests/unit/test_architecture_dependencies.py -q`。若改动中断函数，加跑 `tests/unit/test_legacy_workflow_utilities.py`。

交接写类名、模块路径、宿主包装与非法输入计数，停在 04。
