## ADDED Requirements

### Requirement: NB-01 Package dependency checks

离线检查 SHALL 识别核心模块显式依赖本包节点或注册入口，以及节点直接执行其他节点的情况。检查范围为本包运行代码，不限制测试调用。

#### Scenario: Detect reverse imports and direct calls

- **WHEN** 在隔离的源码样例中分别加入核心模块对本包节点、`extension` 的导入，以及一个节点通过类名或导入别名直接调用另一节点的 `execute`
- **THEN** 每项违规均被定位到源文件、行号及目标，包内相对导入与函数内导入同样生效

#### Scenario: Allow legitimate host adapters

- **WHEN** 扫描注册入口导入节点、核心模块声明 SDK 自定义类型、服务访问宿主路径、两个节点调用同一普通函数和普通对象的同名 `execute` 方法
- **THEN** 上述行为不产生依赖违规

### Requirement: NB-02 Stable workflow surface

本轮结构调整 SHALL 保持现有工作流可观察接口、执行方式和生成文档一致。

#### Scenario: Compare the registered package with the baseline

- **WHEN** 在相同固定 SDK 环境中对照基线和重构后的节点注册、Schema 与导出结果
- **THEN** 59 个 ID 唯一且集合不变，58 条迁移映射、两份旧来源冻结契约保持不变
- **AND** 输入输出顺序、类型、动态字段、默认值、可选性、列表标志、隐藏值、输出根及缓存行为不变，生成帮助、Schema 清单与迁移映射文档逐字节一致

#### Scenario: Register and build layers without optional PSD libraries

- **WHEN** 屏蔽 `psd_tools` 和 `pytoshop` 后导入节点包，用有效图像构建图层并尝试写出 PSD
- **THEN** 全部节点仍能注册，图层构建成功，缺少写入库时保存明确失败，不返回成功产物或自动安装依赖

### Requirement: NB-03 Independently testable PSD layer construction

图层构建 SHALL 能直接接收来源数据、掩码与布局设置并返回既有图层协议。相同输入经节点处理后 SHALL 得到等价结果，构建过程不查询输出目录、不写文件、不调用保存节点。

#### Scenario: Preserve positive and negative spacing

- **GIVEN** 两个单帧 RGB 张量 A、B 按普通列表传入，宽高分别为 3×4、5×2，所有单元合成、向下、关闭匹配上一层大小，间隔颜色为红色
- **WHEN** 间距为 2
- **THEN** 两个图层的 y 坐标为 0 和 6，中间恰有一层位于 y=4、高度为 2 的红色间隔层，无 `batch_index`
- **WHEN** 间距改为 -1
- **THEN** 第二个图层从 y=3 开始，无间隔层

#### Scenario: Preserve the distinction between named and plain sources

- **GIVEN** 同样尺寸的 A、B，所有单元合成、向下、间距为 0，开启匹配上一层大小
- **WHEN** 分别传入普通列表和由「多图串联输入」生成的带名称序列「甲」「乙」
- **THEN** 普通列表的第二层保持 5×2，带名称序列的第二层为 3×1，两者第二层均从 y=4 开始
- **AND** 带名称序列保留「甲」「乙」的顺序。此处比较当前分支行为，不统一两条缩放路径

#### Scenario: Preserve grouping and mask correspondence

- **GIVEN** 单个 RGB 张量包含宽 3、高 4 的黑白两帧，掩码分别为全 0.25 与全 0.75，向下排列、间距为 0
- **WHEN** 分别使用「所有单元合成」「批次展开为图层」「单个单元合成」
- **THEN** 前两种返回扁平列表，第三种返回含两个批次的哨兵字典。黑帧对应 0.25，白帧对应 0.75。名称、透明度、分组键的存在性及取值与基线相同
- **AND** 追加多来源多批次、掩码数量不足及叠加、向左、向右、向上的对照样本，保持现有缩放、索引回退与坐标规则

### Requirement: NB-04 Inspectable PSD save preparation

保存前的图层整理 SHALL 能在未打开文件、未构造编码器时验证每批的来源、去重、顺序与分组。宿主列表和张量批次的处理保持基线。

#### Scenario: Distinguish a host list from a tensor batch

- **GIVEN** 两张同尺寸且像素可区分的单帧图 A、B，使用模拟写入记录保存输入
- **WHEN** 分别向保存节点的图像端口传入 `[A, B]` 和 `[torch.cat([A, B], dim=0)]`
- **THEN** 第一种仅将 A 交给写入阶段，第二种保留两个批次元素。前者为已登记的冻结缺陷，改变该行为须独立修复

#### Scenario: Preserve single-layer input and identity-based deduplication

- **WHEN** 将只有一个图层的扁平列表经宿主包装后交给保存节点
- **THEN** 保留该图层，不能将图层字典当成列表再次解包
- **WHEN** 同一保存单元中两层具有相同的非空 UID，另一层具有不同 UID 但像素相同
- **THEN** 重复 UID 只保留第一次出现的层，不同 UID 的层仍保留。无 UID 时保持基线的对象身份与字段比较规则

### Requirement: NB-05 Observable PSD save effects

保存服务 SHALL 按现有路径契约产生文件，节点按实际产物返回 UI 信息。纯准备阶段和实际写入阶段分别验收。

#### Scenario: Observe default files and UI order

- **WHEN** 输出路径留空，向临时宿主输出目录保存一个有效图层
- **THEN** 生成一份可读 PSD 和一份 PNG 预览，UI 的 `images` 依次为 PNG、PSD，文件名与实际产物一致

#### Scenario: Read grouped layers back from a real file

- **GIVEN** 单个张量包含宽 3、高 4 的黑白两帧，无掩码、无背景，选择所有单元合成、向下、间距为 0
- **WHEN** 将构建结果交给保存节点，使用 `psd-tools` 按文件记录顺序回读写出的 PSD
- **THEN** 画布宽 3、高 8，依次为「批次 1」「批次 2」两组，每组各一层，边界框分别为 `(0,0,3,4)` 和 `(0,4,3,8)`。比较显示名称时忽略末尾的空字符

#### Scenario: Save two batches without rendering previews

- **WHEN** 指定空的自定义目录，保存含两个有效批次的哨兵字典
- **THEN** 按批次顺序调用写入两次，前缀分别追加 `_1`、`_2`，UI 只含对应的两份 PSD
- **AND** PNG 渲染与写入次数均为零，宿主默认输出目录无新增文件

#### Scenario: Detect invalid targets before writing

- **WHEN** 用已存在的普通文件作为自定义目录
- **THEN** 报告中文路径错误，编码与写入次数均为零，不回退到宿主输出目录

### Requirement: NB-06 API image generation as a control

本轮包内重构 SHALL 保持 API 图像生成的宿主适配、批次服务及其交界处的行为。沿用 api-image-generation 规格，用模拟传输和隔离的凭据记录作回归对照。

#### Scenario: Preserve results across the batch boundary

- **WHEN** 四个编号按 4、2、3、1 的顺序完成，其中 3 失败，其他编号返回不同尺寸的图像和正文
- **THEN** 节点按 1、2、4 输出原尺寸图像及对应正文，状态指出 3 失败，节点封装结果时不补发请求

#### Scenario: Preserve request counts under progress callbacks

- **WHEN** 目标为 5、并发为 2，两个创建请求均已发出，一个返回 429，另一个成功，且拒绝已在第一次进度回调返回前被处理
- **THEN** 模拟传输只记录两次创建，保留一张成功图，状态报告已发 2、成功 1、失败 1、未提交 3

#### Scenario: Reject stale credentials before external effects

- **WHEN** 切换服务地址后，节点收到绑定旧地址的遮罩或待重填标记
- **THEN** 不向新地址发送上传或生成请求，不覆盖原凭据记录，不使用环境密钥替代
