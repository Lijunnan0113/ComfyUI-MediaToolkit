# 2026-12-17 Photoshop 对象选择节点离线验证

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

范围：`add-photoshop-object-selection` 的 01～06 阶段离线成果（正式规格已同步，07C 全量验证已完成，08 归档尚未执行）。实现见 [核心模块](../../core/photoshop_selection.py)与[节点入口](../../nodes/segmentation/photoshop_object_selection.py)，正式规格见 [photoshop-object-selection](../../openspec/specs/photoshop-object-selection/spec.md)。测试见[核心单元回归](../../tests/unit/test_photoshop_selection.py)与[节点集成回归](../../tests/integration/test_photoshop_selection.py)。以下证据来自各阶段实际执行结果；原库调用均通过测试内公开 API 替身完成，未操作真实 Photoshop。

## 实际执行的业务逻辑

- **坐标转换。** `crop_box_to_bbox(crop_box, width, height)` 接受四元素 list 或 tuple 的 Python / NumPy 整数坐标（拒绝布尔、浮点、字符串等），返回四个 Python `int` 的 `(left, top, width, height)`，区间为 `[x1,x2) × [y1,y2)`。原图尺寸为 6570×4380，输入坐标为 `[np.int64(1406), np.int64(935), np.int64(5166), np.int64(3351)]`，实测返回 `(1406, 935, 3760, 2416)`，四项均 `type(v) is int`；8×5 图像上 `[0,0,8,5]` 与 `[7,4,8,5]` 分别得到 `(0,0,8,5)` 与 `(7,4,1,1)`。
- **真实 PNG 写入与掩码解码。** `select_photoshop_mask` 在本地临时工作区写原尺寸 RGB `input.png`，保持原图尺寸、方向和像素位置，不裁切、不缩放；浮点 RGB 按 float32 乘 255 后截断为 uint8，例如 0.5 量化为 127，原始输入张量不被修改。节点使用本地临时文件，不涉及网络上传。从本次返回的 `mask_path` 读取真实 PNG，按灰度强度 `/255` 返回 CPU float32 MASK `[1,H,W]`。8×5 与 7×4 两图分别得到 `[1,5,8]` 与 `[1,4,7]`。
- **MASK 软边缘与框外像素。** 替身写出的原尺寸掩码在选中、灰阶、黑色与框外区域分别取 255、128、0、200 灰度；回读值为 1、`128/255`、0、`200/255`，绝对误差不超过 `1e-7`。框外非零像素保留，未按框裁切，也未二值化或重采样；临时目录删除后掩码张量仍可读，输入张量与坐标未被修改。
- **独立临时工作区。** 每次有效执行在宿主 temp 下新建 `mediatoolkit-ps-` 独立目录，两次执行目录不同，不共用文件；正常成功后只删除本次目录，邻居文件与相邻任务目录保持不变。
- **失败、清理与中断边界。** 调用前准备失败时清理本次目录并保留原始异常；进入原库调用后失败、原库异常、取消或 `TIMEOUT` 保留本次目录与原库诊断（`stage`、`error_code`、原因、`run_directory`、`pending_cleanup`、`cleanup_errors`），不自动重试、不删除原库锁或邻居文件；`result.ok=False` 时即使 `mask_path` 有效也不读取；成功取得有效 Mask 后清理失败仅告警，仍返回有效掩码且不再次调用；`pending_cleanup` 或 `cleanup_errors` 为真时保留目录并告警。非法输入在写图与加载原库前报中文 `ValueError`，零写入、零调用、无目录遗留。
- **平台与缺依赖行为。** 非 Windows 或 32 位 Windows 在执行时明确报当前平台不支持；64 位 Windows 缺少 `ps_select` 时明确报未安装 `ps-select 0.1.3`。平台与依赖均在执行期检查，不自动安装、不改设置、不写入 PNG、不遗留工作区，也不返回伪造输出。
- **节点注册与 Schema。** `MediaToolkit_PhotoshopObjectSelection`（显示名「Photoshop 对象选择」，分类 `MediaToolkit/分割`）按 `image: IMAGE`、`crop_box: BOX` 顺序声明两个必填输入，槽 0 输出非列表 `MASK`；`is_input_list=True`、`is_output_node=False`、`not_idempotent=False`、无隐藏值、未覆写 `fingerprint_inputs`。注册后当前节点总数为 60，迁移映射保持 58 条（49 CHW + 9 HAIGC-PSD）；节点帮助与 `resources/schema_manifest.json` 由 `tools/export_node_help.py` 生成，两次运行字节一致。
- **缺少可选依赖的冷启动。** 隔离依赖的集成测试在子进程中屏蔽 `psd_tools`、`pytoshop`、`ps_select`、`pythoncom`、`win32com`、`win32api`、`win32con`、`win32gui` 等可选库后导入扩展：导入与注册阶段不尝试加载 `ps_select`，60 个节点 Schema 均可发现；执行 Photoshop 对象选择时仅在缺少平台或依赖处明确失败，图像保存调用为零且无工作区遗留。普通机器或未安装 `ps-select` 时节点仍可加载，仅该功能执行失败。

## 模拟的原库行为

- **公开 API 替换。** 测试通过替换内部加载点注入 `ps-select` 公开 API 替身，不导入真实 `ps_select`，不启动 Worker 或 Photoshop。替身按真实调用参数断言 `image_path`、`bbox`、`output_dir`、`export_mask=True`、`close_document=True`，打开本次 `input.png` 核对 PNG 格式、RGB 通道、原尺寸、像素方向与量化，并在本次目录写出真实原尺寸掩码 PNG。
- **调用次数与参数。** 合法单图单框每次实际执行只写一张 `input.png`、只调用 `select_by_bbox` 一次，`BBox(left, top, width, height)` 四项均为 Python `int`；非法输入、调用前中断与缺依赖时原库调用次数为零。
- **中断与失败。** 用 `BaseException` 子类替身验证宿主中断原样传播（创建目录前、写图后调用前、同步调用返回后），不读取或交付 MASK；用可编程替身覆盖 `ok=False` 的多种错误码、`TIMEOUT` 与 `pending_cleanup`、原库抛异常、掩码缺失/损坏/伪装 PNG/尺寸错误、成功后的清理异常与待清理状态。未执行真实 `KeyboardInterrupt`、真实 `ps_select` Worker 或真实 Photoshop 桌面操作。

## 固定 SDK 验证

- 使用[固定 SDK](../../.agents/sdk-reference/SOURCE.json) `08ff3c11` 的 `execution.py`（SHA256 `3ce8f730e5a64c25c596351b4173edcf5a6948e8486d3531bd7d319f1eb114af`），经 AST 提取并执行真实 `_async_map_node_over_list`、`merge_result_data`、`get_output_from_returns`，串联单值非列表上游、目标节点与普通非列表下游。
- 单图单框（BOX 为 list、tuple 与 NumPy `int64` 列表三种形态）：上游合并后得到 `image=[tensor]`、`crop_box=[[x1,y1,x2,y2]]`，节点调度 1 次、原库 1 次、`input.png` 写 1 次，BBox 四项均为 Python `int`；普通下游收到完整 `[1,H,W]` CPU float32 `MASK`，白/灰/黑及框外像素与预期逐项一致。
- 非法列表与批次（双图单框、单图双框、双图双框、B=2 张量、嵌套多框、空图列表、空框列表）经同一 SDK 调度均被拒绝并抛出中文 `ValueError`；`input.png` 与总写图次数为 0，原库加载与调用为 0，临时目录无遗留，下游无调度与输出。
- 测试模拟部分包括 [sdk_harness](../../tests/sdk_harness.py) 提供的宿主模块、`folder_paths` 临时目录重定向、`comfy.model_management` 宿主环境、测试上下游节点及 `ps-select` 公开 API 替身；`nodes.before_node_execution` 使用未启用该回调的最小替身。未运行完整 ComfyUI 宿主 DAG 调度器；跨队列缓存与调度由 ComfyUI 宿主管理，未做模拟。缓存声明通过 Schema 与类属性检查，沿用宿主默认缓存。

## 测试数量与执行范围

- 核心单元测试 [tests/unit/test_photoshop_selection.py](../../tests/unit/test_photoshop_selection.py)：**112 passed / 0 failed / 0 skipped**（03 阶段结束时记录，含坐标转换、PNG 往返、失败清理与中断）。
- 节点集成测试 [tests/integration/test_photoshop_selection.py](../../tests/integration/test_photoshop_selection.py)：**25 passed / 0 failed / 0 skipped**（06 阶段结束时记录，含 14 个节点入口用例与 11 个固定 SDK 用例）。
- 06 阶段三文件关联回归（上述两份测试与[接口基线](../../tests/integration/test_workflow_surface_baseline.py)）：**143 passed / 0 failed / 0 skipped**，包含前两项与接口基线用例，不是新增的独立用例数。
- 05 阶段当时记录 **157 项相关测试通过**；其执行范围与上述阶段记录存在重叠。上述各阶段数量不能直接相加作为独立用例总数。
- 05 阶段隔离依赖冷启动、注册契约与生成帮助核对已完成。07B 定向复跑两份测试为 **137 passed**、三文件为 **143 passed**（均 0 failed / 0 skipped），与阶段记录一致。
- 07C 在基线 `1b11bfa` 执行全量 `.venv/bin/python -m pytest tests -q`：**1187 passed / 0 failed / 172 skipped / 520 warnings**。跳过为旧源码基线缺失的即时对照 136 项与缺 `colour-science` 的组合测试 36 项；520 条警告均来自固定 SDK `comfy_api.internal` 的 `asyncio.iscoroutinefunction` 弃用提示。`.venv/bin/python -m ruff check .` 通过，`openspec validate --all --strict` 8 passed / 0 failed，`git diff --check` 无输出。节点帮助重导出核对 60 个注册节点、60 个唯一 ID、58 条迁移映射，基线 `1b11bfa` 原有 59 个节点 Schema 全字段一致，原生新增差集为 `MediaToolkit_GenerateImageByAPI` 与 `MediaToolkit_PhotoshopObjectSelection`，冻结契约与迁移映射文档未变。

## 尚未执行的专机验收

真实 Windows 专机上的以下项目均**待用户手动验证**，不包含在本记录内：

- `ps-select 0.1.3` wheel 在 ComfyUI 同解释器中的安装与 `--version` 核对。
- 上游实际 SAM3.1 节点的 BOX 端口类型、列表标志、原图坐标系与右下端点契约。
- 原库普通 `selection.json` 独立运行、`tool-mode.json` / `tool_mode_profile` 差异、真实 Photoshop COM 与交互桌面行为。
- 真实节点往返：一次正确框选、临时文档关闭与其他文档保留、真实选区轮廓 / 灰阶 / 方向、默认缓存命中与上游变化、`TIMEOUT` / `pending_cleanup` 诊断。
- 真实 Windows Photoshop 往返未执行；`ps-select` 调用使用测试内公开 API 替身，未安装或调用真实原库。
- 真实 ComfyUI 宿主加载、`/object_info` 与画布连线待用户验收；06B 跨队列缓存模拟经职责复核取消（未执行），保留默认缓存声明与已有中断、调用次数验证。

操作步骤见[手动验收清单](../手动验收清单.md#photoshop-对象选择)，限制见[已知问题](../已知问题.md#photoshop-对象选择)。
