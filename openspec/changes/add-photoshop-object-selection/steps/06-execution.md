# 06 · 用固定 SDK 验证调用次数

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 06。先核对 05 的注册 ID。

**读** [PS-01、PS-05](../specs/photoshop-object-selection/spec.md)、固定 `.agents/sdk-reference/execution.py` 的 `_async_map_node_over_list`、`merge_result_data`，以及 `tests/unit/test_load_psd_cache.py` 的队列测试。缓存签名参考 `tests/unit/test_video_ancestor_cache.py`。

**主要改** `tests/integration/test_photoshop_selection.py`。只在新测试证实本功能有缺陷时修复对应的新增节点或核心模块。保留默认缓存，不修改 SDK 或其他业务节点。

1. 使用固定 SDK 的真实列表映射与结果合并逻辑，模拟只产出一个 BOX 值的上游和消费 MASK 的下游。验证四个坐标作为一个值到达、PNG 一张、原库一次、下游一张正确的 MASK。双图、双框无桌面调用。
2. 按下表分别记录输入 PNG 写入数、公开 API 调用数、下游实际执行数和可复用结果。只替换外部原库，缓存使用固定 SDK 签名与缓存实现。不能用自己写的 if 模拟命中后把预期计数当证据。

| 场景 | 新增原库调用数 |
|---|---:|
| 不在输出依赖路径 | 0 |
| 第一次执行 | 1 |
| 同一签名命中缓存 | 0 |
| 单独改变原图祖先签名、再单独改变框祖先签名 | 各 1 |
| 新签名首次失败，任务已结束后显式重排队 | 两轮各 1，失败轮下游 0 |

3. 验证中断不被转成普通错误，失败和中断无成功缓存。分清固定执行器实际跑过的部分和测试模拟的图调度。完整宿主未跑，明确标注。

**跑** `.venv/bin/python -m pytest tests/unit/test_photoshop_selection.py tests/integration/test_photoshop_selection.py tests/integration/test_workflow_surface_baseline.py -q`。

交接写实际计数、执行器覆盖与模拟边界，停在 06。
