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
- **THEN** 量化沿用基线行为：裁剪到 [0,1] 后乘 255 并截断为 uint8（0.5 得 127），不改为四舍五入。除既有 Gemini 组预算与参考图张数上限外，不新增单图像素数上限

#### Scenario: Nested empty list

- **WHEN** 同一参考图端口的有效帧与嵌套空列表混合
- **THEN** 空列表项跳过，有效帧按原顺序保留并用于上传与生成；超过数量上限时在编码前拒绝
