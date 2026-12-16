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
- **AND** 无图跳过上传并选择文生图。任一上传失败时创建数为零。已提交但响应未知、查询超时或终态失败均不得重建任务。查询遇到瞬时传输失败或无法解析的响应时在剩余预算内继续轮询，不立即判定失败

### Requirement: IMG-06 Credential isolation

系统 SHALL 优先使用直填 Key，仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至 `APIYI_API_KEY`。鉴权凭据只能传给配置的 API 服务。节点 SHALL 明示未受控件保护的明文输入、排队请求及本机记录可能包含原文；宿主进程 SHALL 按节点 ID 与 Base URL 将直填密钥登记在节点目录本机记录 `api_key_store.json`（权限 0600，已加入 `.gitignore`），参照 ComfyUI-relayapi 的节点设置持久化。画布、普通工作流及队列内嵌工作流只保留遮罩；编辑期间明文不得进入控件序列化值或工作流快照。

#### Scenario: Browser-entered API key

- **WHEN** 在任意访问地址（包括经 HTTP 访问 127.0.0.1 或局域网地址，不要求安全上下文）的已加载扩展节点中填写密钥并排队
- **THEN** 画布与普通工作流只保留遮罩，执行时使用本次填写的完整密钥；前端不依赖 Web Crypto、HTTPS 或 localhost。编辑期间明文只存在于输入元素与内存态，不写入控件值与工作流序列化快照
- **AND** 首次提交的完整密钥按节点 ID 与 Base URL 写入本机记录；重新打开工作流或重启宿主进程后仅剩遮罩时，执行仅在节点 ID 与 Base URL 精确匹配且遮罩长度及非圆点字符与记录密钥一致时恢复同一密钥；地址变化、遮罩不匹配或无记录时要求重填，不向新地址发送旧密钥。同一密钥重复排队保持相同的输入值
- **AND** 排队校验不拒绝仅遮罩字面量；执行阶段仅剩遮罩且无匹配记录或收到旧版密文占位时阻止生成，不回退到明文或环境密钥。外部客户端原有的明文 API 输入仍可用

#### Scenario: Replace a masked key by pasting

- **WHEN** 在经典或 Vue 画布上，用户向已填或重载后仅有遮罩的 Key 栏任意位置粘贴完整密钥，确认编辑并运行
- **THEN** 无需先全选或清空，以本次粘贴的完整值提交并更新该节点的本机记录。普通工作流只保存遮罩。旧值、遮罩和其他节点的输入不参与拼接
- **AND** 显式清空会删除该节点的本机记录并按 IMG-06 回退规则处理。连线值在执行时校验

#### Scenario: Endpoint changes and downloads

- **WHEN** 切换至自定义服务且密钥为空，或目标服务器返回重定向，或图片由不同域名提供
- **THEN** 自定义服务不继承环境密钥，不跟随 API 重定向，下载不发送 API 鉴权头。拒绝不合法的资源地址且不记录敏感值

### Requirement: IMG-09 Endpoint and reference preflight

节点 SHALL 在上传或生成之前完成连接配置、当前分支输入和整组图片的校验。地址标准化不得扩大凭据适用范围。参考图校验 SHALL 保留既有量化与数值行为，不新增规格未登记的限制。

#### Scenario: Version suffix and path prefix

- **WHEN** 基址为合法 HTTPS 根地址或带代理前缀，末尾可有斜杠，Gemini 可带 /v1beta，Images 和 Chat 可带 /v1
- **THEN** 保留代理前缀，按完整末尾路径段拼接一次版本与端点。Images 的 generations 与 edits 均适用。RunningHub 沿用根地址拼接 /openapi/v2 的规则
- **AND** 版本路径重复、已知错配版本、完整请求端点、查询串、片段或内嵌凭据在本地拒绝。不得把路径中间的 v1 字样当成版本删除

#### Scenario: Public destination enforcement

- **WHEN** Base URL 或结果图地址使用回环、私网、链路本地、CGNAT、保留地址、本地域或尾点/短写/十进制/十六进制/八进制 IPv4 形式，或域名解析到上述非全局地址
- **THEN** 地址预检与默认传输连接前校验拒绝该目标；域名在连接前解析且任一解析地址非全局即拒绝。拒绝信息不回显敏感值

#### Scenario: Model IDs by transport

- **WHEN** 模型名含 `/`、`\` 或 `..`，分别用于 URL 路径段协议（Gemini、RunningHub）与 JSON 请求体协议（Images、Chat）
- **THEN** URL 路径段协议在本地拒绝路径分隔符与目录跳转；JSON 请求体协议允许带厂商前缀的 `/`，仍拒绝完整 URL、查询参数、控制字符与首尾空白外的空白

#### Scenario: Mixed tensors and invalid references

- **WHEN** 宿主列表或批次中包含 CPU 可读的有限浮点图像，包括 BF16、FP16 和 FP32，像素范围为 [0,1]
- **THEN** 保留端口、列表及批内顺序。单通道复制为 RGB，RGB 保持三通道，RGBA 取前三通道。仅为编码转换到可用的浮点类型，不修改原张量
- **AND** 非 1、3、4 通道，非法维度、非有限、越界、非浮点或总数超过 14 时，整批零上传零生成。坏图错误按端口及有效帧序号指出。空端口值、空列表或 0 帧批次张量视为空项跳过；同一端口内有效帧与空批次混合时保留有效帧按序展开，不因空项拒绝

#### Scenario: Unchanged quantization and limits

- **WHEN** 参考图像素为 0.5（或任意 [0,1] 内值）送入编码
- **THEN** 量化沿用基线行为：裁剪到 [0,1] 后乘 255 并截断为 uint8（0.5 得 127），不改为四舍五入。除既有 Gemini 组预算与参考图张数上限外，不新增单图像素数上限

#### Scenario: Nested empty list

- **WHEN** 同一参考图端口的有效帧与嵌套空列表混合
- **THEN** 空列表项跳过，有效帧按原顺序保留并用于上传与生成；超过数量上限时在编码前拒绝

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
