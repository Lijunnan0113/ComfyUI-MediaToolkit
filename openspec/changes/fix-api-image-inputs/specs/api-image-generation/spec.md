## MODIFIED Requirements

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

### Requirement: IMG-06 Credential isolation

系统 SHALL 优先使用直填 Key，仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至 `APIYI_API_KEY`。鉴权凭据只能传给配置的 API 服务。节点 SHALL 明示未受控件保护的明文输入可能被工作流或元数据保存。

#### Scenario: Browser-entered API key

- **WHEN** 在已加载扩展的节点中填写密钥并排队
- **THEN** 画布与普通工作流只保留遮罩，执行 prompt 使用由宿主进程公钥加密且绑定 Base URL 的密文。同一节点输入未变时复用密文，清空后不复用密钥
- **AND** 仅剩遮罩、地址不符、密文损坏或进程密钥失效时阻止生成，不回退到明文或环境密钥。外部客户端原有的明文 API 输入仍可用

#### Scenario: Endpoint changes and downloads

- **WHEN** 切换至自定义服务且密钥为空，或目标服务器返回重定向，或图片由不同域名提供
- **THEN** 自定义服务不继承环境密钥，不跟随 API 重定向，下载不发送 API 鉴权头。拒绝不合法的资源地址且不记录敏感值
