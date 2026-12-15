# 第二轮修订设计

基线 `6b22e88`。复查证据：`REVIEW.md`、`review.py`、`review.log`（固定 SDK + 模拟传输 + Node 探针）。每项先以复查脚本复现，再改写为 `tests/integration/test_api_review_round2.py` 的失败回归，修复后复跑脚本比对。

## R1 · 中断（P1-1）

- 真实继承：宿主 `InterruptProcessingException(BaseException)`，且检查函数抛出后清除标志（只抛一次）。测试改为从 `comfy.model_management` 读取该类（harness 中注入同继承关系的桩），不再自造 `Exception` 子类。
- `BatchControl.check_cancel` 捕获 `BaseException`（`KeyboardInterrupt`/`SystemExit` 原样传播），首次捕获即记录 `(error, slot)`、置停止标志并抛 `BatchStopped`。停止标志是唯一的后续判断依据，不再重复调用宿主检查函数。
- 协调线程：`_run_concurrent` 的 join 轮询中检查停止标志与宿主中断；任一线程触发即中断全部等待，不逐线程 0.1 s 累加（改为按批次截止时间等待）。
- 迟到结果：工作线程在拿到响应后、解析/下载前再次检查停止标志；`execute_generation` 的解析与下载前调用 `control.cancel_check()`。
- 上传等待：`prepare_batch_media` 在每次上传前检查取消；上传在工作线程执行，协调者以 50 ms 轮询停止信号（`_run_stoppable`），停止即退出等待并传播中断；已交给系统网络栈的请求按其超时结束（文档化边界，不伪造可中断）。
- 进度节点 ID：工作线程不继承 contextvars，协调线程先从 `get_executing_context()` 取 `node_id`，再传入每次 `_progress`。

## R2 · 前端（P1-2）

- 元数据路径：`node.constructor.nodeData.input.required.api_format[1].mediatoolkit`（固定 SDK `GET_NODE_INFO_V1` 的实际形态）。
- 比例控件：官方 ComboWidget 的 `options.values`（数组）。写入 `widget.options.values = subset`；保留原始全集用于切换。
- 无效值：不改为 auto。保留 `value`，并给控件加 `serializeValue` 守卫：值不在当前子集时序列化结果保持原值，由服务端预检拒绝并提示"重新选择"。
- 子控件延迟：监听 `node.onWidgetAdded`（若存在）重新应用；工作流重载（`configure` 后）重新应用。
- 移除 `aspect_ratio.extra_dict.mediatoolkit.ratios_by_branch`，单一来源为 `api_format` 元数据。

## R3 · 诊断（P1-3）

- `_describe_failure` 只对 `ProtocolError`、`TransportError`、本节点构造的 `ValueError`（预检）拼接文本；其余一律 `type(error).__name__`。`api_http._post` 按 kind（generation/upload/query）给阶段标签与费用提示，任意 opener 异常转译为 `TransportError(<类型名>) from None`；`PreparationError` 转译同样 `from None`。
- `validate_download_url` 的 `ValueError` 原文不进入 `ProtocolError` 消息，改为固定受控原因。
- `_parse_json` 后对顶层类型校验：非 dict → "响应形态不符合预期"。

## R4 · 已发（P1-4）

- `BatchControl` 维护 `sent_records: dict[slot, stage]`，只在 `BatchControl.opener` 包装器被调用且请求为生成 POST 时登记（slot 来自线程本地）。准备阶段的请求（上传）不登记。
- `_assemble_outputs`/`_format_status` 的已发数 = `len(sent_records ∩ 失败/成功编号)`。
- 上传超时：`PreparationError` 路径统一"已发 0，整批未提交"，不含计费提示。

## R5 · 混合空批次（P2-5）：`expand_frames` 保留空批次张量作为 `None` 占位 → 逐项拒绝。

## R6 · 像素顺序（P2-6）：`Image.open` → `size` 检查 → `convert`。

## R7 · Chat（P2-7）：单次遍历，按 `start` 偏移合并三类匹配；裸 URL 用 `urlsplit` 检查 `path` 扩展名。

## R8 · 进度（P2-8）：`from comfy_execution.progress import get_progress_state; get_executing_context().node_id`；无上下文时用节点 ID 常量。测试通过 patch `get_progress_state` 观察调用，不替换 `_progress`。

## R9 · 范围回归：`frame_uint8_rgb` 恢复 `(clip*255).astype(uint8)`；删除 `REFERENCE_MAX_PIXELS`。
