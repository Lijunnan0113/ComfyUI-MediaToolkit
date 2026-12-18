# 06 · 用固定 SDK 验证单次执行与列表调度

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 06。先核对 05 的注册 ID。

本阶段目标：使用固定 SDK 验证单次实际执行中的列表包装、节点调度、原库调用次数和结果回传。经职责边界复核，跨队列缓存与调度由 ComfyUI 宿主管理，本阶段取消跨队列缓存模拟、祖先缓存签名变化模拟、多次排队执行次数模拟与失败后重新排队模拟框架（原 06B 跨队列缓存模拟未执行）。

**读** [PS-01、PS-05](../specs/photoshop-object-selection/spec.md) 以及固定 `.agents/sdk-reference/execution.py` 的 `_async_map_node_over_list`、`merge_result_data`、`get_output_from_returns`。

**主要改** `tests/integration/test_photoshop_selection.py`。只在新测试证实本功能有缺陷时修复对应的新增节点或核心模块。保留 ComfyUI 默认缓存契约与现有缓存属性验证，禁止修改固定 SDK、运行时缓存机制或其他业务节点，不新增队列模拟器。

1. 使用固定 SDK 的真实 `_async_map_node_over_list`、`merge_result_data` 与 `get_output_from_returns`，串联单值非列表上游、`PhotoshopObjectSelection` 与普通非列表下游，验证单图单框合法执行（含 BOX 载荷为 `list`、`tuple` 及 `np.int64` 列表）。
2. 验证 BOX 四个坐标保持为同一个值到达，单次合法执行写入 `input.png` 一次、调用 `ps_select.select_by_bbox` 一次（四项 BBox 均为 Python `int`），结果回传后下游收到一个完整 `[1,H,W]` CPU float32 `MASK`（白/灰/黑及框外像素一致）。
3. 通过同一真实 SDK 调度路径验证双图单框、单图双框、双图双框、空图列表、空框列表、B=2 张量及嵌套多框均被拒绝并抛出中文 `ValueError`，且非法输入零写入（`input.png` 与总写图均为 0）、零原库加载与调用、临时目录无遗留、下游无执行与输出。
4. 明确区分测试边界：真实运行固定 SDK 的 `_async_map_node_over_list`、`merge_result_data`、`get_output_from_returns`、V3 节点执行路径、真实核心服务与真实 PNG 输入写入及掩码读取；测试模拟部分为 `tests/sdk_harness.py` 提供的宿主模块、`folder_paths` 临时目录重定向、`comfy.model_management` 宿主环境、测试上下游节点、`ps-select` 公开 API 替身，以及未启用该回调的 `nodes.before_node_execution` 最小替身；未执行部分为完整 ComfyUI 宿主 DAG 调度、真实 Windows Photoshop 操作及已取消的 06B 跨队列缓存模拟。

**跑** `.venv/bin/python -m pytest tests/unit/test_photoshop_selection.py tests/integration/test_photoshop_selection.py tests/integration/test_workflow_surface_baseline.py -q`。

交接写实际计数、固定 SDK 覆盖与模拟边界，停在 06。
