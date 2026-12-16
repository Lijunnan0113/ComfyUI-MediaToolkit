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
