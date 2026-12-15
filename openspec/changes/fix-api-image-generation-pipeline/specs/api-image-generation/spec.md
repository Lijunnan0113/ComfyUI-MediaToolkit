## ADDED Requirements

### Requirement: IMG-08 Protocol-specific controls

节点 SHALL 由同一组协议能力定义驱动 Schema、画布选项、服务端校验与请求映射。所选协议和 Images 请求格式共同决定可用选项。每个呈现给用户的合法选项都能通过对应分支预检并产生规定的请求语义。

#### Scenario: Switch protocol and restore workflow

- **WHEN** 切换协议、切换 Images 请求格式或重新加载已有工作流
- **THEN** 保留原字段 ID、类型、控件位置、连线、提示词、模型、地址及仍适用的值。联动仅影响当前节点，不写用户工作流文件，不发送生成、上传、查询或下载请求
- **AND** 新分支不能使用的比例须提示用户重新选择，禁止静默改成 auto 或其他比例后提交。外部 API 输入与画布走相同的有效值校验，非法值在上传前被拒绝

#### Scenario: Ratios for all five request variants

- **WHEN** 在任一分支选择 4:5，或在 GPT Image 2 选择 1:3、3:1
- **THEN** 节点通过本地预检。Gemini 写入 imageConfig，Images 通用写入 aspect_ratio，GPT Image 2 产生对应的明确像素尺寸，Chat 写入提示词约束，RunningHub 写入 aspectRatio
- **AND** 保留各分支已有的有效比例及 auto 语义。Gemini 专有极端比例不得显示在其他分支。GPT Image 2 的固定比例不能退化为 size=auto

#### Scenario: Inactive values from an existing workflow

- **WHEN** 切出 Gemini 后旧工作流仍带 google_search=true，或 Chat 仍带先前的分辨率
- **THEN** 非 Gemini 分支不显示搜索控件，不发送搜索字段，不报告搜索费用。Chat 不显示或使用分辨率。忽略非活动分支的残留值，不让这些值覆盖当前选项
- **AND** Gemini 仅在显式开启时提交搜索。Images 通用不发送 GPT 质量或审核字段。RunningHub 只读本分支画质

### Requirement: IMG-09 Endpoint and reference preflight

节点 SHALL 在上传或生成之前完成连接配置、当前分支输入和整组图片的校验。地址标准化不得扩大凭据适用范围。

#### Scenario: Version suffix and path prefix

- **WHEN** 基址为合法 HTTPS 根地址或带代理前缀，末尾可有斜杠，Gemini 可带 /v1beta，Images 和 Chat 可带 /v1
- **THEN** 保留代理前缀，按完整末尾路径段拼接一次版本与端点。Images 的 generations 与 edits 均适用。RunningHub 沿用根地址拼接 /openapi/v2 的规则
- **AND** 版本路径重复、已知错配版本、完整请求端点、查询串、片段或内嵌凭据在本地拒绝。不得把路径中间的 v1 字样当成版本删除

#### Scenario: Mixed tensors and invalid references

- **WHEN** 宿主列表或批次中包含 CPU 可读的有限浮点图像，包括 BF16、FP16 和 FP32，像素范围为 [0,1]
- **THEN** 保留端口、列表及批内顺序。单通道复制为 RGB，RGB 保持三通道，RGBA 取前三通道。仅为编码转换到可用的浮点类型，不修改原张量
- **AND** 非 1、3、4 通道，空端口值或空批次，非法维度、非有限、越界、非浮点或总数超过 14 时，整批零上传零生成。坏图错误指出端口及可确定的帧序号

### Requirement: IMG-10 Shared preparation before submission

系统 SHALL 将一次节点执行中的参考图作为有序的同一组素材。每个展开位置只执行一轮素材准备，供本批所有生成复用。重复接入的合法图片保留其各自位置。

#### Scenario: RunningHub uploads before fan-out

- **WHEN** RunningHub 收到 M 张参考图并要求 N 张成图，全部准备成功
- **THEN** 共上传 M 次，所有上传成功后才允许第一次任务创建。每个任务携带同一组按输入顺序排列的 M 个有效地址。M 为零时走文生图，不上传也不填充虚假引用
- **AND** 任一次上传或返回地址校验失败时，停止新增上传，处理已在途操作，创建、查询、下载数均为零。不得降级成文生图、跳图或自动重传

#### Scenario: Immutable media across concurrent requests

- **WHEN** Gemini、Images 或 Chat 使用相同参考图生成多张
- **THEN** 各位置的最终图片编码在并发提交前完成。每份请求包含相同有序素材且可独立读取，不能共享可被耗尽的文件流。Gemini 既有单图压缩及组预算仍在提交前生效

### Requirement: IMG-11 Interrupt and deadline handling

系统 SHALL 在准备、提交、等待响应、查询及下载阶段响应宿主中断。一次宿主中断适用于整个批次，优先于部分成功及普通错误。

#### Scenario: One-shot host interruption

- **WHEN** 模拟宿主仅一次抛出 InterruptProcessingException，或有网络响应被屏障扣住时检测到中断
- **THEN** 立即禁止该批次开始任何新网络操作，停止本地等待并向宿主传播中断。无需释放远端响应屏障即可观察到节点退出。不得将中断计为单图失败或返回已有部分结果
- **AND** 取消可取消操作并清理本地资源。迟到的响应不得启动后续查询、下载、补发或写入下一批。不得承诺远端撤销或免计费

#### Scenario: Independent request and polling deadlines

- **WHEN** 单项请求超时、服务端限流、创建结果未知或查询耗尽预算
- **THEN** 普通单项失败不取消其他编号，任何编号至多尝试一次创建。RunningHub 仅查询原 taskId，等待和查询都受剩余 600 秒轮询预算约束，预算耗尽后不再发请求
- **AND** 明确终态立即停止查询。状态未知时不得宣称任务未创建或建议自动重建

### Requirement: IMG-12 Observable request accounting

系统 SHALL 按实际进入生成传输调用的原始编号计数，分别记录准备失败、已提交但结果未知、成功与失败。已发表示本地发起的生成尝试，不代表远端已接收或已扣费。

#### Scenario: Failure before and after submission

- **WHEN** 目标为 4，上传未通过，或生成 POST 已发且 HTTP 200 返回损坏图片
- **THEN** 前者已发为 0，后者该编号计入已发且注明响应解析失败和可能计费。上传、查询、下载、公钥获取不计入已发。异常类型不能替代阶段记录
- **AND** 全部失败抛出中文汇总，部分成功保留有效图片。正常结束时目标等于成功数加失败数，未发项须可识别。中断按 IMG-11 传播

#### Scenario: First request failed and later images differ in size

- **WHEN** 1 失败，2 与 3 成功且尺寸不同，3 先于 2 返回
- **THEN** 输出按 2、3 排列，以 2 为基准，仅报告 3 被调整。正文、失败和尺寸说明均使用原始编号。每个生成编号完成时更新一次进度，成功和失败均计入，查询次数不影响进度

### Requirement: IMG-13 Gemini final image selection

解析器 SHALL 在首个候选中先排除思考段，按原顺序确定最后一个非思考图片段，然后仅解码该终稿。支持 inlineData 与 inline_data。

#### Scenario: Damaged draft or final image

- **WHEN** 损坏草稿后有有效终稿，或有效草稿后有明确声明为图像但 data 缺失、为空、Base64 非法或内容不可解码的终稿
- **THEN** 前者返回有效终稿，后者该项失败。不得回退到草稿。保留非思考正文顺序，不让尾随文本或思考图覆盖终稿
- **AND** 无有效图片时 HTTP 200 也不能算成功。只返回文本时不给占位图

### Requirement: IMG-14 Chat and Images response separation

Chat 解析器 SHALL 支持首条回复中的结构化图片、data URI、Markdown 图片和单独成行的 HTTPS 图片 URL。Images SHALL 保持 data 首项优先读取有效非空 b64_json、无该数据时读取允许的结果图片地址的契约。

#### Scenario: Chat content variants

- **WHEN** message.content 为字符串或数组，包含 text 文本项、image_url 字符串或含 url 的对象，或文本内有明确图片标记
- **THEN** 按原顺序提取第一张明确图片，文本项与字符串用相同规则。只将正常正文交给回复口，移除图片标记、图片数据和签名图片地址，无正文时返回空串
- **AND** 裸链接只接受整行独立且路径以已支持图片扩展名结尾的地址。不得抓取说明句或普通网页链接。没有明确图片时失败且不发下载请求

#### Scenario: Resource checks and fallback

- **WHEN** 图片来自内联数据或结果地址
- **THEN** 下载前应用既有地址与重定向限制，下载不带服务鉴权。校验实际图像内容和资源上限。损坏的首选图片报错，不因解码失败而补发生成或抓取其他普通链接

### Requirement: IMG-15 Safe diagnostics and credential continuity

节点 SHALL 仅用本地定义的阶段、编号、受控状态及安全提示构造运行诊断。既有 IMG-06 凭据保护不得因参数联动、地址标准化或并发改动而降级。

#### Scenario: Untrusted error fields

- **WHEN** 上传、创建、轮询、下载、解析或传输异常含敏感标记，包括服务端 errorMessage、非数值 code、异常字符串或签名链接
- **THEN** 节点产生的异常及其可见异常链、日志与状态不得包含上述原文、密钥、提示词、参考图或响应正文。保留可行动的阶段、原编号和费用不确定性

#### Scenario: Bound browser token and direct API key

- **WHEN** 重复排队、切换服务地址、清空密钥、重载仅有遮罩的工作流或使用外部 API 客户端
- **THEN** 沿用 IMG-06 的加密、密文复用、地址绑定与环境变量优先级。不得将过期密文、遮罩或错误地址自动改作明文或环境密钥。相同配置重复排队不因新密文而强制计费
