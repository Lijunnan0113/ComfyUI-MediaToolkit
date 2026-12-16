## ADDED Requirements

### Requirement: IMG-17 Address-bound credentials and widget lifetime

节点 SHALL 在同一画布内保护已填写的密钥，地址变化与用户主动清空具有独立语义。前端绑定随节点实例释放。本要求补充 IMG-06 和 IMG-15。

#### Scenario: Destination changes before execution

- **WHEN** 已为地址 A 填写密钥，用户通过控件切换到 B，或排队时连线给出的实际目的地与绑定地址不一致
- **THEN** 旧密钥不得作为 B 的提交值或本机记录。若用户尚未显式提供匹配的新密钥，阻止该次上传和生成，提示重新填写，不因自动清空而静默使用环境密钥
- **AND** 正常重载同一地址、仅首尾空白或末尾斜杠变化，仍按 IMG-06 验证。显式清空及显式配对的外部 API 输入保留已有规则

#### Scenario: Node removal and widget replacement

- **WHEN** 节点在延时初始化期间、控件重建后或工作流切换时被删除，或同一节点被撤销删除后重新挂载
- **THEN** 已删除实例不再持有活动监听、计时器、DOM 绑定或旧明文引用，迟到回调不能恢复旧绑定。每个活动实例的输入与粘贴仅处理一次，其他实例及原宿主回调不受影响

### Requirement: IMG-18 Complete image downloads

节点 SHALL 在已有大小和解码保护下检查下载正文完整性。适用于 Images、Chat 和 RunningHub 的成图 URL，补充 IMG-14 和 IMG-16。

#### Scenario: Short body that still decodes

- **WHEN** 响应声明了可用于校验的正文长度，读取提前结束，剩余内容仍能被图片解码器识别
- **THEN** 该编号报告下载不完整且不交付图片。记录可证明的已收与缺失字节，不重发生成或回退到其他图片

#### Scenario: Unknown length and bounded reads

- **WHEN** 响应使用分块传输、缺少有效声明长度或超过下载上限
- **THEN** 合法完整响应在上限内正常解码，分块中断按实际错误报告，未知缺口不推算。读取受原有上限约束，超限终止，不打印签名链接或正文

### Requirement: IMG-19 RunningHub query outcomes

节点 SHALL 区分已创建任务的查询拒绝、暂时无法查询、服务端终态及轮询预算耗尽。查询不改变创建计数。本要求补充 IMG-03 和 IMG-11。

#### Scenario: Query authorization rejected

- **WHEN** 任务创建成功后，查询收到 HTTP 401 或 403
- **THEN** 立即结束该编号的查询，报告查询阶段、HTTP 状态及鉴权或权限原因，不误报预算耗尽，不宣称远端任务已取消，不重建任务

#### Scenario: Transient query failures

- **WHEN** 查询发生瞬时网络错误、429、5xx 或响应暂时无法解析
- **THEN** 在剩余预算内只查询原任务，恢复后允许正常取图。耗尽预算时保留最近一次可用的受控失败原因并与最终超时分开表达。中断后不再调度查询

### Requirement: IMG-20 Effective settings and cancellation evidence

节点 SHALL 让用户能够辨别当前协议实际使用的画面参数与超时范围。宿主取消 SHALL 按 IMG-11 独立于普通传输异常处理。

#### Scenario: Auto and generation resolution

- **WHEN** 切换协议、重载工作流或更改 auto 下的分辨率
- **THEN** 控件说明或提示与实际请求一致。RunningHub 的 auto 在提交前可知映射为 1:1，GPT Image 2 的 auto 不宣称 1K 与 4K 会发送不同尺寸，Chat 不显示或宣称使用无效分辨率。日志不将未生效的设置报告为已应用
- **AND** 保持原始控件值、请求映射、顺序和旧工作流序列化契约

#### Scenario: Request timeout scope

- **WHEN** 用户设置生成请求超时，任务还涉及排队、上传、轮询或下载
- **THEN** 生成调用使用所选超时，其余阶段遵循各自已有的预算，界面与诊断不将单次网络超时描述为整批或端到端硬截止时间

#### Scenario: Host cancels a partially dispatched batch

- **WHEN** 仍有待启动编号且部分创建请求已进入传输，宿主发出一次中断
- **THEN** 传播该宿主中断，无需等待远端响应即可停止本地等待。取消后不得再提交、更新进度或交付迟到结果。普通传输错误不能作为宿主取消成功的证据

### Requirement: IMG-21 Reuse immutable request bodies within a batch

节点 SHALL 在单批内对相同的生成载荷只构造一次最终请求体。每次调用仍独立创建请求对象并按 IMG-04 和 IMG-12 调度与计数。本要求补充 IMG-10。

#### Scenario: Same content with independent calls

- **WHEN** 使用同组素材和相同设置请求多张图
- **THEN** Gemini、Images、Chat、RunningHub 的每一种相同创建载荷仅序列化一次。需要 Base64 的协议每个参考图位置只转换一次。各编号独立传输、独立计时且不共享可变请求状态
- **AND** 不跨批复用，不复用不同 taskId 的查询内容。图片次序、像素、协议字段、任务数量、进度、已发与失败归因保持不变

#### Scenario: Preparation fails or is cancelled

- **WHEN** 生成创建的共享载荷无法构造，或在首次创建前发生宿主中断
- **THEN** 不发出任何生成请求。构造失败明确已发 0，不提示生成计费。中断按 IMG-11 传播，准备结束的迟到结果不得启动提交

## MODIFIED Requirements

### Requirement: IMG-04 One generation per requested image

预检与素材准备成功后，系统 SHALL 按编号调度至多 N 张，N 等于生成张数。同时处理的编号数不超过 min(N, max_concurrency)，从请求构造直至终态、下载与解码完成才释放名额。任何编号最多提交一次，不设额外的十路上限，不自动补发、重试创建或切换服务商。上传、查询和下载不计入生成数。

#### Scenario: Concurrency independent of input count

- **WHEN** 对每个整数 N 从 1 到 16 分别执行，最大并发数设为 16，模拟传输层暂不放行任一生成响应
- **THEN** 首个响应返回前已观察到 N 个生成提交，每份请求有完整的参考图组。释放响应后本次总提交数仍为 N

#### Scenario: Bounded rolling concurrency

- **WHEN** 目标 4，最大并发数 2，第 1 张被阻塞，第 2 张发生普通单项失败、第 3 张成功
- **THEN** 首先只启动 1、2。第 2 张普通失败即启动 3，3 完成即启动 4，无需等待 1。每项均只处理一次，每次完成均更新进度，等待名额不占用网络超时
- **AND** 上限 1 时串行。取消后不再启动待处理编号，已发仅按真正进入生成传输的编号计算

#### Scenario: Interrupt and timeouts

- **WHEN** 在素材准备期间取消，或部分或全部生成请求已发出后取消
- **THEN** 不再启动新的网络操作，释放本地待处理任务与连接并传播宿主中断，不宣称远端已撤销。单项正常超时仅记为该项失败，不触发补发

#### Scenario: Stop dispatch on creation rejection

- **WHEN** 同一批次的生成创建收到 HTTP 401、403、404、413 或 429
- **THEN** 协调线程收到该结果即停止启动新编号，已启动项继续至完成。限流不等待，不重发。仅依据创建阶段状态码判断，上传、查询、下载不触发此策略
- **AND** 5xx、SSL、短读、无图及解码失败仍按单项失败处理，正常补位

### Requirement: IMG-05 Stable results and failures

系统 SHALL 返回槽 0 `images` IMAGE 列表（`is_output_list=True`）、槽 1 `response` STRING、槽 2 `status` STRING。成功图按原请求编号升序逐张组成 CPU float32 RGB 张量列表，每项形状 [1,H,W,3]，值域 0–1，项数等于成功数。每项 SHALL 保留各自解码所得的分辨率与 RGB 像素，禁止缩放、裁切、补边、二次插值、自动写图或使用占位图。

#### Scenario: Out-of-order partial success

- **WHEN** 并发上限为 4，4、2、3、1 依次完成，3 超时，其他图中有尺寸差异
- **THEN** 输出列表顺序 1、2、4，每项为单项张量 [1,H,W,3]。各图尺寸可不同。状态列明目标 4、已发 4、成功 3、失败 1、失败编号与原因和费用风险
- **AND** 有正文时与成功图片编号对应。纯图或无正文返回空串。进度按完成数更新，失败也计入完成数

#### Scenario: Downstream list selection

- **WHEN** 成功 3 张后把 `images` 接入按索引取项的列表节点，或接入普通非列表节点
- **THEN** 列表第 N 项只含第 N 张成功图（每项 [1,H,W,3]）；按索引 0 取项只得到第一张成功图，而非全部成图。普通非列表节点按项逐次执行

#### Scenario: No usable result

- **WHEN** 所有请求均失败，包括 HTTP 200 但无图、限流、损坏图片和超时
- **THEN** 抛出中文汇总错误，不返回空图或伪成功，错误与日志中不得含原始响应、密钥、提示词、参考图、带签名的下载链接

#### Scenario: Preserve in-flight results

- **WHEN** 目标 5、并发 2，先收到创建 HTTP 413，另一项随后成功
- **THEN** 仅两次创建，交付在途成功项，状态含目标 5、已发 2、成功 1、失败 1、未提交 3 和对应编号。无成功时抛出含同口径统计与受控原因的中文错误

### Requirement: IMG-12 Observable request accounting

系统 SHALL 按实际进入生成传输调用的原始编号计数，分别记录准备失败、已提交但结果未知、成功与失败。已发表示本地发起的生成尝试，不代表远端已接收或已扣费。已发 SHALL 由传输边界的结构化记录（编号、阶段）计算，不得由错误文本反推。

#### Scenario: Failure before and after submission

- **WHEN** 目标为 4，上传未通过，或生成 POST 已发且 HTTP 200 返回损坏图片，或请求体在进入传输前构造失败
- **THEN** 前者与后者已发为 0，中间情形该编号计入已发且注明响应解析失败和可能计费。上传、查询与下载不计入已发。上传超时只报告上传失败与未创建任务，不附带计费提示。异常类型不能替代阶段记录
- **AND** 全部失败抛出中文汇总，部分成功保留有效图片。正常结束时目标等于成功数加失败数加因停止补位未提交的数量，未发项须可识别。中断按 IMG-11 传播

#### Scenario: First request failed and later images differ in size

- **WHEN** 1 失败，2 与 3 成功且尺寸不同，3 先于 2 返回
- **THEN** 输出按 2、3 排列并保留两张各自的尺寸。正文、失败和日志均使用原始编号，不报告尺寸对齐

#### Scenario: SDK progress updates

- **WHEN** 节点在宿主执行上下文中运行，且固定 SDK 的进度注册表可用
- **THEN** 每个生成编号完成（成功或失败）时经 `comfy_execution.progress.get_progress_state()` 更新一次进度，节点 ID 为当前执行上下文的节点；中断传播后不再更新。进度实现不可用时不影响生成结果

#### Scenario: Ordered progress and mixed failures

- **WHEN** 多个线程接近同时结束，或部分编号在构造阶段失败
- **THEN** 在当前执行上下文按 1 至 N 单调更新进度。停止补位时每个未启动项也推进一次进度，仅记未提交，不记失败或推断计费。已发统计与费用提示只根据真正进入创建传输的编号计算

### Requirement: IMG-16 Correlated generation logs

节点 SHALL 用标准 logging 在本地关联一次执行及其原始编号，按实际完成事件及时报告单项结果。计时使用单调时钟，仅记录可验证的传输事实。日志 SHALL NOT 改变 IMG-04、05、11、12、15 的调用、输出、取消及脱敏规则。

#### Scenario: Concurrent completion and repeated batches

- **WHEN** 同一节点连续生成，前一批的 3 先失败，1、2 随后成功
- **THEN** 各批使用独立短编号。开头给出节点、时间、服务主机、协议、模型、有效画面设置、参考图数、目标张数、并发上限及超时。每项完成后立即打印原编号和耗时，成功含原图尺寸，失败按 WARNING 给出受控原因。正常 INFO 不逐张重复打印开始
- **AND** 汇总含耗时、目标、已发、成功、失败和失败编号。因创建拒绝停止补位时单列未提交数量和编号。按原编号交付成图。准备失败明确已发 0，中断不把迟到结果报为完成

#### Scenario: Response truncated or absent

- **WHEN** 生成 POST 在响应头前失败、收到 HTTP 200 后读取中断、完整返回却无法解析，或后续查询与下载失败
- **THEN** 区分上述阶段，报告可观察的 HTTP 状态、等到响应头和读取响应体的耗时。IncompleteRead 仅按异常可证明的字节数报告已读与缺口，分块未知时不推算总长。不把传输失败定性为供应商故障或已扣费
- **AND** 不重复生成，不将下载、查询的响应归到创建请求。日志不保留响应体、签名地址、密钥、提示词、任意异常原文或原始响应头。仅允许从指定响应头提取通过格式与敏感值检查的请求 ID，缺失或无效时省略，不影响成图

#### Scenario: TLS diagnostics and timing

- **WHEN** 生成、上传、查询或下载遇到直接或由 URLError 包装的 SSL 异常，或正文读取期间发生 TLS 错误
- **THEN** 区分未取到响应头和读取中断，区分证书验证、提前 EOF、协议错误及无法细分的 SSL 异常。仅输出允许的 library、reason 及数值 errno、证书验证码等，不拼接异常原文、证书内容或未验证字段，不猜测责任方或重发
- **AND** 生成日志记录相对本批起点的实际传输开始时间及请求体字节数。等待并发名额与响应等待分开，普通超时和连接重置可区分
