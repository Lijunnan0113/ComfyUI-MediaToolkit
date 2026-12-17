# API图像生成复核与重构

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

## 2026-12-16 API 图像生成复核修复

运行基线 `2389085`，规格提交 `40658d5`，实现提交 `a5520b0`。见[归档清单](../../openspec/changes/archive/2026-12-16-fix-api-image-credential-and-dispatch-races/tasks.md)。下方三阶段报告只覆盖当时已测的时序。独立复核使用前端 stub、测试密钥、临时本机记录、固定 V3 SDK 08ff3c11 和模拟传输。首轮新增 17 项中 15 项在旧代码上失败，迟到 HTTP 503 和迟到无效 JSON 已通过。随后补测配置期间切换、已在途任务及解析期间取消。

| 复核项 | 旧表现 | 本轮结果与回归 |
|---|---|---|
| IMG-17 编辑与挂载 | A 空栏弹窗切至 B 再确认、删除撤销后触发 A 的旧回调，两例均向 B 模拟创建 1 次并覆盖记录 | 每次挂载、配置、地址或输入框替换使旧绑定失效。模拟 Vue 先写值再触发旧回调，恢复当前遮罩或标记。旧读回调取不到新明文。见 `verify_api_key_js.js` 的 `credentialTransitions` |
| IMG-06/17 保存与重载 | A 切换到有环境密钥的默认地址后保存，重载时生成 1 次且删除 A 的记录 | 原控件保存待重填标记。9 组过期或待重填输入分别经 Gemini 与 RunningHub 执行，上传及创建均为 0，原记录逐字节不变。正常重填及主动清空仍生效。见 `test_stale_or_pending_browser_input_cannot_send_or_change_store` 与 `test_fresh_edits_survive_old_callbacks_and_explicit_clear_still_works` |
| IMG-04 创建拒绝 | 目标 5、并发 2，首项成功进度尚未返回，第二项拒绝已入队，仍创建第 3 项 | 工作线程先关闭新编号准入。401/403/404/413/429 五例均为已发 2、成功 1、失败 1、未提交 3，进度 1～5。另测 RunningHub 在途任务正常查回、下载各 1 次。见 `test_rejection_during_progress_closes_admission_before_queue_drain` 和 `test_runninghub_rejection_allows_inflight_task_to_finish` |
| IMG-19 取消后日志 | 查询传输超时或解析失败迟于中断返回，仍提示继续等待 | 记录临时失败前检查中断。超时、503、坏 JSON 和解析中断均只创建和查询各 1 次，取消后零新增日志。见 `test_late_query_failure_after_interruption_is_silent` |

仅修订全圆点旧遮罩的规格描述，继续按节点与地址核对，带可见字符的遮罩仍校验长度及字符。旧版本已保存为空字符串的工作流无法区分曾经失效与主动清空，仍按普通空值规则处理。重载验证采用控件值序列化和重建模拟，真实经典/Vue 画布、工作流、服务端、计费与 GPU 待用户验收。未操作用户 ComfyUI，未调用付费 API。

- 修正两处测试的时序前提。限流用例用屏障保证四项都已在途，IMAGE 列表用例指定编号 2 先进入传输，仍须按编号 1、2 交付红、蓝两张图。
- 52 项凭据、并发、取消等回归连续 5 轮通过，固定 SDK 注册等 5 项通过。API 专项 375 项、全量 731 项通过，172 项跳过（旧来源缺失 136、colour 缺失 36）。Ruff、Python 编译、JS 语法及 stub、帮助导出、OpenSpec 严格校验和交付校验通过。
- 按下方 B 阶段同条件重跑五轮。串行、三并发 Python 跟踪峰值中位数为 33.184、33.183 MiB，均为 5 次 Base64、1 次正文序列化、3 次独立创建。请求体 9,266,222 B，正文与 10 组行为快照摘要均与 B、C 阶段一致。

## 2026-12-16 API 图像生成专项重构

[归档清单](../../openspec/changes/archive/2026-12-16-improve-api-image-reliability/tasks.md)记录 A `cdc84be`、B `ff71a0f`、C `97eee60`。5 个新增与 4 个修订需求已逐条对照[正式规格](../../openspec/specs/api-image-generation/spec.md)。

运行基线 `2a5158b`，规格 `6d0b4ce`，用户确认 DEC-01 后先提交增量 `ac3b83d`。起点为干净的 main，仅修改本仓库。使用仓库虚拟环境、固定官方 SDK 08ff3c11、Linux x86_64 CPU、Python 3.15.2、torch 2.15.0+cu132、NumPy 2.5.3、Pillow 12.3.0 与 Node 24.22.3。comfy-custom-nodes 技能与 CLI 1.30.0 的 invocation、frontend-extension、api-schema、validation 均使用内置备用指引（degraded）。基线 655 通过。以下各次全量均另有 172 项跳过，旧来源缺失 136、colour 缺失 36。

### A 可靠性

下表记录修复前实测与同条件回归。新增 HTTP 与策略首轮 25 项中 14 项不符合目标、11 项通过。离线真实执行含 SDK 输入解包、线程、标准库 HTTPResponse 字节流、PNG 和临时密钥文件。服务、查询时间、宿主中断与界面使用模拟。

| 编号 | 输入与旧结果 | 生效规则、结果及用例 |
|---|---|---|
| A01–02 | stub 在 A 填测试值再切 B，排队仍提交 A 的值。旧遮罩仅在后端检查地址 | `verify_api_key_js.js`、`test_browser_binding_checked_before_persistence_upload_or_env` 检查经典/Vue 事件、路径、端口、连线、粘贴、取消与重填。排队明文携带地址，后端对照实际输入。失效时零调用、不删记录、不回退。外部明文及显式清空保留。IMG-06 所述长度检查适用于带可见字符的遮罩，既有全圆点旧遮罩可不同长，沿用 `test_masked_submission_restores_saved_key_by_node_and_base`，不扩大恢复范围 |
| A03 | 删除后 document 残留 input、paste 各一个 | 按[上游 LGraph 生命周期](https://github.com/Comfy-Org/ComfyUI_frontend/blob/main/src/lib/litegraph/src/LGraph.ts)挂接 onRemoved/onAdded，移除延迟初始化。JS stub 20 轮未挂载即删、DOM 与控件重建、重复删除及撤销，监听和定时器归零，粘贴处理一次 |
| A04 | 内存响应声明完整 PNG，少 12 B 仍交付 | `test_short_download_rejected_before_decode`、`test_download_boundaries` 以读取前长度核对，短读零交付，明确缺 12 B。分块缺口未知不推算。完整、无长度、上限、超 1 B、解码失败与生成 POST 短读分别验证 |
| A05–06 | 查询 401/403 各 101 次，600 秒后只报超时。429、503、传输异常及坏 JSON 耗尽时丢失原因 | `test_query_denied` 各 1 次创建、1 次查询、0 下载，模拟 2 秒即报鉴权或权限问题。`test_transient_query`、`test_terminal_query`、`test_poll_cancel_near_deadline_never_queries_again` 验证只查原任务、恢复一次下载、预算耗尽保留最近原因、明确失败与未知状态分开、取消不续查 |
| A07 | 目标 5、上限 1，创建 401/403/404/413/429 各发 5 次，均为不同编号 | DEC-01 有意变更。`test_creation_rejection` 串行各发 1 次，4 项未提交。`test_creation_stops_only_new_slots` 首轮 2 项中先返回 413/429，另 1 项成功，已发 2、失败 1、未提交 3，进度 1～5。`test_only_creation_can_stop_dispatch` 确认查询与下载拒绝仍补位。已发只反映本地传输尝试 |
| A08 | 旧取消用例误接受普通 RuntimeError，opener 的 InterruptedError 实际发 4 次 | `test_opener_interrupted_error_is_an_ordinary_transport_failure` 串行 4 次。另以 `test_cancel_during_generation_stops_local_wait` 验证 5 项并发 2 时一次性 BaseException 原样传回，屏障释放前已经退出，释放后仍只发 2 次、零进度 |
| A09–10 | 旧帮助把生成超时泛化，RunningHub auto 实发 1:1，GPT auto 两档均发 size=auto | `test_timeout_scopes` 实参依次为 60、600、30、5、120 秒，`test_queued_ssl_failure_uses_actual_request_start` 区分排队 80 秒与网络等待 3 秒。`test_effective_auto` 逐分支核对 auto、4:5、1K/4K 与日志，`verify_api_linkage_js.js` 核对切换、重载及 Schema 提示。请求映射不变 |

A 验收为专项 342 项、全量 698 项通过。Ruff、编译、两份 JS 语法与 stub、帮助导出、OpenSpec 严格校验、交付清单与差异检查通过。未接触用户 ComfyUI、未联机生成。真实画布、工作流、网络、费用、GPU 及宿主内存均待用户手动验证。

### B 单批请求体复用

以 A 提交 `cdc84be` 为基线。新增 `test_api_request_reuse.py` 首跑 12 失败、1 通过。3 个位置、3 个编号时 Gemini 和 Chat 的 Base64 从 9 次降到 3 次。五个分支有图及无图时，创建 JSON 或 multipart 均从 3 份降到 1 份。独立的 Request 和 headers 仍各 3 份。RunningHub 3 图上传 3 次、创建 3 次、各查自己的任务、下载 3 次。单测直接解析最终 multipart 验证次序、字段与 PNG 字节。

`test_preparation_failure_never_creates` 在上传完成后注入整批构造失败，只构造 1 次，已发 0 且无计费提示。`test_partial_local_failure_does_not_report_failed_request_charges` 改在每项独立的 urllib Request 构造时注入失败。另测阻塞构造时中断、迟到不提交、相邻三批内容与对象隔离、单项传输失败、乱序、原尺寸与超过 6 MiB 样例。

复测命令为 `python -m pytest -q -s tests/integration/benchmark_api_image.py`。按同一环境 CPU 运行，NumPy default_rng(51) 生成 5 张 680×680 RGB uint8 噪声图并转 float32，Gemini 目标 3。每组暖机一次，测五次，首轮传输齐达后放行。样本和模拟响应在计时前准备。准备耗时从 SDK 调用至首次进入 opener，总时间含摘要计算和本地响应解码。表中为中位数（最小～最大）。

| 阶段及上限 | 总时间 ms | 准备 ms | tracemalloc 峰值 MiB | Base64 / 创建序列化 / 提交 |
|---|---:|---:|---:|---:|
| A 串行 | 441.5（431.8～453.0） | 338.7（332.4～347.3） | 33.190（33.189～33.191） | 15 / 3 / 3 |
| B 串行 | 383.4（374.8～418.2） | 324.1（315.1～358.8） | 33.184（33.183～33.185） | 5 / 1 / 3 |
| A 三并发 | 410.3（407.0～444.6） | 349.7（339.5～407.2） | 68.544（68.543～68.544） | 15 / 3 / 3 |
| B 三并发 | 349.9（334.4～371.0） | 327.8（309.4～349.9） | 33.183（33.183～33.183） | 5 / 1 / 3 |

20 轮每份正文均为 9,266,222 B，SHA-256 均为 `61ec251773410312abac31afdb2cde1d9ed3ceb0e4edc4ac61655b2418dbfe3e`。三并发跟踪峰值下降约 51.6%，串行峰值仍受首次编码支配。仅覆盖 Python 跟踪分配，未测进程 RSS、GPU、实际网络与推理延迟。B 专项 355 项、全量 711 项通过，阶段静态、JS、OpenSpec 和交付检查通过。

### C 模块拆分与复核

- C01。以 B 提交 `ff71a0f` 为基线，在拆分前后各运行 `python -m pytest -q -s tests/integration/snapshot_api_image.py`。五个分支各测无图和三图，首项失败、2/3 成功。10 组请求路径、正文摘要、次序、超时、图片形状与像素、模型正文、状态的快照首行（含换行）SHA-256 均为 `21980b9977e972a4ed329db5913658f407d1714aaf8175969481a012f5c065e0`。另测并发乱序及原编号。费用提示由批次根据传输记录统一生成，RunningHub 缺失任务 ID 时提示顺序随之调整，仍明确结果未知、可能计费、勿重复提交。
- C02。拆分前核验 49 项旧契约与 58 项迁移映射均无原生节点引用，交付清单 279 项。新增 `api_media.py` 和 `api_batch.py` 后为 281 项，无新增依赖。前者处理原尺寸像素和 PNG，后者管理中断、补位和 SlotResult 完成事件。协议层使用 PostBody 与 RemoteImage，诊断层处理临时查询日志。节点保留 SDK 解包、校验、进度与输出。重新导出后 Schema 清单、59 份帮助、冻结契约及迁移映射对 B 零差异。固定 SDK 的 `test_native_schemas.py` 5 项通过。离线 wheel 构建成功，setuptools 对 docs.nodes、resources、resources.color_charts 与 web 给出目录未列入 Python 包配置的警告。逐字节核对 wheel 内 74 项源码、帮助、前端与资源，未包含本机密钥文件。
- C03。中断、取消、进度、拒绝及动态补位等 37 项连续 3 轮通过。三并发峰值复测中位数 33.183 MiB，正文摘要与 B 一致。专项 355 项、全量 711 项通过。Ruff、编译、JS、OpenSpec 严格校验、交付清单及差异检查通过。当前虚拟环境无 Pyright 和 coverage，未做独立静态类型分析或覆盖率统计。所有阶段仅做本地离线验收，用户宿主待验项目见[手动验收清单](../手动验收清单.md)。
