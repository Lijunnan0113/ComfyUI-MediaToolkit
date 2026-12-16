## MODIFIED Requirements

### Requirement: IMG-01 Single V3 node and inputs

系统 SHALL 注册一个普通 V3 处理节点 `MediaToolkit_GenerateImageByAPI`，显示名「API 图像生成」，分类 `MediaToolkit/图像`。节点 SHALL 使用设计 §2 的输入输出契约，独立于 Relay 设置和 Comfy 账号鉴权，中文帮助由 Schema 生成。

#### Scenario: Direct configuration

- **WHEN** 新建节点，只填测试密钥和提示词，使用默认配置并接入预览输出
- **THEN** 默认 Gemini 原生、`https://api.apiyi.com`、`gemini-nano-banana-2.1`、1 张、1:1、2K、medium、IMAGE、搜索关闭、360 秒，执行一次纯文本生成
- **AND** 可以直接更改地址、模型和密钥，最大并发数 max_concurrency 作为末尾可选整数控件，范围 1～16，默认 2，旧输入缺省同样取 2。无 info、seed、轮次、额外运行按钮或隐藏的第三方节点依赖

#### Scenario: Reject invalid configuration before transmission

- **WHEN** 密钥缺失、提示词全空白、模型为空、地址非法、参数类型或枚举不合法，或生成张数、最大并发数任一为 0、17、非整数或布尔值
- **THEN** 在网络调用前给出指向控件的中文错误，上传和生成调用数均为零

### Requirement: IMG-03 Explicit protocol selection

系统 SHALL 根据唯一的协议选项构建生成与编辑请求。切换协议时只显示和提交适用字段，保留可编辑的连接配置，不因模型名自动探测或在失败后回退。请求字段、样例和来源见设计 §2.5 与 §3。

#### Scenario: V3 dynamic selections and prompt

- **WHEN** V3 宿主按 is_input_list 分组，将多行 STRING 和 DynamicCombo 传给节点
- **THEN** 从字典中的同名字段读取协议和 Images 请求格式，从选中分支读取单值子控件。保留提示词内部换行。四种协议及 GPT Image 2 嵌套选项均能进入对应请求
- **AND** 提示词与各选项收到空列表、多值或错误类型时按控件报错，生成及上传次数均为零

#### Scenario: Gemini integration

- **WHEN** 使用默认路径或已带 /v1beta 的自定义地址，选择 4:5、4K、high 和搜索
- **THEN** 只拼接一次版本段，使用所填模型，单个 contents 元素内先发文本再按序发独立图片段，尺寸、比例、思考强度和工具映射正确
- **AND** auto 省略比例，关闭搜索省略 tools。IMAGE+TEXT 分离正常正文，忽略思考段并取最后一个非思考图片段，终稿损坏不得取草稿冒充

#### Scenario: Images and chat integrations

- **WHEN** 分别模拟 OpenAI Images 通用与 GPT Image 2 格式，以及支持图片返回的 Chat Completions
- **THEN** Images 无图走 generations，有图走 edits，验证文件字段、字节、数量与次序。Chat 在一条用户消息内携带完整图文。每个请求只取一张终稿
- **AND** 解码有效 Base64 或下载允许的图片 URL，纯文本响应不能冒充成功。并发请求间不得耗尽彼此的文件流

#### Scenario: RunningHub asynchronous integration

- **WHEN** 选择 RunningHub，接三张图生成四张，模拟上传乱序和多次查询
- **THEN** 三张图各上传一次，恢复引用顺序后按并发上限创建四个带完整 imageUrls 的任务。每个 taskId 只查询其自身状态，查询不增加生成数
- **AND** 无图跳过上传并选择文生图。任一上传失败时创建数为零。已提交但响应未知、查询超时或终态失败均不得重建任务。查询遇到瞬时传输失败或无法解析的响应时在剩余预算内继续轮询，不立即判定失败

### Requirement: IMG-04 One generation per requested image

预检与素材准备成功后，系统 SHALL 按编号调度 N 张，N 等于生成张数。同时处理的编号数不超过 min(N, max_concurrency)，从请求构造直至终态、下载与解码完成才释放名额。任何编号最多提交一次，不设额外的十路上限，不自动补发、重试创建或切换服务商。上传、查询和下载不计入生成数。

#### Scenario: Concurrency independent of input count

- **WHEN** 对每个整数 N 从 1 到 16 分别执行，最大并发数设为 16，模拟传输层暂不放行任一生成响应
- **THEN** 首个响应返回前已观察到 N 个生成提交，每份请求有完整的参考图组。释放响应后本次总提交数仍为 N

#### Scenario: Bounded rolling concurrency

- **WHEN** 目标 4，最大并发数 2，第 1 张被阻塞，第 2 张失败、第 3 张成功
- **THEN** 首先只启动 1、2。第 2 张失败即启动 3，3 完成即启动 4，无需等待 1。每项均只处理一次，每次完成均更新进度，等待名额不占用网络超时
- **AND** 上限 1 时串行。取消后不再启动待处理编号，已发仅按真正进入生成传输的编号计算

#### Scenario: Interrupt and timeouts

- **WHEN** 在素材准备期间取消，或部分或全部生成请求已发出后取消
- **THEN** 不再启动新的网络操作，释放本地待处理任务与连接并传播宿主中断，不宣称远端已撤销。单项正常超时仅记为该项失败，不触发补发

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

### Requirement: IMG-12 Observable request accounting

系统 SHALL 按实际进入生成传输调用的原始编号计数，分别记录准备失败、已提交但结果未知、成功与失败。已发表示本地发起的生成尝试，不代表远端已接收或已扣费。已发 SHALL 由传输边界的结构化记录（编号、阶段）计算，不得由错误文本反推。

#### Scenario: Failure before and after submission

- **WHEN** 目标为 4，上传未通过，或生成 POST 已发且 HTTP 200 返回损坏图片，或请求体在进入传输前构造失败
- **THEN** 前者与后者已发为 0，中间情形该编号计入已发且注明响应解析失败和可能计费。上传、查询与下载不计入已发。上传超时只报告上传失败与未创建任务，不附带计费提示。异常类型不能替代阶段记录
- **AND** 全部失败抛出中文汇总，部分成功保留有效图片。正常结束时目标等于成功数加失败数，未发项须可识别。中断按 IMG-11 传播

#### Scenario: First request failed and later images differ in size

- **WHEN** 1 失败，2 与 3 成功且尺寸不同，3 先于 2 返回
- **THEN** 输出按 2、3 排列并保留两张各自的尺寸。正文、失败和日志均使用原始编号，不报告尺寸对齐

#### Scenario: SDK progress updates

- **WHEN** 节点在宿主执行上下文中运行，且固定 SDK 的进度注册表可用
- **THEN** 每个生成编号完成（成功或失败）时经 `comfy_execution.progress.get_progress_state()` 更新一次进度，节点 ID 为当前执行上下文的节点；中断传播后不再更新。进度实现不可用时不影响生成结果

#### Scenario: Ordered progress and mixed failures

- **WHEN** 多个线程接近同时结束，或部分编号在构造阶段失败
- **THEN** 在当前执行上下文按 1 至 N 单调更新进度。已发统计与费用提示只根据真正进入创建传输的编号计算

### Requirement: IMG-16 Correlated generation logs

节点 SHALL 用标准 logging 在本地关联一次执行及其原始编号，按实际完成事件及时报告单项结果。计时使用单调时钟，仅记录可验证的传输事实。日志 SHALL NOT 改变 IMG-04、05、11、12、15 的调用、输出、取消及脱敏规则。

#### Scenario: Concurrent completion and repeated batches

- **WHEN** 同一节点连续生成，前一批的 3 先失败，1、2 随后成功
- **THEN** 各批使用独立短编号。开头给出节点、时间、服务主机、协议、模型、有效画面设置、参考图数、目标张数、并发上限及超时。每项完成后立即打印原编号和耗时，成功含原图尺寸，失败按 WARNING 给出受控原因。正常 INFO 不逐张重复打印开始
- **AND** 汇总含耗时、目标、已发、成功、失败和失败编号。按原编号交付成图。准备失败明确已发 0，中断不把迟到结果报为完成

#### Scenario: Response truncated or absent

- **WHEN** 生成 POST 在响应头前失败、收到 HTTP 200 后读取中断、完整返回却无法解析，或后续查询与下载失败
- **THEN** 区分上述阶段，报告可观察的 HTTP 状态、等到响应头和读取响应体的耗时。IncompleteRead 仅按异常可证明的字节数报告已读与缺口，分块未知时不推算总长。不把传输失败定性为供应商故障或已扣费
- **AND** 不重复生成，不将下载、查询的响应归到创建请求。日志不保留响应体、签名地址、密钥、提示词、任意异常原文或原始响应头。仅允许从指定响应头提取通过格式与敏感值检查的请求 ID，缺失或无效时省略，不影响成图

#### Scenario: TLS diagnostics and timing

- **WHEN** 生成、上传、查询或下载遇到直接或由 URLError 包装的 SSL 异常，或正文读取期间发生 TLS 错误
- **THEN** 区分未取到响应头和读取中断，区分证书验证、提前 EOF、协议错误及无法细分的 SSL 异常。仅输出允许的 library、reason 及数值 errno、证书验证码等，不拼接异常原文、证书内容或未验证字段，不猜测责任方或重发
- **AND** 生成日志记录相对本批起点的实际传输开始时间及请求体字节数。等待并发名额与响应等待分开，普通超时和连接重置可区分
