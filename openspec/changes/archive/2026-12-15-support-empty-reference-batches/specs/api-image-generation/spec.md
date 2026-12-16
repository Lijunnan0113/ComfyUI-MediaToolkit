## MODIFIED Requirements

### Requirement: IMG-02 Complete ordered references

节点 SHALL 将本次所有参考图组成同一组，按端口数字、列表次序和张量批内次序稳定展开，保留重复图和各图比例。合计上限 14。输出尺寸设置 SHALL NOT 用于裁切、拼接或强制统一输入尺寸。

#### Scenario: Model and two products

- **WHEN** 图 1 是人模，图 2 是上衣，图 3 是裤子，原比例分别为 2:3、1:1、3:4，选择 4 张 4:5 成图
- **THEN** 每个协议均只创建 4 个生成任务，每个任务都含人模、上衣、裤子及相同提示词和配置
- **AND** 解码请求或回查上传映射能验证三图内容、次序和各自比例。只把张数改为 1 时仍完整传入三图

#### Scenario: Batches and host lists

- **WHEN** 端口 1 输入一个张量，端口 2 输入两帧 IMAGE 批次或包含两张图的宿主列表，选择 4 张
- **THEN** 一次宿主调度只执行一个生成批次，四个请求各含三图。不得丢弃后帧、按列表逐项收费或做笛卡尔积
- **AND** 按数字排列 image_2 与 image_10，空闲插口跳过。已连接的坏图、超过上限和多值标量均在本地报错；已连接端口收到空端口值、空列表或 0 帧批次张量时视为该端口无参考图并跳过

### Requirement: IMG-09 Endpoint and reference preflight

节点 SHALL 在上传或生成之前完成连接配置、当前分支输入和整组图片的校验。地址标准化不得扩大凭据适用范围。参考图校验 SHALL 保留既有量化与数值行为，不新增规格未登记的限制。

#### Scenario: Version suffix and path prefix

- **WHEN** 基址为合法 HTTPS 根地址或带代理前缀，末尾可有斜杠，Gemini 可带 /v1beta，Images 和 Chat 可带 /v1
- **THEN** 保留代理前缀，按完整末尾路径段拼接一次版本与端点。Images 的 generations 与 edits 均适用。RunningHub 沿用根地址拼接 /openapi/v2 的规则
- **AND** 版本路径重复、已知错配版本、完整请求端点、查询串、片段或内嵌凭据在本地拒绝。不得把路径中间的 v1 字样当成版本删除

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
