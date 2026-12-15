## MODIFIED Requirements

### Requirement: IMG-08 Protocol-specific controls

节点 SHALL 由同一组协议能力定义驱动 Schema、画布选项、服务端校验与请求映射。所选协议和 Images 请求格式共同决定可用选项。每个呈现给用户的合法选项都能通过对应分支预检并产生规定的请求语义。前端联动 SHALL 读取固定 SDK 实际导出的节点定义结构（`nodeData.input.required.<控件 id>[1]`）并按官方 ComboWidget 的 `options.values` 结构写入比例选项。

#### Scenario: Switch protocol and restore workflow

- **WHEN** 切换协议、切换 Images 请求格式或重新加载已有工作流
- **THEN** 保留原字段 ID、类型、控件位置、连线、提示词、模型、地址及仍适用的值。联动仅影响当前节点，不写用户工作流文件，不发送生成、上传、查询或下载请求
- **AND** 新分支不能使用的比例保留用户原值并提示重新选择，禁止静默改成 auto 或其他比例后提交。外部 API 输入与画布走相同的有效值校验，非法值在上传前被拒绝

#### Scenario: Frontend binding against the real node definition

- **WHEN** 以固定 SDK `GET_NODE_INFO_V1` 的实际输出触发节点创建事件，比例控件按官方 ComboWidget 结构持有 `options.values`
- **THEN** 协议控件绑定回调，比例选项被子集化为当前分支的比例集合且当前合法值保持不变。协议子控件在主控件之后创建、或工作流重载时，联动重新应用；多实例互不影响

#### Scenario: Ratios for all five request variants

- **WHEN** 在任一分支选择 4:5，或在 GPT Image 2 选择 1:3、3:1
- **THEN** 节点通过本地预检。Gemini 写入 imageConfig，Images 通用写入 aspect_ratio，GPT Image 2 产生对应的明确像素尺寸，Chat 写入提示词约束，RunningHub 写入 aspectRatio
- **AND** 保留各分支已有的有效比例及 auto 语义。Gemini 专有极端比例不得显示在其他分支。GPT Image 2 的固定比例不能退化为 size=auto

#### Scenario: Inactive values from an existing workflow

- **WHEN** 切出 Gemini 后旧工作流仍带 google_search=true，或 Chat 仍带先前的分辨率
- **THEN** 非 Gemini 分支不显示搜索控件，不发送搜索字段，不报告搜索费用。Chat 不显示或使用分辨率。忽略非活动分支的残留值，不让这些值覆盖当前选项
- **AND** Gemini 仅在显式开启时提交搜索。Images 通用不发送 GPT 质量或审核字段。RunningHub 只读本分支画质

#### Scenario: Dynamic child replacement

- **WHEN** 切到 Images 后宿主同步替换请求格式控件，或重载后子控件对象变化
- **THEN** 无需依赖宿主提供 onWidgetAdded。当前控件能切换通用和 GPT 比例，非法旧比例在画布有可见提示，重选合法值时提示立即消失。非活动顶层控件的残留值不参与业务校验

### Requirement: IMG-09 Endpoint and reference preflight

节点 SHALL 在上传或生成之前完成连接配置、当前分支输入和整组图片的校验。地址标准化不得扩大凭据适用范围。参考图校验 SHALL 保留既有量化与数值行为，不新增规格未登记的限制。

#### Scenario: Version suffix and path prefix

- **WHEN** 基址为合法 HTTPS 根地址或带代理前缀，末尾可有斜杠，Gemini 可带 /v1beta，Images 和 Chat 可带 /v1
- **THEN** 保留代理前缀，按完整末尾路径段拼接一次版本与端点。Images 的 generations 与 edits 均适用。RunningHub 沿用根地址拼接 /openapi/v2 的规则
- **AND** 版本路径重复、已知错配版本、完整请求端点、查询串、片段或内嵌凭据在本地拒绝。不得把路径中间的 v1 字样当成版本删除

#### Scenario: Mixed tensors and invalid references

- **WHEN** 宿主列表或批次中包含 CPU 可读的有限浮点图像，包括 BF16、FP16 和 FP32，像素范围为 [0,1]
- **THEN** 保留端口、列表及批内顺序。单通道复制为 RGB，RGB 保持三通道，RGBA 取前三通道。仅为编码转换到可用的浮点类型，不修改原张量
- **AND** 非 1、3、4 通道，空端口值或空批次，非法维度、非有限、越界、非浮点或总数超过 14 时，整批零上传零生成。坏图错误指出端口及可确定的帧序号。同一端口内有效帧与空批次张量混合时，逐项校验后再展开，空批次项同样导致整批拒绝

#### Scenario: Unchanged quantization and limits

- **WHEN** 参考图像素为 0.5（或任意 [0,1] 内值）送入编码
- **THEN** 量化沿用基线行为：裁剪到 [0,1] 后乘 255 并截断为 uint8（0.5 得 127），不改为四舍五入。除既有 Gemini 组预算与参考图张数上限外，不新增单图像素数上限

#### Scenario: Nested empty list

- **WHEN** 同一参考图端口的有效帧与嵌套空列表混合
- **THEN** 明确指出端口和空项，上传与生成均为零。超过数量上限时在编码前拒绝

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
- **THEN** 普通单项失败不取消其他编号，任何编号至多尝试一次创建。RunningHub 仅查询原 taskId，等待和查询都受剩余 600 秒轮询预算约束，预算耗尽后不再发请求
- **AND** 明确终态立即停止查询。状态未知时不得宣称任务未创建或建议自动重建

#### Scenario: Stopped transport and late results

- **WHEN** 上一次检查通过后、进入传输前停止，或响应于中断后返回
- **THEN** 停止后拒绝尚未准入的调用，不登记已发。迟到的结果不再进入生成响应解析、图片解码或进度更新

### Requirement: IMG-12 Observable request accounting

系统 SHALL 按实际进入生成传输调用的原始编号计数，分别记录准备失败、已提交但结果未知、成功与失败。已发表示本地发起的生成尝试，不代表远端已接收或已扣费。已发 SHALL 由传输边界的结构化记录（编号、阶段）计算，不得由错误文本反推。

#### Scenario: Failure before and after submission

- **WHEN** 目标为 4，上传未通过，或生成 POST 已发且 HTTP 200 返回损坏图片，或请求体在进入传输前构造失败
- **THEN** 前者与后者已发为 0，中间情形该编号计入已发且注明响应解析失败和可能计费。上传、查询、下载、公钥获取不计入已发。上传超时只报告上传失败与未创建任务，不附带计费提示。异常类型不能替代阶段记录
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

### Requirement: IMG-13 Gemini final image selection

解析器 SHALL 在首个候选中先排除思考段，按原顺序确定最后一个非思考图片段，然后仅解码该终稿。支持 inlineData 与 inline_data。

#### Scenario: Damaged draft or final image

- **WHEN** 损坏草稿后有有效终稿，或有效草稿后有明确声明为图像但 data 缺失、为空、Base64 非法或内容不可解码的终稿
- **THEN** 前者返回有效终稿，后者该项失败。不得回退到草稿。保留非思考正文顺序，不让尾随文本或思考图覆盖终稿
- **AND** 无有效图片时 HTTP 200 也不能算成功。只返回文本时不给占位图

#### Scenario: Empty final object

- **WHEN** 有效图片段后出现空的 inlineData 或 inline_data 对象
- **THEN** 拒绝该项，不能将前一张草稿作为终稿

### Requirement: IMG-14 Chat and Images response separation

Chat 解析器 SHALL 支持首条回复中的结构化图片、data URI、Markdown 图片和单独成行的 HTTPS 图片 URL。Images SHALL 保持 data 首项优先读取有效非空 b64_json、无该数据时读取允许的结果图片地址的契约。资源上限 SHALL 在读取图像头部尺寸后、像素格式转换与完整像素分配之前检查。

#### Scenario: Chat content variants

- **WHEN** message.content 为字符串或数组，包含 text 文本项、image_url 字符串或含 url 的对象，或文本内有明确图片标记
- **THEN** 按原顺序提取第一张明确图片，文本项与字符串用相同规则。只将正常正文交给回复口，移除图片标记、图片数据和签名图片地址，无正文时返回空串
- **AND** 同一段文本内多种标记按文本偏移合并排序，先出现者优先。裸链接只接受整行独立且 URL 路径以已支持图片扩展名结尾的地址，查询串不参与扩展名判断。不得抓取说明句或普通网页链接。没有明确图片时失败且不发下载请求

#### Scenario: Resource checks and fallback

- **WHEN** 图片来自内联数据或结果地址
- **THEN** 下载前应用既有地址与重定向限制，下载不带服务鉴权。下载字节上限与解码像素上限分别验收：像素上限在头部尺寸读取后立即判定，超限时不得执行格式转换或分配像素。损坏的首选图片报错，不因解码失败而补发生成或抓取其他普通链接

#### Scenario: Inline image and same-line text

- **WHEN** Chat 文本包含 Markdown 包裹的图片 data URI 或其后以空格分隔的英文正文
- **THEN** 移除完整图片标记并保留正文。损坏载荷不回退，首选图片按原始顺序处理

### Requirement: IMG-15 Safe diagnostics and credential continuity

节点 SHALL 仅用本地定义的阶段、编号、受控状态及安全提示构造运行诊断。只有协议层与传输层明确构造的受控错误文本可进入状态；通用异常（包括 `ValueError`、`RuntimeError` 子类、URL 解析器与第三方库异常）的原文一律不拼接。既有 IMG-06 凭据保护不得因参数联动、地址标准化或并发改动而降级。

#### Scenario: Untrusted error fields

- **WHEN** 上传、创建、轮询、下载、解析或传输异常含敏感标记，包括服务端 errorMessage、非数值 code、异常字符串、URL 解析器原文、签名链接，或上传响应顶层为 JSON 数组等非对象形态
- **THEN** 节点产生的异常及其可见异常链、日志与状态不得包含上述原文、密钥、提示词、参考图或响应正文。保留可行动的阶段、原编号和费用不确定性；非对象 JSON 给出"形态不符合预期"的受控原因

#### Scenario: Bound browser token and direct API key

- **WHEN** 重复排队、切换服务地址、清空密钥、重载仅有遮罩的工作流或使用外部 API 客户端
- **THEN** 沿用 IMG-06 的加密、密文复用、地址绑定与环境变量优先级。不得将过期密文、遮罩或错误地址自动改作明文或环境密钥。相同配置重复排队不因新密文而强制计费

#### Scenario: Invalid server and local values

- **WHEN** 无效地址、非对象响应、构造、图片编码或第三方解析产生异常
- **THEN** 按阶段返回可操作的本地提示。不得回显通用异常内容、未校验的响应头或原始地址。准备失败明确已发 0，不宣称计费
