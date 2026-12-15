# API Image Generation Specification

## Purpose

定义「API 图像生成」原生 V3 节点（`MediaToolkit_GenerateImageByAPI`）的输入输出契约、四种接口协议、并发与参考图组规则、输出对齐与凭据隔离。协议逻辑复用 ComfyUI-relayapi@aa5173f（MIT）按设计改写；实现见 `nodes/image/generate_image_by_api.py`、`core/api_protocols.py`、`core/api_http.py`。D1（每次运行都生成 vs 普通缓存）未决时保留宿主普通缓存；线上效果与真实服务行为待用户手动验收。

## Requirements

### Requirement: IMG-01 Single V3 node and inputs

系统 SHALL 注册一个普通 V3 处理节点 `MediaToolkit_GenerateImageByAPI`，显示名「API 图像生成」，分类 `MediaToolkit/图像`。节点 SHALL 使用设计 §2 的输入输出契约，独立于 Relay 设置和 Comfy 账号鉴权，中文帮助由 Schema 生成。

#### Scenario: Direct configuration

- **WHEN** 新建节点，只填测试密钥和提示词，使用默认配置并接入预览输出
- **THEN** 默认 Gemini 原生、`https://api.apiyi.com`、`gemini-nano-banana-2.1`、1 张、1:1、2K、medium、IMAGE、搜索关闭、360 秒，执行一次纯文本生成
- **AND** 可以直接更改地址、模型和密钥，无 info、seed、轮次、并发字段、额外运行按钮或隐藏的第三方节点依赖

#### Scenario: Reject invalid configuration before transmission

- **WHEN** 密钥缺失、提示词全空白、模型为空、地址非法、参数类型或枚举不合法，或生成张数为 0、17、非整数或布尔值
- **THEN** 在网络调用前给出指向控件的中文错误，上传和生成调用数均为零

### Requirement: IMG-02 Complete ordered references

节点 SHALL 将本次所有参考图组成同一组，按端口数字、列表次序和张量批内次序稳定展开，保留重复图和各图比例。合计上限 14。输出尺寸设置 SHALL NOT 用于裁切、拼接或强制统一输入尺寸。

#### Scenario: Model and two products

- **WHEN** 图 1 是人模，图 2 是上衣，图 3 是裤子，原比例分别为 2:3、1:1、3:4，选择 4 张 4:5 成图
- **THEN** 每个协议均只创建 4 个生成任务，每个任务都含人模、上衣、裤子及相同提示词和配置
- **AND** 解码请求或回查上传映射能验证三图内容、次序和各自比例。只把张数改为 1 时仍完整传入三图

#### Scenario: Batches and host lists

- **WHEN** 端口 1 输入一个张量，端口 2 输入两帧 IMAGE 批次或包含两张图的宿主列表，选择 4 张
- **THEN** 一次宿主调度只执行一个生成批次，四个请求各含三图。不得丢弃后帧、按列表逐项收费或做笛卡尔积
- **AND** 按数字排列 image_2 与 image_10，空闲插口跳过。已连接的坏图、空批次、超过上限和多值标量均在本地报错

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
- **THEN** 三张图各上传一次，恢复引用顺序后并发创建四个带完整 imageUrls 的任务。每个 taskId 只查询其自身状态，查询不增加生成数
- **AND** 无图跳过上传并选择文生图。任一上传失败时创建数为零。已提交但响应未知、查询超时或终态失败均不得重建任务

### Requirement: IMG-04 One generation per requested image

预检与素材准备成功后，系统 SHALL 一次并发启动 N 个生成请求，N 等于生成张数。任何编号最多提交一次，不设额外的十路上限，不自动补发、重试创建或切换服务商。上传、查询和下载不计入生成数。

#### Scenario: Concurrency independent of input count

- **WHEN** 对每个整数 N 从 1 到 16 分别执行，模拟传输层暂不放行任一生成响应
- **THEN** 首个响应返回前已观察到 N 个生成提交，每份请求有完整的参考图组。释放响应后本次总提交数仍为 N

#### Scenario: Interrupt and timeouts

- **WHEN** 在素材准备期间取消，或在 N 个生成请求已发出后取消
- **THEN** 不再启动新的网络操作，释放本地待处理任务与连接并传播宿主中断，不宣称远端已撤销。单项正常超时仅记为该项失败，不触发补发

### Requirement: IMG-05 Stable results and failures

系统 SHALL 返回槽 0 `images` IMAGE、槽 1 `response` STRING、槽 2 `status` STRING。成功图按原请求编号升序组成 CPU float32 RGB 张量，形状 [B,H,W,3]，值域 0–1，B 等于成功数。禁止自动写图或使用占位图。

#### Scenario: Out-of-order partial success

- **WHEN** 4、2、3、1 依次完成，3 超时，其他图中有尺寸差异
- **THEN** 输出顺序 1、2、4。以 1 的尺寸为准，等比缩放并居中补黑边。状态列明目标 4、已发 4、成功 3、失败 1、失败编号与原因、尺寸变化和费用风险
- **AND** 有正文时与成功图片编号对应。纯图或无正文返回空串。进度按完成数更新，失败也计入完成数

#### Scenario: No usable result

- **WHEN** 所有请求均失败，包括 HTTP 200 但无图、限流、损坏图片和超时
- **THEN** 抛出中文汇总错误，不返回空图或伪成功，错误与日志中不得含原始响应、密钥、提示词、参考图、带签名的下载链接

### Requirement: IMG-06 Credential isolation

系统 SHALL 优先使用直填 Key，仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至 `APIYI_API_KEY`。鉴权凭据只能传给配置的 API 服务。节点 SHALL 明示未受控件保护的明文输入可能被工作流或元数据保存。

#### Scenario: Browser-entered API key

- **WHEN** 在已加载扩展的节点中填写密钥并排队
- **THEN** 画布与普通工作流只保留遮罩，执行 prompt 使用由宿主进程公钥加密且绑定 Base URL 的密文。同一节点输入未变时复用密文，清空后不复用密钥
- **AND** 仅剩遮罩、地址不符、密文损坏或进程密钥失效时阻止生成，不回退到明文或环境密钥。外部客户端原有的明文 API 输入仍可用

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
