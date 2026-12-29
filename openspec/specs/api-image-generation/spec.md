# API Image Generation Specification

## Purpose

定义「API 图像生成」原生 V3 节点（`MediaToolkit_GenerateImageByAPI`）的输入输出契约、四种接口协议、并发与参考图组规则、原尺寸输出与凭据隔离（IMG-01 至 IMG-07）、参数联动、请求编排、取消、响应解析与安全诊断（IMG-08 至 IMG-16），以及地址绑定、完整下载、查询归因、生效参数与单批请求复用（IMG-17 至 IMG-21）。协议逻辑复用 ComfyUI-relayapi@aa5173f（MIT）按设计改写；实现见 `nodes/image/generate_image_by_api.py`、`core/api_batch.py`、`core/api_media.py`、`core/api_protocols.py`、`core/api_http.py`。D1（每次运行都生成 vs 普通缓存）未决时保留宿主普通缓存；线上效果与真实服务行为待用户手动验收。

## Requirements

### Requirement: IMG-01 Single V3 node and inputs

系统 SHALL 注册一个普通 V3 处理节点 `MediaToolkit_GenerateImageByAPI`，显示名「API 图像生成」，分类 `MediaToolkit/图像`。节点 SHALL 使用设计 §2 的输入输出契约，独立于 Relay 设置和 Comfy 账号鉴权，中文帮助由 Schema 生成。

#### Scenario: Direct configuration

- **WHEN** 新建节点，只填测试密钥和提示词，使用默认配置并接入预览输出
- **THEN** 默认 Gemini 原生、`https://api.apiyi.com`、`gemini-nano-banana-2.1`、1 张、1:1、2K、auto（不发送思考配置）、IMAGE、搜索关闭、360 秒，执行一次纯文本生成
- **AND** 可以直接更改地址、模型和密钥，最大并发数 max_concurrency 作为末尾可选整数控件，范围 1～16，默认 2，旧输入缺省同样取 2。无 info、seed、轮次、额外运行按钮或隐藏的第三方节点依赖

#### Scenario: Reject invalid configuration before transmission

- **WHEN** 密钥缺失、提示词全空白、模型为空、地址非法、参数类型或枚举不合法，或生成张数、最大并发数任一为 0、17、非整数或布尔值
- **THEN** 在网络调用前给出指向控件的中文错误，上传和生成调用数均为零

### Requirement: IMG-02 Complete ordered references

节点 SHALL 将本次所有参考图组成同一组，按端口数字、列表次序和张量批内次序稳定展开，保留重复图和各图比例。提供 16 个参考图端口。Gemini 的 gemini-nano-banana-2.1 合计最多 14 张，GPT Image 2 分支最多 16 张。其他模型的列表和批次由服务商确定上限。输出尺寸设置 SHALL NOT 用于裁切、拼接或强制统一输入尺寸。

#### Scenario: Model and two products

- **WHEN** 图 1 是人模，图 2 是上衣，图 3 是裤子，原比例分别为 2:3、1:1、3:4，选择 4 张 4:5 成图
- **THEN** 每个协议均只创建 4 个生成任务，每个任务都含人模、上衣、裤子及相同提示词和配置
- **AND** 解码请求或回查上传映射能验证三图内容、次序和各自比例。只把张数改为 1 时仍完整传入三图

#### Scenario: Batches and host lists

- **WHEN** 端口 1 输入一个张量，端口 2 输入两帧 IMAGE 批次或包含两张图的宿主列表，选择 4 张
- **THEN** 一次宿主调度只执行一个生成批次，四个请求各含三图。不得丢弃后帧、按列表逐项收费或做笛卡尔积
- **AND** 按数字排列 image_2 与 image_10，空闲插口跳过。已连接的坏图、超过上限和多值标量均在本地报错；混合组跳过空项。显式传入参考图却全部为空时零上传零生成，未连接参考图仍允许文生图

### Requirement: IMG-03 Explicit protocol selection

系统 SHALL 根据唯一的协议选项构建生成与编辑请求。切换协议时只显示和提交适用字段，保留可编辑的连接配置，不因模型名自动探测或在失败后回退。请求字段、样例和来源见设计 §2.5 与 §3。

#### Scenario: V3 dynamic selections and prompt

- **WHEN** V3 宿主按 is_input_list 分组，将多行 STRING 和 DynamicCombo 传给节点
- **THEN** 从字典中的同名字段读取协议和 Images 请求格式，从选中分支读取单值子控件。提示词仅判空，原文含首尾空白和换行。四种协议及 GPT Image 2 嵌套选项均能进入对应请求
- **AND** 提示词与各选项收到空列表、多值或错误类型时按控件报错，生成及上传次数均为零

#### Scenario: Gemini integration

- **WHEN** 使用默认路径或已带 /v1beta 的自定义地址，选择 4:5、4K、high 和搜索
- **THEN** 只拼接一次版本段，使用所填模型，单个 contents 元素内先发文本再按序发独立图片段，尺寸、比例、思考强度和工具映射正确
- **AND** auto 省略比例，关闭搜索省略 tools。思考强度 auto 省略 thinkingConfig，显式档位继续发送。IMAGE+TEXT 分离正常正文，忽略思考段并取最后一个非思考图片段，终稿损坏不得取草稿冒充

#### Scenario: Images and chat integrations

- **WHEN** 分别模拟 OpenAI Images 通用与 GPT Image 2 格式，以及支持图片返回的 Chat Completions
- **THEN** Images 无图走 generations，有图走 edits，验证文件字段、字节、数量与次序。Chat 在一条用户消息内携带完整图文，固定比例另用独立文本段，原始提示词保持完整。RunningHub 的 auto 省略 aspectRatio。每个请求只取一张终稿
- **AND** 解码有效 Base64 或下载允许的图片 URL，纯文本响应不能冒充成功。并发请求间不得耗尽彼此的文件流

#### Scenario: RunningHub asynchronous integration

- **WHEN** 选择 RunningHub，接三张图生成四张，模拟上传乱序和多次查询
- **THEN** 三张图各上传一次，恢复引用顺序后按并发上限创建四个带完整 imageUrls 的任务。每个 taskId 只查询其自身状态，查询不增加生成数
- **AND** 无图跳过上传并选择文生图。任一上传失败时创建数为零。已提交但响应未知、查询超时或终态失败均不得重建任务。查询遇到瞬时传输失败或无法解析的响应时在剩余预算内继续轮询，不立即判定失败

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
- **THEN** 工作线程确认创建拒绝即关闭新编号准入，与下一编号准入互斥。无须等协调线程消费该事件，已准入项继续至完成。限流不等待，不重发。仅依据创建阶段状态码判断，上传、查询、下载不触发此策略
- **AND** 5xx、SSL、短读、无图及解码失败仍按单项失败处理，正常补位

#### Scenario: Rejection queued during a progress update

- **WHEN** 目标 5、并发 2，协调线程处理首项成功进度期间，另一项的创建拒绝已进入完成队列
- **THEN** 不启动编号 3，已发 2、成功 1、失败 1、未提交 3。由协调线程按 1～5 更新进度，拒绝不影响已准入项的查询与下载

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

#### Scenario: Billing uncertainty

- **WHEN** 创建明确拒绝或已发请求结果未知
- **THEN** 区分拒绝和未知结果，仅对后者或已提交后失败汇总一次可能计费提示。

#### Scenario: Preserve in-flight results

- **WHEN** 目标 5、并发 2，先收到创建 HTTP 413，另一项随后成功
- **THEN** 仅两次创建，交付在途成功项，状态含目标 5、已发 2、成功 1、失败 1、未提交 3 和对应编号。无成功时抛出含同口径统计与受控原因的中文错误

### Requirement: IMG-06 Credential isolation

系统 SHALL 将图像生成节点的画布直填密钥仅保存在 ComfyUI 后端进程内存中，不读写旧凭据文件，不设置环境变量。外部调用只需在 `api_key` 传原始字符串。仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至预设的 `APIYI_API_KEY`。鉴权凭据只能传给配置的服务。

#### Scenario: Browser-entered API key

- **WHEN** 用户在已加载扩展的经典或 Vue 画布上确认填写密钥，或粘贴完整值替换旧值
- **THEN** 经宿主 POST 保存到内存。控件和普通工作流仅保留全遮罩、空值或待重填提示。刷新同一标签页后相同工作流、节点及地址可以复用。不同节点和工作流互不覆盖。无需安全上下文或新依赖
- **AND** 清空移除当前绑定。重启宿主、缺失引用、地址改变、保存失败和仅有旧遮罩时提示重新填写，禁止上传、创建或回退环境密钥。旧凭据文件保持原样。节点说明覆盖传输及未由控件保护的输入

#### Scenario: Save an edit once

- **WHEN** 输入框仍有焦点时排队，随后重复排队或失焦，期间没有新输入
- **THEN** 对同一次编辑只提交一次凭据 POST，失败时提示重填。再次编辑仍可提交新值。导出自身发出零次请求

#### Scenario: Retire obsolete canvas references

- **WHEN** 用户切换服务地址、清空当前绑定，或在另一标签页为相同工作流、节点和地址重新填写密钥
- **THEN** 地址切换时解除原绑定，重填后仅最新引用有效。清空只解除与所持引用一致的绑定，过期清空不得影响新值。已入队任务的凭据快照不受影响
- **AND** 画布绑定与任务快照分别计数。画布保留最近使用的 1024 个绑定，超出后淘汰最久未使用者。失效引用提示重填，不使用环境密钥

#### Scenario: Replace a masked key by pasting

- **WHEN** 用户向有遮罩的密钥栏任意位置粘贴并确认完整密钥
- **THEN** 新值整栏替换，旧值和遮罩不参与拼接。显式清空后按空值规则处理

#### Scenario: Export API workflow and supply a key

- **WHEN** 直填、编辑、清空或重载后导出 API 工作流
- **THEN** 直填栏的 `inputs.api_key` 始终为 `""`，不含密钥片段、地址、遮罩或内部引用。导出不提交请求。连线保持连线
- **AND** 外部应用只将空串替换为原始密钥字符串，沿用独立的 `base_url`。外部调用不读取、覆盖或清除画布缓存

#### Scenario: Queue and replay

- **WHEN** 画布排队或外部 API 提交直填密钥
- **THEN** 画布只给排队副本填入当前节点的临时引用。宿主入队时固定本次凭据，队列、历史和生成图片的 prompt 不含直填原文。换密钥不会让已排队任务改用新值。其他节点、连线和排队选项保持不变
- **AND** 同一进程中相同节点、地址和密钥重复排队保持相同缓存输入，密钥改变时输入改变。无效或错配的引用不得作为明文或空值使用

#### Scenario: Endpoint changes and downloads

- **WHEN** 切换至自定义服务且密钥为空，或目标服务器返回重定向，或图片由不同域名提供
- **THEN** 自定义服务不继承环境密钥，不跟随 API 重定向，下载不发送 API 鉴权头。拒绝不合法的资源地址且不记录敏感值

### Requirement: IMG-07 Native run entry

节点 SHALL 只在参与输出依赖时由 ComfyUI 执行。仅编辑控件不允许发请求。D1 未定时保留普通缓存，不得通过全局禁用缓存或无条件变化指纹隐式开启重复计费。

#### Scenario: Editing or unused branch

- **WHEN** 用户只编辑控件，或本轮所有输出均不依赖该节点
- **THEN** 无上传、提交、查询或下载请求

#### Scenario: Unresolved repeat billing

- **WHEN** D1 尚未定案，同一节点的输入及祖先缓存有效，仅改变下游文件名后运行
- **THEN** 不强制重新生成。定案后先更新本场景与设计中对应的两条重复执行验收，再进行实现与回归

### Requirement: IMG-08 Protocol-specific controls

节点 SHALL 由同一组协议能力定义驱动 Schema、画布选项、服务端校验与请求映射。所选协议、Images 请求格式和 Gemini 模型 ID 决定比例与分辨率选项。每个呈现给用户的合法选项都能通过对应分支预检并产生规定的请求语义。前端联动 SHALL 读取固定 SDK 实际导出的节点定义结构（`nodeData.input.required.<控件 id>[1]`）并按官方 ComboWidget 的 `options.values` 结构写入比例和分辨率选项。

#### Scenario: Switch protocol and restore workflow

- **WHEN** 切换协议、切换 Images 请求格式或重新加载已有工作流
- **THEN** 保留原字段 ID、类型、控件位置、连线、提示词、模型、地址及仍适用的值。联动仅影响当前节点，不写用户工作流文件，不发送生成、上传、查询或下载请求
- **AND** 新分支不能使用的比例保留用户原值并提示重新选择，禁止静默改成 auto 或其他比例后提交。外部 API 输入与画布走相同的有效值校验，非法值在上传前被拒绝

#### Scenario: Frontend binding against the real node definition

- **WHEN** 以固定 SDK `GET_NODE_INFO_V1` 的实际输出触发节点创建事件，比例控件按官方 ComboWidget 结构持有 `options.values`
- **THEN** 协议控件绑定回调，比例选项被子集化为当前分支的比例集合且当前合法值保持不变。协议子控件在主控件之后创建、或工作流重载时，联动重新应用；多实例互不影响

#### Scenario: Ratios for all five request variants

- **WHEN** 在任一分支选择 4:5，或在 GPT Image 2 选择 1:3、3:1
- **THEN** 节点通过本地预检。Gemini 写入 imageConfig，Images 通用写入 aspect_ratio，GPT Image 2 产生对应的明确像素尺寸，Chat 另发比例约束段，RunningHub 写入 aspectRatio
- **AND** 保留各分支有效比例，RunningHub 的 auto 不指定比例。Gemini 专有极端比例不得显示在其他分支。GPT Image 2 的固定比例不能退化为 size=auto

#### Scenario: Inactive values from an existing workflow

- **WHEN** 切出 Gemini 后旧工作流仍带 google_search=true，或 Chat 仍带先前的分辨率
- **THEN** 非 Gemini 分支不显示搜索控件，不发送搜索字段，不报告搜索费用。Chat 不显示或使用分辨率。忽略非活动分支的残留值，不让这些值覆盖当前选项
- **AND** Gemini 仅在显式开启时提交搜索。Images 通用不发送 GPT 质量或审核字段。RunningHub 只读本分支画质

#### Scenario: Dynamic child replacement

- **WHEN** 切到 Images 后宿主同步替换请求格式控件，或重载后子控件对象变化
- **THEN** 无需依赖宿主提供 onWidgetAdded。当前控件能切换通用和 GPT 比例，非法旧比例在画布有可见提示，重选合法值时提示立即消失。非活动顶层控件的残留值不参与业务校验
- **AND** 比例待重选时保留原值和宿主序列化方式。重选有效比例或重载有效值后，恢复控件原有标签

#### Scenario: Gemini model options

- **WHEN** Gemini 原生协议收到去除首尾空白的模型 ID
- **THEN** `gemini_3_pro`、`gemini-3-pro-image` 及后者的 `-preview` 版本支持 1:1、2:3、3:2、3:4、4:3、4:5、5:4、9:16、16:9、21:9 和 1K、2K、4K
- **AND** `gemini_3.1_flash`、`gemini-3.1-flash-image` 及后者的 `-preview` 版本、`gemini-nano-banana-2.1`、`gemini-nano-banana-3` 和未识别的自定义模型在上述范围基础上均支持 1:4、4:1、1:8、8:1。仅上述 Flash 另支持 512，仅 `gemini-nano-banana-3` 另支持 8K
- **AND** 保留请求模型 ID，使用 imageConfig.imageSize 字符串传档位，固定比例原样传 aspectRatio，auto 省略该字段。默认 2K 不变，其他协议不增加档位

#### Scenario: Switch or wire a Gemini model

- **WHEN** 编辑模型、切换协议、重载工作流或连接模型输入
- **THEN** 两个控件按直填模型更新，模型由连线提供时展示 Gemini 并集。无效旧值保留并提示重选，重新有效时恢复原标签。联动不发请求
- **AND** 后端按实际输入校验直填、连线与 API，比例或分辨率无效时指出对应字段，零上传、零生成，不自动替换

### Requirement: IMG-09 Endpoint and reference preflight

节点 SHALL 在上传或生成之前完成连接配置、当前分支输入和整组图片的校验。地址标准化不得扩大凭据适用范围。参考图校验 SHALL 保留既有量化与数值行为，不新增规格未登记的限制。

#### Scenario: Version suffix and path prefix

- **WHEN** 基址为合法 HTTPS 根地址或带代理前缀，末尾可有斜杠，Gemini 可带 /v1beta，Images 和 Chat 可带 /v1
- **THEN** 保留代理前缀，按完整末尾路径段拼接一次版本与端点。Images 的 generations 与 edits 均适用。RunningHub 沿用根地址拼接 /openapi/v2 的规则
- **AND** 版本路径重复、已知错配版本、完整请求端点、查询串、片段或内嵌凭据在本地拒绝。允许 /openapi/team 等代理前缀，只匹配完整端点后缀。不得把路径中间的 v1 字样当成版本删除

#### Scenario: Public destination enforcement

- **WHEN** Base URL 或结果图地址使用回环、私网、链路本地、CGNAT、保留地址、本地域或尾点/短写/十进制/十六进制/八进制 IPv4 形式
- **THEN** 地址预检在本地按字面形式拒绝该目标，不进行 DNS 解析。拒绝信息不回显敏感值

#### Scenario: No pre-connection DNS resolution

- **WHEN** Base URL 或结果图地址使用公网域名字面形式，无论本机 DNS 或 TUN/代理将其解析为何种地址
- **THEN** 节点与默认传输不在连接前解析或校验域名地址，直接把连接交给系统网络栈与本机代理；域名解析或连接失败按普通传输超时或断线处理，不推断为内网目标

#### Scenario: Model IDs by transport

- **WHEN** 模型名含 `/`、`\` 或 `..`，分别用于 URL 路径段协议（Gemini、RunningHub）与 JSON 请求体协议（Images、Chat）
- **THEN** URL 路径段协议在本地拒绝路径分隔符与目录跳转；JSON 请求体协议允许带厂商前缀的 `/`，仍拒绝完整 URL、查询参数、控制字符与首尾空白外的空白

#### Scenario: Mixed tensors and invalid references

- **WHEN** 宿主列表或批次中包含 CPU 可读的有限浮点图像，包括 BF16、FP16 和 FP32
- **THEN** 保留端口、列表及批内顺序。单通道复制为 RGB，RGB 保持三通道，RGBA 保留透明度写入 PNG，只有 Alpha 含非有限值时忽略该通道并使用 RGB。仅为编码转换到可用的浮点类型，不修改原张量
- **AND** 非 1、3、4 通道，非法维度、颜色非有限、非浮点或总数超过对应分支上限时，整批零上传零生成。坏图错误按端口及有效帧序号指出。空端口值、空列表或 0 帧批次张量视为空项跳过；同一端口内有效帧与空批次混合时保留有效帧按序展开，不因空项拒绝

#### Scenario: Unchanged quantization and limits

- **WHEN** 参考图包含有限像素值 -0.0001、0.5 和 1.0001
- **THEN** 节点接受超出 [0,1] 的有限值。编码时将像素限制在 [0,1]，乘 255 后截断为 uint8，分别得到 0、127 和 255。不按单张像素数或编码字节数拒绝合法输入

#### Scenario: Nested empty list

- **WHEN** 同一参考图端口的有效帧与嵌套空列表混合
- **THEN** 空列表项跳过，有效帧按原顺序保留并用于上传与生成；超过数量上限时在编码前拒绝

### Requirement: IMG-10 Shared preparation before submission

系统 SHALL 将一次节点执行中的参考图作为有序的同一组素材。每个展开位置只执行一轮素材准备，供本批所有生成复用。重复接入的合法图片保留其各自位置。

#### Scenario: RunningHub uploads before fan-out

- **WHEN** RunningHub 收到 M 张参考图并要求 N 张成图，全部准备成功
- **THEN** 共上传 M 次，所有上传成功后才允许第一次任务创建。每个任务携带同一组按输入顺序排列的 M 个有效地址。M 为零时走文生图，不上传也不填充虚假引用
- **AND** 任一次上传或返回地址校验失败时，停止新增上传，处理已在途操作，创建、查询、下载数均为零。不得降级成文生图、跳图或自动重传

#### Scenario: Immutable media across concurrent requests

- **WHEN** Gemini、Images 或 Chat 使用相同参考图生成多张
- **THEN** 各位置的最终图片编码在并发提交前完成。每份请求包含相同有序素材且可独立读取，不能共享可被耗尽的文件流。每张参考图 SHALL 按输入宽高编码为 PNG，保留既有 RGB 量化后的全部像素，不自动缩小、裁切或补边

#### Scenario: Gemini references without a local byte budget

- **WHEN** 默认或自定义地址的 Gemini 请求含单张超过 1.5 MiB 且长边超过 2048 的 PNG，或多张 PNG 合计超过 6 MiB
- **THEN** 节点 SHALL 按原尺寸和次序发送全部参考图，不按单图或整组字节数拦截，不改变输入张量。编码失败仍在生成前整批停止
- **AND** 当生成端返回 HTTP 413 时，报告 HTTP 413 和请求体过大，按已发计数，不回显服务端正文，不自动缩图重试

### Requirement: IMG-11 Interrupt and deadline handling

系统 SHALL 在准备、提交、等待响应、查询及下载阶段响应宿主中断。一次宿主中断适用于整个批次，优先于部分成功及普通错误。宿主中断按固定 SDK 的真实定义识别：`InterruptProcessingException` 直接继承 `BaseException`，且宿主的检查函数在抛出后清除中断标志。

#### Scenario: One-shot host interruption

- **WHEN** 模拟宿主仅一次抛出 BaseException 子类的 InterruptProcessingException，或有网络响应被屏障扣住时检测到中断
- **THEN** 立即禁止该批次开始任何新网络操作，停止本地等待并向宿主传播中断。无需释放远端响应屏障即可观察到节点退出。不得将中断计为单图失败或返回已有部分结果
- **AND** 任一线程（工作线程或协调线程）首次捕获中断即置停止标志并保留原异常；后续所有取消检查只依据停止标志。迟到的响应不得启动后续查询、下载、补发或写入下一批。不得承诺远端撤销或免计费

#### Scenario: Upload wait is stoppable

- **WHEN** RunningHub 准备阶段的本地等待（上传前、编码后或模拟传输阻塞）期间收到停止信号
- **THEN** 不再开始下一次上传，等待在取消检查点退出并向宿主传播中断。已交给系统网络栈的请求按其超时结束，不计为成功或失败

#### Scenario: Independent request and polling deadlines

- **WHEN** 单项请求超时、服务端限流、创建结果未知或查询耗尽预算
- **THEN** 普通单项失败不取消其他编号，任何编号至多尝试一次创建。RunningHub 仅查询原 taskId，等待和查询都受剩余 600 秒轮询预算约束，预算耗尽后不再发请求；预算内的瞬时查询传输失败或无法解析响应继续轮询
- **AND** 明确终态立即停止查询。状态未知时不得宣称任务未创建或建议自动重建

#### Scenario: Stopped transport and late results

- **WHEN** 上一次检查通过后、进入传输前停止，或响应于中断后返回
- **THEN** 停止后拒绝尚未准入的调用，不登记已发。迟到的结果不再进入生成响应解析、图片解码或进度更新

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

### Requirement: IMG-13 Gemini final image selection

解析器 SHALL 按候选顺序查找可用成图，每个候选只取最后一个非思考图片段。支持 inlineData、inline_data 及声明的成图地址。终稿损坏可继续查看独立候选，不把同一候选的草稿冒充终稿。

#### Scenario: Damaged draft or final image

- **WHEN** 损坏草稿后有有效终稿，或有效草稿后有明确声明为图像但 data 缺失、为空、Base64 非法或内容不可解码的终稿
- **THEN** 前者返回有效终稿，后者该项失败。不得回退到草稿。保留非思考正文顺序，不让尾随文本或思考图覆盖终稿
- **AND** 无有效图片时 HTTP 200 也不能算成功。只返回文本时不给占位图

#### Scenario: Empty final object

- **WHEN** 有效图片段后出现 null、空对象或无图片声明且无数据的 inlineData 或 inline_data
- **THEN** 跳过空字段，保留上一有效图片和同段正文。明确声明的损坏终稿仍失败

### Requirement: IMG-14 Chat and Images response separation

Chat 解析器 SHALL 支持各条回复的结构化图片和 message.images、data URI、Markdown 图片和单独成行的 HTTPS 图片 URL。Images SHALL 依次解析 data 各项，每项优先读取 b64_json，失败后可以使用同次响应内明确的成图地址。资源上限 SHALL 在读取图像头部尺寸后、像素格式转换与完整像素分配之前检查。

#### Scenario: Chat content variants

- **WHEN** message.content 为字符串或数组，包含 text 文本项、image_url 字符串或含 url 的对象，或文本内有明确图片标记
- **THEN** 按原顺序提取第一张可用的明确图片，文本项与字符串用相同规则。只将正常正文交给回复口，移除图片标记、图片数据和签名图片地址，无正文时返回空串
- **AND** 同一段文本内多种标记按文本偏移合并排序，先出现者优先。裸链接只接受整行独立且 URL 路径以已支持图片扩展名结尾的地址，查询串不参与扩展名判断。不得抓取说明句或普通网页链接。没有明确图片时失败且不发下载请求

#### Scenario: Resource checks and fallback

- **WHEN** 图片来自内联数据或结果地址
- **THEN** Gemini、内联图片和下载成图统一按实际解码能力识别格式，取消手写文件头白名单。下载前应用既有地址与重定向限制，下载不带服务鉴权。下载字节上限与解码像素上限分别验收：像素上限在头部尺寸读取后立即判定，超限时不得执行格式转换或分配像素。首选图片损坏时继续检查同一响应中明确的独立成图来源，取得第一张可用图后停止。允许成功的 2xx 响应、缺少尾部填充的 Base64 以及中转返回的其他已知成图结构。不得补发生成、重复访问同一地址或抓取普通正文链接

#### Scenario: Recover explicit image alternatives

- **WHEN** 同一响应中首项损坏、无法下载或无图，另一个 Images 数据项、Gemini 候选、Chat 图片或 RunningHub 成图地址有效
- **THEN** 使用已有结果，不重新生成。保留对应正文与下载限制。普通说明性链接不触发下载，取消后停止检查后续来源。

#### Scenario: Inline image and same-line text

- **WHEN** Chat 文本包含 Markdown 包裹的图片 data URI 或其后以空格分隔的英文正文
- **THEN** 移除完整图片标记并保留正文。按原始顺序选取第一张可解码成图

### Requirement: IMG-15 Safe diagnostics and credential continuity

节点 SHALL 用本地定义的阶段、编号、受控状态及安全提示构造异常与输出，仅在控制台警告中附加脱敏后的服务端错误详情。只有协议层与传输层明确构造的受控错误文本可进入状态；通用异常（包括 `ValueError`、`RuntimeError` 子类、URL 解析器与第三方库异常）的原文一律不拼接。既有 IMG-06 凭据保护不得因参数联动、地址标准化或并发改动而降级。

#### Scenario: Untrusted error fields

- **WHEN** 错误包含凭据、提示词、用户编号、参考图、签名链接、请求回显、换行或终端控制字符
- **THEN** 不记录原始响应。控制台过滤敏感字段和本次凭据、提示词等回显，限制长度及嵌套，防止伪造日志行。节点异常、可见异常链和状态不含服务端自由文本。非对象成功响应仍按形态错误处理

#### Scenario: Provider rejection details

- **WHEN** 上传、生成或查询返回 HTTP 错误，或成功状态码内明确报告业务失败
- **THEN** 控制台按请求阶段展示经过滤的错误字段，保留未知错误码、原有语言、分组、参数和嵌套说明，不按预定义服务错误码或关键词归纳。只在失败时展示，临时查询错误只对应当次查询。HTTP 拒绝调度和计费提示不依赖正文，有效 Retry-After 只作提示
- **AND** HTTP 错误正文最多读取 8192 字节外加一字节探测。支持 JSON 对象和纯文本错误。超限、不可读、网页或二进制等无法安全展示的正文只提供受控提示。保留 HTTP 状态与安全请求 ID，禁止为诊断发起额外请求

#### Scenario: Bound browser token and direct API key

- **WHEN** 重复排队、切换服务地址、清空密钥、重载仅有遮罩的工作流或使用外部 API 客户端
- **THEN** 沿用 IMG-06 的进程内存、按工作流和节点隔离与环境变量优先级。不得将无有效绑定的遮罩或旧版密文占位自动改作明文或环境密钥。相同密钥配置重复排队保持相同的输入值，不额外制造缓存失效

#### Scenario: Invalid server and local values

- **WHEN** 无效地址、非对象响应、构造、图片编码或第三方解析产生异常
- **THEN** 按阶段返回可操作的本地提示。不得回显通用异常内容、未校验的响应头或原始地址。准备失败明确已发 0，不宣称计费

### Requirement: IMG-16 Correlated generation logs

节点 SHALL 用标准 logging 在本地关联一次执行及其原始编号，按实际完成事件及时报告单项结果。计时使用单调时钟，仅记录可验证的传输事实。日志 SHALL NOT 改变 IMG-04、05、11、12、15 的调用、输出、取消及脱敏规则。

#### Scenario: Concurrent completion and repeated batches

- **WHEN** 同一节点连续生成，前一批的 3 先失败，1、2 随后成功
- **THEN** 各批使用独立短编号。开头给出节点、时间、服务主机、协议、模型、有效画面设置、参考图数、目标张数、并发上限及超时。每项完成后立即打印原编号和耗时，成功含原图尺寸，失败按 WARNING 给出受控原因及 IMG-15 允许的服务端详情。正常 INFO 不逐张重复打印开始
- **AND** 汇总含耗时、目标、已发、成功、失败和失败编号。因创建拒绝停止补位时单列未提交数量和编号。按原编号交付成图。准备失败明确已发 0，中断不把迟到结果报为完成

#### Scenario: Response truncated or absent

- **WHEN** 生成 POST 在响应头前失败、收到 HTTP 200 后读取中断、完整返回却无法解析，或后续查询与下载失败
- **THEN** 区分上述阶段，报告可观察的 HTTP 状态、等到响应头和读取响应体的耗时。IncompleteRead 仅按异常可证明的字节数报告已读与缺口，分块未知时不推算总长。不把传输失败定性为供应商故障或已扣费
- **AND** 不重复生成，不将下载、查询的响应归到创建请求。日志不保留原始响应体、签名地址、密钥、提示词、任意异常原文或原始响应头。仅允许从指定响应头提取受控的 Retry-After 等待时间和通过格式与敏感值检查的请求 ID，缺失或无效时省略，不影响成图

#### Scenario: TLS diagnostics and timing

- **WHEN** 生成、上传、查询或下载遇到直接或由 URLError 包装的 SSL 异常，或正文读取期间发生 TLS 错误
- **THEN** 区分未取到响应头和读取中断，区分证书验证、提前 EOF、协议错误及无法细分的 SSL 异常。仅输出允许的 library、reason 及数值 errno、证书验证码等，不拼接异常原文、证书内容或未验证字段，不猜测责任方或重发
- **AND** 生成日志记录相对本批起点的实际传输开始时间及请求体字节数。等待并发名额与响应等待分开，普通超时和连接重置可区分

### Requirement: IMG-17 Address-bound credentials and widget lifetime

节点 SHALL 在同一画布内保护已填写的密钥，地址变化与用户主动清空具有独立语义。前端绑定随节点实例释放。本要求补充 IMG-06 和 IMG-15。

#### Scenario: Destination changes before execution

- **WHEN** 已为地址 A 填写密钥，用户通过控件切换到 B，或排队时连线给出的实际目的地与绑定地址不一致
- **THEN** 旧密钥不得作为 B 的提交值或内存绑定。若用户尚未显式提供匹配的新密钥，阻止该次上传和生成，提示重新填写，不因自动清空而静默使用环境密钥
- **AND** 正常重载同一地址、仅首尾空白或末尾斜杠变化，仍按 IMG-06 验证。显式清空及显式配对的外部 API 输入保留已有规则

#### Scenario: Node removal and widget replacement

- **WHEN** 节点在延时初始化期间、控件重建后或工作流切换时被删除，或同一节点被撤销删除后重新挂载
- **THEN** 已删除实例不再持有活动监听、计时器、DOM 绑定或旧明文引用，迟到回调不能恢复旧绑定。每个活动实例的输入与粘贴仅处理一次，其他实例及原宿主回调不受影响

#### Scenario: Superseded editor and attached callbacks

- **WHEN** 在 A 打开空栏编辑，切换至 B 后才确认，或相同控件经删除撤销、重建、重新配置或切换地址后收到旧回调
- **THEN** 过期编辑或回调不得把 A 的值绑定到 B、覆盖新值或解除待重填状态。旧序列化回调不得获取新挂载中的明文。当前绑定仍可正常填写

#### Scenario: Save and reload while a new key is required

- **WHEN** 地址切换使凭据失效，用户未重填即保存工作流，随后重新打开或撤销删除，即使目标是有环境密钥的默认地址
- **THEN** 原密钥控件保存不含凭据的待重填标记，重载后仍为零上传、零创建、不删除或覆盖其他节点的内存绑定。取消编辑、失焦和控件重建不解除该状态
- **AND** 显式重填可继续执行，主动清空或旧工作流的普通空值按 IMG-06 处理。不得添加明文工作流字段或改变控件位置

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

#### Scenario: Query fails after cancellation

- **WHEN** 宿主中断已传播，之前阻塞的查询才返回失败或抛出超时
- **THEN** 不记录继续等待、单项完成或进度，不再查询、下载或创建。未取消时暂时失败仍按剩余预算处理

### Requirement: IMG-20 Effective settings and cancellation evidence

节点 SHALL 让用户能够辨别当前协议实际使用的画面参数与超时范围。宿主取消 SHALL 按 IMG-11 独立于普通传输异常处理。

#### Scenario: Auto and generation resolution

- **WHEN** 切换协议、重载工作流或更改 auto 下的分辨率
- **THEN** 控件说明或提示与实际请求一致。RunningHub 的 auto 省略比例字段，GPT Image 2 的 auto 不宣称 1K 与 4K 会发送不同尺寸，Chat 不显示或宣称使用无效分辨率。日志不将未生效的设置报告为已应用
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
