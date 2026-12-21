## MODIFIED Requirements

### Requirement: IMG-06 Credential isolation

系统 SHALL 将图像生成节点的画布直填密钥仅保存在 ComfyUI 后端进程内存中，不读写旧凭据文件，不设置环境变量。外部调用只需在 `api_key` 传原始字符串。仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至预设的 `APIYI_API_KEY`。鉴权凭据只能传给配置的服务。

#### Scenario: Browser-entered API key

- **WHEN** 用户在已加载扩展的经典或 Vue 画布上确认填写密钥，或粘贴完整值替换旧值
- **THEN** 经宿主 POST 保存到内存。控件和普通工作流仅保留全遮罩、空值或待重填提示。刷新同一标签页后相同工作流、节点及地址可以复用。不同节点和工作流互不覆盖。无需安全上下文或新依赖
- **AND** 清空移除当前绑定。重启宿主、缺失引用、地址改变、保存失败和仅有旧遮罩时提示重新填写，禁止上传、创建或回退环境密钥。旧凭据文件保持原样。节点说明覆盖传输及未由控件保护的输入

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

### Requirement: IMG-15 Safe diagnostics and credential continuity

节点 SHALL 仅用本地定义的阶段、编号、受控状态及安全提示构造运行诊断。只有协议层与传输层明确构造的受控错误文本可进入状态；通用异常（包括 `ValueError`、`RuntimeError` 子类、URL 解析器与第三方库异常）的原文一律不拼接。既有 IMG-06 凭据保护不得因参数联动、地址标准化或并发改动而降级。

#### Scenario: Untrusted error fields

- **WHEN** 上传、创建、轮询、下载、解析或传输异常含敏感标记，包括服务端 errorMessage、非数值 code、异常字符串、URL 解析器原文、签名链接，或上传响应顶层为 JSON 数组等非对象形态
- **THEN** 节点产生的异常及其可见异常链、日志与状态不得包含上述原文、密钥、提示词、参考图或响应正文。保留可行动的阶段、原编号和费用不确定性；非对象 JSON 给出"形态不符合预期"的受控原因

#### Scenario: Provider rejection details

- **WHEN** 服务商以 HTTP 错误返回结构化错误信息或 Retry-After
- **THEN** 限量解析，优先按已知服务错误码、状态及消息模式输出安全摘要。例如 403 insufficient_quota 明示配额不足。无法分类时保留 HTTP 状态，不推断具体账户原因。有效等待时间只作提示，不重发。禁止透传任意服务端正文或标识。

#### Scenario: Bound browser token and direct API key

- **WHEN** 重复排队、切换服务地址、清空密钥、重载仅有遮罩的工作流或使用外部 API 客户端
- **THEN** 沿用 IMG-06 的进程内存、按工作流和节点隔离与环境变量优先级。不得将无有效绑定的遮罩或旧版密文占位自动改作明文或环境密钥。相同密钥配置重复排队保持相同的输入值，不额外制造缓存失效

#### Scenario: Invalid server and local values

- **WHEN** 无效地址、非对象响应、构造、图片编码或第三方解析产生异常
- **THEN** 按阶段返回可操作的本地提示。不得回显通用异常内容、未校验的响应头或原始地址。准备失败明确已发 0，不宣称计费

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
