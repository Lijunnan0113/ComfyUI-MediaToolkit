## MODIFIED Requirements

### Requirement: IMG-06 Credential isolation

系统 SHALL 优先使用直填 Key，仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至 `APIYI_API_KEY`。鉴权凭据只能传给配置的 API 服务。节点 SHALL 明示未受控件保护的明文输入、排队请求及本机密钥记录可能包含原文。

#### Scenario: Browser-entered API key

- **WHEN** 在任意访问地址（包括经 HTTP 访问 127.0.0.1 或局域网地址，不要求安全上下文）的已加载扩展节点中填写密钥并排队
- **THEN** 画布与普通工作流只保留遮罩，执行时使用本次填写的完整密钥；前端不依赖 Web Crypto、HTTPS 或 localhost
- **AND** 首次提交的完整密钥按节点 ID 与 Base URL 记录在宿主本机。重新打开工作流或重启宿主后仅剩遮罩时，校验与执行可从该记录恢复同一密钥；同一密钥重复排队保持相同的输入值
- **AND** 仅剩遮罩且无匹配的本机记录、服务地址与记录不符或收到旧版密文占位时阻止生成，不回退到明文或环境密钥。外部客户端原有的明文 API 输入仍可用

#### Scenario: Replace a masked key by pasting

- **WHEN** 在经典或 Vue 画布上，用户向已填或重载后仅有遮罩的 Key 栏任意位置粘贴完整密钥，确认编辑并运行
- **THEN** 无需先全选或清空，以本次粘贴的完整值提交并更新本机记录。普通工作流只保存遮罩。旧值、遮罩和其他节点的输入不参与拼接
- **AND** 显式清空会删除该节点的本机记录并按 IMG-06 回退规则处理。连线值在执行时校验

#### Scenario: Endpoint changes and downloads

- **WHEN** 切换至自定义服务且密钥为空，或目标服务器返回重定向，或图片由不同域名提供
- **THEN** 自定义服务不继承环境密钥，不跟随 API 重定向，下载不发送 API 鉴权头。拒绝不合法的资源地址且不记录敏感值

### Requirement: IMG-12 Observable request accounting

系统 SHALL 按实际进入生成传输调用的原始编号计数，分别记录准备失败、已提交但结果未知、成功与失败。已发表示本地发起的生成尝试，不代表远端已接收或已扣费。已发 SHALL 由传输边界的结构化记录（编号、阶段）计算，不得由错误文本反推。

#### Scenario: Failure before and after submission

- **WHEN** 目标为 4，上传未通过，或生成 POST 已发且 HTTP 200 返回损坏图片，或请求体在进入传输前构造失败
- **THEN** 前者与后者已发为 0，中间情形该编号计入已发且注明响应解析失败和可能计费。上传、查询与下载不计入已发。上传超时只报告上传失败与未创建任务，不附带计费提示。异常类型不能替代阶段记录
- **AND** 全部失败抛出中文汇总，部分成功保留有效图片。正常结束时目标等于成功数加失败数，未发项须可识别。中断按 IMG-11 传播

#### Scenario: First request failed and later images differ in size

- **WHEN** 1 失败，2 与 3 成功且尺寸不同，3 先于 2 返回
- **THEN** 输出按 2、3 排列，以 2 为基准，仅报告 3 被调整。正文、失败和尺寸说明均使用原始编号

#### Scenario: SDK progress updates

- **WHEN** 节点在宿主执行上下文中运行，且固定 SDK 的进度注册表可用
- **THEN** 每个生成编号完成（成功或失败）时经 `comfy_execution.progress.get_progress_state()` 更新一次进度，节点 ID 为当前执行上下文的节点；中断传播后不再更新。进度实现不可用时不影响生成结果

#### Scenario: Ordered progress and mixed failures

- **WHEN** 多个线程接近同时结束，或部分编号在构造阶段失败
- **THEN** 在当前执行上下文按 1 至 N 单调更新进度。已发统计与费用提示只根据真正进入创建传输的编号计算

### Requirement: IMG-15 Safe diagnostics and credential continuity

节点 SHALL 仅用本地定义的阶段、编号、受控状态及安全提示构造运行诊断。只有协议层与传输层明确构造的受控错误文本可进入状态；通用异常（包括 `ValueError`、`RuntimeError` 子类、URL 解析器与第三方库异常）的原文一律不拼接。既有 IMG-06 凭据保护不得因参数联动、地址标准化或并发改动而降级。

#### Scenario: Untrusted error fields

- **WHEN** 上传、创建、轮询、下载、解析或传输异常含敏感标记，包括服务端 errorMessage、非数值 code、异常字符串、URL 解析器原文、签名链接，或上传响应顶层为 JSON 数组等非对象形态
- **THEN** 节点产生的异常及其可见异常链、日志与状态不得包含上述原文、密钥、提示词、参考图或响应正文。保留可行动的阶段、原编号和费用不确定性；非对象 JSON 给出"形态不符合预期"的受控原因

#### Scenario: Bound browser token and direct API key

- **WHEN** 重复排队、切换服务地址、清空密钥、重载仅有遮罩的工作流或使用外部 API 客户端
- **THEN** 沿用 IMG-06 的本机密钥记录、地址匹配与环境变量优先级。不得将无匹配记录的遮罩、旧版密文占位或错误地址自动改作明文或环境密钥。相同密钥配置重复排队保持相同的输入值，不额外制造缓存失效

#### Scenario: Invalid server and local values

- **WHEN** 无效地址、非对象响应、构造、图片编码或第三方解析产生异常
- **THEN** 按阶段返回可操作的本地提示。不得回显通用异常内容、未校验的响应头或原始地址。准备失败明确已发 0，不宣称计费
