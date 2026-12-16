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
- **THEN** 工作线程确认创建拒绝即关闭新编号准入，与下一编号准入互斥。无须等协调线程消费该事件，已准入项继续至完成。限流不等待，不重发。仅依据创建阶段状态码判断，上传、查询、下载不触发此策略
- **AND** 5xx、SSL、短读、无图及解码失败仍按单项失败处理，正常补位

#### Scenario: Rejection queued during a progress update

- **WHEN** 目标 5、并发 2，协调线程处理首项成功进度期间，另一项的创建拒绝已进入完成队列
- **THEN** 不启动编号 3，已发 2、成功 1、失败 1、未提交 3。由协调线程按 1～5 更新进度，拒绝不影响已准入项的查询与下载

### Requirement: IMG-06 Credential isolation

系统 SHALL 优先使用直填 Key，仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至 `APIYI_API_KEY`。鉴权凭据只能传给配置的 API 服务。节点 SHALL 明示未受控件保护的明文输入、排队请求及本机记录可能包含原文；宿主进程 SHALL 按节点 ID 与 Base URL 将直填密钥登记在节点目录本机记录 `api_key_store.json`（权限 0600，已加入 `.gitignore`），参照 ComfyUI-relayapi 的节点设置持久化。画布、普通工作流及队列内嵌工作流只保留遮罩、待重填标记或空值；编辑期间明文不得进入控件序列化值或工作流快照。

#### Scenario: Browser-entered API key

- **WHEN** 在任意访问地址（包括经 HTTP 访问 127.0.0.1 或局域网地址，不要求安全上下文）的已加载扩展节点中填写密钥并排队
- **THEN** 画布与普通工作流只保留遮罩、待重填标记或空值，执行时使用本次填写的完整密钥；前端不依赖 Web Crypto、HTTPS 或 localhost。编辑期间明文只存在于输入元素与内存态，不写入控件值与工作流序列化快照
- **AND** 首次提交的完整密钥按节点 ID 与 Base URL 写入本机记录；重新打开工作流或重启宿主进程后仅剩遮罩时，执行仅在节点 ID 与 Base URL 精确匹配时才可恢复同一密钥。带可见字符的遮罩还须长度及非圆点字符与记录密钥一致，全圆点旧遮罩沿用不校验长度的兼容规则；地址变化、遮罩不匹配或无记录时要求重填，不向新地址发送旧密钥。同一密钥重复排队保持相同的输入值
- **AND** 排队校验不拒绝仅遮罩字面量；执行阶段仅剩遮罩且无匹配记录或收到旧版密文占位时阻止生成，不回退到明文或环境密钥。外部客户端原有的明文 API 输入仍可用

#### Scenario: Replace a masked key by pasting

- **WHEN** 在经典或 Vue 画布上，用户向已填或重载后仅有遮罩的 Key 栏任意位置粘贴完整密钥，确认编辑并运行
- **THEN** 无需先全选或清空，以本次粘贴的完整值提交并更新该节点的本机记录。普通工作流只保存遮罩。旧值、遮罩和其他节点的输入不参与拼接
- **AND** 显式清空会删除该节点的本机记录并按 IMG-06 回退规则处理。连线值在执行时校验

#### Scenario: Endpoint changes and downloads

- **WHEN** 切换至自定义服务且密钥为空，或目标服务器返回重定向，或图片由不同域名提供
- **THEN** 自定义服务不继承环境密钥，不跟随 API 重定向，下载不发送 API 鉴权头。拒绝不合法的资源地址且不记录敏感值

### Requirement: IMG-17 Address-bound credentials and widget lifetime

节点 SHALL 在同一画布内保护已填写的密钥，地址变化与用户主动清空具有独立语义。前端绑定随节点实例释放。本要求补充 IMG-06 和 IMG-15。

#### Scenario: Destination changes before execution

- **WHEN** 已为地址 A 填写密钥，用户通过控件切换到 B，或排队时连线给出的实际目的地与绑定地址不一致
- **THEN** 旧密钥不得作为 B 的提交值或本机记录。若用户尚未显式提供匹配的新密钥，阻止该次上传和生成，提示重新填写，不因自动清空而静默使用环境密钥
- **AND** 正常重载同一地址、仅首尾空白或末尾斜杠变化，仍按 IMG-06 验证。显式清空及显式配对的外部 API 输入保留已有规则

#### Scenario: Node removal and widget replacement

- **WHEN** 节点在延时初始化期间、控件重建后或工作流切换时被删除，或同一节点被撤销删除后重新挂载
- **THEN** 已删除实例不再持有活动监听、计时器、DOM 绑定或旧明文引用，迟到回调不能恢复旧绑定。每个活动实例的输入与粘贴仅处理一次，其他实例及原宿主回调不受影响

#### Scenario: Superseded editor and attached callbacks

- **WHEN** 在 A 打开空栏编辑，切换至 B 后才确认，或相同控件经删除撤销、重建、重新配置或切换地址后收到旧回调
- **THEN** 过期编辑或回调不得把 A 的值绑定到 B、覆盖新值或解除待重填状态。旧序列化回调不得获取新挂载中的明文。当前绑定仍可正常填写

#### Scenario: Save and reload while a new key is required

- **WHEN** 地址切换使凭据失效，用户未重填即保存工作流，随后重新打开或撤销删除，即使目标是有环境密钥的默认地址
- **THEN** 原密钥控件保存不含凭据的待重填标记，重载后仍为零上传、零创建、不删除或覆盖已有记录。取消编辑、失焦和控件重建不解除该状态
- **AND** 显式重填可继续执行，主动清空或旧工作流的普通空值按 IMG-06 处理。不得添加明文工作流字段或改变控件位置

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
