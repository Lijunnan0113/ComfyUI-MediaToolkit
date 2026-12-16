## MODIFIED Requirements

### Requirement: IMG-09 Endpoint and reference preflight

节点 SHALL 在上传或生成之前完成连接配置、当前分支输入和整组图片的校验。地址标准化不得扩大凭据适用范围。参考图校验 SHALL 保留既有量化与数值行为，不新增规格未登记的限制。

#### Scenario: Version suffix and path prefix

- **WHEN** 基址为合法 HTTPS 根地址或带代理前缀，末尾可有斜杠，Gemini 可带 /v1beta，Images 和 Chat 可带 /v1
- **THEN** 保留代理前缀，按完整末尾路径段拼接一次版本与端点。Images 的 generations 与 edits 均适用。RunningHub 沿用根地址拼接 /openapi/v2 的规则
- **AND** 版本路径重复、已知错配版本、完整请求端点、查询串、片段或内嵌凭据在本地拒绝。不得把路径中间的 v1 字样当成版本删除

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

- **WHEN** 宿主列表或批次中包含 CPU 可读的有限浮点图像，包括 BF16、FP16 和 FP32，像素范围为 [0,1]
- **THEN** 保留端口、列表及批内顺序。单通道复制为 RGB，RGB 保持三通道，RGBA 取前三通道。仅为编码转换到可用的浮点类型，不修改原张量
- **AND** 非 1、3、4 通道，非法维度、非有限、越界、非浮点或总数超过 14 时，整批零上传零生成。坏图错误按端口及有效帧序号指出。空端口值、空列表或 0 帧批次张量视为空项跳过；同一端口内有效帧与空批次混合时保留有效帧按序展开，不因空项拒绝

#### Scenario: Unchanged quantization and limits

- **WHEN** 参考图像素为 0.5（或任意 [0,1] 内值）送入编码
- **THEN** 量化沿用基线行为：裁剪到 [0,1] 后乘 255 并截断为 uint8（0.5 得 127），不改为四舍五入。保留 14 张参考图上限，不按单张像素数或编码字节数拒绝合法输入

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
