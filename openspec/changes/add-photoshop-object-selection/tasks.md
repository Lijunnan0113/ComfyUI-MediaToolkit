# Photoshop 对象选择 · 分轮开发

原图 IMAGE 和单个 BOX 交给 ps-select 0.1.3，返回全尺寸 MASK。每次实际执行会写临时 PNG、使用前台鼠标并请求关闭临时文档。规格已于 `ef583de` 提交，已核对原包、固定 SDK 和坐标样例。以下只追踪后续实现。[设计](design.md)解释取舍，[PS-01～05](specs/photoshop-object-selection/spec.md)与[注册增量](specs/node-package/spec.md)定义验收。

## 给开发 Agent 的提示词

每轮在同一工作目录、同一分支开启新对话，复制下面一段即可。也可点开下方某一轮，单独发送那一份文件的内容。不要并行派发。

```text
在 /home/lijunnan0113/Program/ComfyUI-MediaToolkit 工作。执行已有变更 add-photoshop-object-selection。
读 openspec/changes/add-photoshop-object-selection/tasks.md 的共同规则，找到“开发进度”中编号最小的未勾选项。
只执行该项链接的一份任务，按它指定的章节取上下文。直接改文件、运行验证并按规则交接。
本轮通过或遇到具体阻塞就停，不自动开始下一项。若活动目录已归档，核对 08 的完成标记和归档提交，未完成时从归档目录续做 08，不重建。
```

## 开发进度

- [x] 01 [纯坐标转换](steps/01-box.md) · PS-02 · 输入四个整数，返回四个 Python int
- [x] 02 [一次正常调用](steps/02-png.md) · PS-02～04 · 真实 PNG 往返，模拟原库
- [x] 03 [失败、清理与中断](steps/03-failure.md) · PS-03～05 · 不重试，不误删
- [x] 04 [节点入口](steps/04-node.md) · PS-01 · 单图单框，暂不注册
- [x] 05 [注册与可选依赖](steps/05-register.md) · node-package · 60 个节点，58 条旧映射
- [x] 06 [固定 SDK 单次执行验证](steps/06-execution.md) · PS-05 · 固定 SDK 单次执行、列表调度与结果回传验证
- [x] 07 [文档、正式规格与实现提交](steps/07-deliver.md) · 离线交付
- [ ] 08 [归档与复核](steps/08-archive.md) · 核对归档后的清单和链接

## 共同规则

1. 开始时读仓库 `AGENTS.md`，按其要求先读架构规范。以下相对代码路径以仓库根目录为准，命令在仓库根目录运行。核对 `git status -sb`、前一轮交接和实际文件。只看本轮指定的业务材料。此前各轮未提交的文件也属于工作成果，禁止重置、覆盖或另开工作树。缺前置成果时报告具体缺项。
2. 只做当前编号。运行代码保持一个核心模块、一个薄节点与注册入口。原包只读，执行期仅用公开 API。不引入 SAM、通配端口、桌面控制、重试、额外 Worker 或自动安装。不上用户宿主，不启动 PS，不改环境，不推送。测试用临时目录及原库替身。
3. 01～06 先写能检出目标行为的测试，再做该轮最小改动。已有行为通过时记录事实。运行本轮命令和 `.venv/bin/python -m ruff check .`。不删断言、不增加跳过来换取通过。01～06 保留本地改动，不提交、不归档、不逐轮重建交付清单。
4. 每轮通过才勾选当前项，在下方同编号写一行实际证据。除本轮列出的文件外，均可更新本文件的进度和交接。07、08 必须先按任务文件处理提交前的清单顺序。未通过时保持未勾选，写下失败命令与阻塞，下一次仍做该轮。
5. 回复只报本轮编号、实际修改、验证结果、剩余限制和下一编号。停止。不要把完整上一轮对话复制给下一轮。

## 交接记录

每行保留实际接口名或调用计数、测试文件和通过/失败/跳过数。提交哈希从 Git 核对。不要把预计结果当成实测。

| 轮次 | 实际证据 |
|---|---|
| 01 | `core/photoshop_selection.py`：`crop_box_to_bbox(crop_box: list \| tuple, width: int, height: int) -> tuple[int, int, int, int]`；6570×4380 上传 `[np.int64(1406), np.int64(935), np.int64(5166), np.int64(3351)]` 实测返回 `(1406, 935, 3760, 2416)`，四项均 `type(v) is int`；`tests/unit/test_photoshop_selection.py` 62 passed / 0 failed / 0 skipped（含拒绝 `np.timedelta64` 坐标与宽高回归）；`ruff check .` 与 `git diff --check` 通过 |
| 02 | `select_photoshop_mask(image, crop_box, *, temp_root, check_interrupt) -> torch.Tensor [1,H,W]`；替身 `_SelectSpy`（测试文件内）替换 `photoshop_selection._load_ps_select`，真实打开 input.png 核对 PNG/RGB/尺寸/方向/0.5→127，写出真实原尺寸 Mask PNG；8×5 与 7×4 两图各调用一次、目录不同、`[1,1,6,3]`/`[2,1,4,3]`、掩码 0/128/255 及框外 200 均按实测 ≤1e-7 回读；非法输入零写图零加载（`count_image_saves` fixture 证明 `Image.save` 计数为 0）；首次结果快照在第二次调用前保存并比较（变异注入实测可捕获跨次污染）；掩码就地 `/255.0` 避免 float32 复制、uint8 像素数组经 `_write_input_png` 作用域释放；78 passed / 0 failed / 0 skipped；`ruff check .`、`git diff --check` 通过 |
| 03 | `select_photoshop_mask` 清理边界：调用前准备（写 PNG→中断检查→构造 BBox）失败回滚本次目录（rmtree 失败仅 warning），进入 `select_by_bbox` 后失败/取消/不确定一律保留现场（`_forbid_rmtree` 阻断断言）；`ok=False` 转多行中文 ValueError 保留 stage/error_code/原因/诊断目录/cleanup_errors；原库返回后 `check_interrupt()` 抛中断时 bare raise 原对象并 warning 记录目录、stage、error_code、run_directory 与 pending_cleanup Worker 提示（SDK 中断路径可能跳过 note，以日志为证）；`ok=False` 显式携带有效 mask_path 时 `_read_mask_tensor` 读取计数实测 0（ok 优先）；TIMEOUT+pending_cleanup 保留目录提示 Worker；成功后清理 PermissionError 告警仍返回有效 Mask。`_load_ps_select` 平台/依赖测试走真实函数：替换模块引用 sys 对象（linux/darwin/32 位 win32）与 `sys.modules["ps_select"]=None`，另测 64 位替身原样返回；中断 3 处位置不变，`HostInterrupt(BaseException)` 断言原对象 `is` 传播。邻居文件+相邻目录全场景完好；无重试、无第二套锁/线程。112 passed / 0 failed / 0 skipped；`ruff check .`、`git diff --check` 通过。未验证：真实专机 Photoshop 往返、真实 KeyboardInterrupt（用自定义 BaseException 替身） |
| 04 | `nodes/segmentation/photoshop_object_selection.py`：`PhotoshopObjectSelection(io.ComfyNode)`，`MediaToolkit_PhotoshopObjectSelection`/「Photoshop 对象选择」/`MediaToolkit/分割`；输入 `image: IMAGE`、`crop_box: io.Custom("BOX")`（均必填、无控件），输出槽 0 `mask: MASK` 非列表；`is_input_list=True`（实测桥接 `INPUT_IS_LIST`、`RETURN_TYPES=['MASK']`、`OUTPUT_IS_LIST=[False]`、`RETURN_NAMES=['掩码']`）、`is_output_node=False`、`not_idempotent=False`、`hidden=[]`、无 `fingerprint_inputs`；`execute` 用 `_unwrap_single` 拒绝非列表/0 项/N 项后经 `validate_parameters` 调一次 `select_photoshop_mask(image, crop_box, temp_root=folder_paths.get_temp_directory(), check_interrupt=interrupt_check)` 并返回 `io.NodeOutput(mask)`；`core/workflow.py` 的 `_interrupt_check` 原地公开为 `interrupt_check`（函数体不变，本文件 3 处调用同步，`test_legacy_workflow_utilities.py` 39 passed）；`tests/integration/test_photoshop_selection.py` 14 个用例：Schema 契约、合法链路（真实 execute→服务→坐标转换→PNG→替身→掩码回读，原库 1 次、写图 2 次、BBox [2,1,7,4]→(2,1,5,3)、[1,5,8] CPU float32、白/灰/黑/框外 200 保留、tuple/np.int64/混合 NumPy 坐标、目录清理、输入不变）、7 类非法输入（空/双图/B=2/空框/双框/嵌套双框/逆序坐标均中文 ValueError 且零写图零调用零遗留）、中断传递（model_management 替身抛 `BaseException` 子类，同一对象传播、恰 1 次回调、0 写图 0 调用；第二次检查中断证明回调本体传递：2 次回调、1 写图、0 调用）；130 passed（含 03 轮 112 单测与依赖检查）+ 39 passed，0 failed 0 skipped；`ruff check .`、`git diff --check` 通过。未验证：真实 Photoshop 往返、宿主 is_input_list 真实包装、缓存调度（06 轮） |
| 05 | 04 遗留 description 修正（去掉开发验收状态文字，仅改 nodes/segmentation/photoshop_object_selection.py 的 description）；`extension.py` 新增 `PhotoshopObjectSelection` 导入与 `NODE_CLASSES` 显式注册一次（置于分割节点区，既有 59 类相对顺序不变）；注册前 RED 实测 4 failed（native_schemas 注册契约、optional_resources、surface_baseline、psd_upload 均 59≠60）；注册后 `test_native_schemas.py` 新增 `test_photoshop_object_selection_registration_contract`（经实际注册集合取类、ID/类名/模块/分类 MediaToolkit/分割/输入 IMAGE+BOX/输出单 MASK/is_input_list/非输出根/默认缓存/无旧映射）；optional_resources 冷启动子进程 BlockOptional 屏蔽 colour/safetensors/torchvision/transformers/timm/psd_tools/pytoshop/ps_select/pythoncom/win32com/win32api/win32con/win32gui：导入注册期 0 次尝试、60 节点 Schema 全可发现、缺运行条件两种场景均中文明确失败、无工作区遗留；数量断言 59→60（surface_baseline `len(schemas)==60`、psd_upload `test_get_node_list_has_60_nodes`）；生成器 `tools/export_node_help.py` 两次运行字节一致，`schema_manifest.json` 60 节点唯一 ID、原有 59 节点与 HEAD 记录级逐项相等、`node_manifest.json` 58 行未动、`docs/节点迁移映射.md` 与 HEAD 一致、新增 `docs/nodes/MediaToolkit_PhotoshopObjectSelection.md` 无开发状态文字；注册 60/唯一 60、迁移 58（CHW 49+HAIGC 9）、差集恰为 {GenerateImageByAPI, PhotoshopObjectSelection}；目标六文件 41 passed、额外回归 116 passed。未验证：真实 Photoshop 往返（专机）、宿主实际加载（用户手动验收）。【复审修正，仅改 test_optional_resources.py】独立审查发现两处测试问题均已修正并实测：①平台依赖——探针复现模拟 win64 下原场景一直接用真实 sys 得「未安装 ps-select」而断言「64 位 Windows」失败，现两场景均显式设 `photoshop_selection.sys`（场景一 linux、场景二 win32+2**63-1），均走真实 `_load_ps_select`，实测模拟 Linux 报「64 位 Windows」且 ps_select 导入尝试 0 次、模拟 win64 缺依赖报「未安装 ps-select」且恰 1 次；②PNG 写入边界——目录为空断言之外新增 `Image.Image.save` 监控（unittest.mock.patch.object，side_effect=AssertionError），两场景各自上下文内 `save_spy.assert_not_called()` 实测 0 次调用；变异验证实测：在监控范围内注入一次真实 input.png 写入后测试失败（捕获「缺少 Photoshop 执行条件时不得写入 PNG」），移除后恢复通过，变异仅在内存副本完成未污染项目；顺手清理子进程脚本内重复 `from pathlib import Path`；157 个相关测试全部通过、`ruff check .` 与 `git diff --check` 通过 |
| 06 | **已完成（固定 SDK 单次执行、列表调度与结果回传验证）**。仅修改 `tests/integration/test_photoshop_selection.py`（新增 11 个 06A 用例，全文件 25 passed / 0 failed / 0 skipped，保留原有 14 个用例），未改动任何生产代码或固定 SDK。固定 SDK：`.agents/sdk-reference/execution.py`（SHA256 `3ce8f730e5a64c25c596351b4173edcf5a6948e8486d3531bd7d319f1eb114af`），AST 提取并执行真实 `_async_map_node_over_list`、`merge_result_data`、`get_output_from_returns`，复用 harness 真实 `comfy_api.internal`、`comfy_api.latest._io`、`comfy_execution.graph_utils.ExecutionBlocker`、`comfy_execution.utils.CurrentNodeContext`，复用 `tests/sdk_harness.py` 宿主模块、`folder_paths` 临时目录重定向与 `comfy.model_management` 宿主环境，配合测试上下游节点、`ps-select` 公开 API 替身（`_PsSelectSpy`/`_RefusingLoad`，经替换 `_load_ps_select` 注入）及本轮列表调度未启用该回调的 `nodes.before_node_execution` 最小替身（默认 `allow_interrupt=False`）。实测：①场景 A+B（8×5 RGB + `[2,1,7,4]`）：普通非列表上游经真实合并得 `image=[tensor]`、`crop_box=[[2,1,7,4]]`，经 `PhotoshopObjectSelection.FUNCTION` 调度 1 次、原库 1 次、`_StubBBox(2,1,5,3)` 四项均为 Python `int`、`input.png` 写 1 次（真实 PNG 交接，按路径区分于替身掩码 PNG，总写图 2 次）、工作区在 `tmp_path` 下且已清理、输入未变；`get_output_from_returns` 产出 1 槽 1 值 `[1,5,8]` CPU float32 张量；普通非列表下游消费 1 次收普通 `torch.Tensor`，白 `1.0`/灰 `128/255`/黑 `0.0`/框外 `200/255` 误差 ≤1e-7 且全图 40 像素一致；②场景 C 参数化 `list`/`tuple`/`np.int64 list` 均走同一 SDK 路径：各 1 次调度、1 次原库、1 次 `input.png`、4 个 Python `int`、BBox `(2,1,5,3)`、下游 1 次正确 MASK；③场景 D（双图单框、单图双框、双图双框、B=2 张量、嵌套双框、空图列表、空框列表）：全部经真实 SDK 调度 1 次被拒并抛中文 `ValueError`、`input.png` 写 0 次、总写图 0 次、原库加载 0 次、临时目录无遗留、下游调度与输出均为 0；④内存临时变异验证（子类设 `_INPUT_IS_LIST=False`，生产类与 SDK 未改）：直接运行场景 D 即被 `INPUT_IS_LIST is True` 捕获，绕过该断言直调真实 `_async_map_node_over_list` 后，双图/双框在首轮切片即因错误文本变为「必须以宿主单项列表形式传入，实际为 Tensor」触发正则断言失败，空图列表在 SDK `slice_dict` 报 `IndexError`，非阻断观察探针证实双图在 `INPUT_IS_LIST=False` 下会触发 2 次逐项调用。验证命令：`pytest tests/integration/test_photoshop_selection.py -v` 25 passed；三文件合跑 `test_photoshop_selection.py`（unit+integration）+ `test_workflow_surface_baseline.py` 143 passed / 0 failed / 0 skipped；`ruff check .` 与 `git diff --check` 通过。职责边界复核说明：经职责边界复核，跨队列缓存调度由 ComfyUI 宿主管理，取消独立 06B 模拟任务（未执行跨队列缓存模拟），保留默认缓存声明与已有中断、调用次数验证。剩余限制：未运行完整 ComfyUI 宿主 DAG 调度器、跨队列缓存调度与真实 Windows Photoshop。 |
| 07 | **已完成（离线交付）**。07A 正式规格同步：新增 `openspec/specs/photoshop-object-selection/spec.md`（Purpose 与 PS-01～PS-05），`openspec/specs/node-package/spec.md` 合并四项 MODIFIED 并同步 Purpose（60 节点、58 条迁移映射、原生新增差集）；07B 文档同步：`README.md`、`docs/架构与开发规范.md`、`docs/已知问题.md`、`docs/手动验收清单.md`、`docs/验证报告.md`、`docs/验证记录/Photoshop对象选择.md`。07C 修正两处文档：手动清单区分原库内置 `sample.png` 样例（1024×768、默认 BBox `left=240/top=160/width=560/height=480`、普通 CLI 输出 `output/cli/selection-mask.png` 尺寸 1024×768、PowerShell 示例自含 `$python` 并保留前台鼠标提醒）与用户大图样例（6570×4380、BOX `[1406,935,5166,3351]`、BBox `(1406,935,3760,2416)`、MASK `[1,4380,6570]`）；验证记录改为准确量化语义（保持原图尺寸、方向和像素位置，不裁切、不缩放；float32×255 截断为 uint8，0.5→127；输入张量不被修改；使用本地临时文件，不涉及网络上传）。全量 `.venv/bin/python -m pytest tests -q` 实测 **1187 passed / 0 failed / 172 skipped / 520 warnings**（跳过：旧源码基线缺失 136 项、缺 `colour-science` 36 项；520 条警告均为固定 SDK `comfy_api.internal` 的 `asyncio.iscoroutinefunction` 弃用提示）；`.venv/bin/python -m ruff check .` 通过；`openspec validate --all --strict` 8 passed / 0 failed；`git diff --check` 无输出。`tools/export_node_help.py` 重导出后 60 个注册节点 / 60 个唯一 ID / 58 条迁移映射，基线 `1b11bfa` 原有 59 个节点 Schema 全字段一致，原生新增差集恰为 `MediaToolkit_GenerateImageByAPI` 与 `MediaToolkit_PhotoshopObjectSelection`，冻结契约与迁移映射文档未变。专机未验证：真实 Windows Photoshop 往返、真实上游 BOX 端口与端点、原库独立 CLI 运行、真实 ComfyUI 宿主加载与真实 `ps-select` 调用（测试使用公开 API 替身）；06B 跨队列模拟经职责复核取消。 |
| 08 | 待执行 |

## 专机验收

[专机验收步骤](design.md#5-专机验收)由用户执行，独立于上述离线开发。不得由开发 Agent 代勾或作为停止离线开发的理由。
