## MODIFIED Requirements

### Requirement: NB-04 Inspectable PSD save preparation

保存前的图层整理 SHALL 能在未打开文件、未构造编码器时验证每批的来源、去重、顺序与分组。保存服务 SHALL 保留受支持的每个媒体和图层来源。扁平图层与批次哨兵混合时，服务 SHALL 将扁平图层分配给每个输出批次，再在各批次内独立去重。保留标量、单一背景和其他节点的解包规则。

#### Scenario: Distinguish a host list from a tensor batch

- **GIVEN** 同尺寸红、蓝单帧 A、B 和不透明度 0.25、0.75 的掩码 M、N，无批次哨兵
- **WHEN** 分别传入宿主列表 `image=[A,B], mask=[M,N]` 和单个拼批张量的包装 `image=[cat(A,B)], mask=[cat(M,N)]`
- **THEN** 两者都生成一个 PSD。准备阶段及真实回读均有两层，记录顺序为图层1 蓝色 alpha 191、图层2 红色 alpha 63，RGB 及掩码逐像素对应
- **AND** 无掩码、单掩码广播及已支持的张量短掩码回退保持 NB-05。新增的多来源掩码按来源配对，各来源内逐帧对应，单张可广播。无法确定配对时写入前给出中文错误

#### Scenario: Preserve heterogeneous and named sequences

- **WHEN** 无哨兵时先后输入异尺寸单帧、多帧来源，或带有平行名称的序列
- **THEN** 帧按来源再按帧序展开，再沿用图像层逆序。每帧保留原尺寸、像素和名称，带名多帧保留编号后缀，未命名按现有图层数量续编。不得要求各来源可直接拼为同尺寸张量

#### Scenario: Preserve single-layer input and identity-based deduplication

- **WHEN** 将只有一个图层的扁平列表经宿主包装后交给保存节点
- **THEN** 保留该图层，不能将图层字典当成列表再次解包
- **WHEN** 同一保存单元中两层具有相同的非空 UID，另一层具有不同 UID 但像素相同
- **THEN** 重复 UID 只保留第一次出现的层，不同 UID 的层仍保留。无 UID 时保持基线的对象身份与字段比较规则

#### Scenario: Preserve multi-source merge and ordering

- **GIVEN** F 为一个扁平图层，S 为含两批图层 B0、B1 的哨兵，各 UID 不同
- **WHEN** 以 `[[F],S]`、`[[[F],S]]`、`[[F,S]]` 三种包装分别传给保存节点，再交换来源顺序验证
- **THEN** 每次均输出两份 PSD。两批在去重前按来源顺序分别含 F、B0 和 F、B1，交换时相应换序。按原规则分组和编码，逐文件核对层名、像素、坐标和 UI 顺序。单份文件内去重，不跨批次去重
- **AND** 多来源中扁平来源各自按最小 x/y 平移，原有整数层序加 `item_idx * 10000`。缺省层序沿用原有分支条件。哨兵坐标不随扁平层平移，输入字典不被改写

#### Scenario: Isolate common layers and deduplicate within each file

- **GIVEN** 扁平来源依次含 Logo、水印，哨兵的两批分别含产品 A、产品 B，四层 UID 各不相同
- **WHEN** 在第一批产品层后追加一个与公共 Logo 同 UID 但像素不同的图层，再以扁平来源在前、哨兵在后的顺序准备并保存
- **THEN** 只生成两份 PSD，各含一个公共 Logo、一个水印和各自的产品层。第一批保留先出现的公共 Logo，第二批仍保留该 Logo。两个文件均无另一批的产品层，公共层不单独生成文件
- **AND** 准备阶段对一批公共层副本的坐标调整不改变另一批或调用方的图层字典。共享图像与掩码保持 NB-05 的只读输入语义
- **WHEN** 仅传入这两个扁平图层
- **THEN** 生成一份含 Logo 和水印的 PSD

#### Scenario: Bound media assignment before writing

- **WHEN** 多个哨兵批次数不同，或哨兵同时收到新增的多个媒体来源
- **THEN** 哨兵按索引对齐，输出批次数取最大值，缺席的哨兵不贡献层。新多来源媒体可按一份广播或每批一份分配。已有单张量、单个普通图像序列、单元素包装中的单个多帧张量及单个带名序列沿用现有切片与回退
- **AND** 新组合有无法分配的来源时，在创建目录、编码和写入前以中文 ValueError 指明端口、来源数和目标批数，不产生部分产物。其他编码或写入失败仍按 NB-05 处理

#### Scenario: Preserve single-source host wrappers without multi-source transforms

- **GIVEN** 单个扁平来源 `rows=[L2,L1]`（坐标非零、带 `batch_index`、无 `layer_order`）与单个批次哨兵 `S={key:[rows]}`，另有独立原点图像
- **WHEN** 分别以 `[rows]`、`[[rows]]`、`[S]`、`[[S]]` 交给保存节点
- **THEN** 四种输入都保留原始画布尺寸、图层坐标、缺省字段、文件命名与编码前层顺序，真实回读均先 L2 后 L1 再原点图像；输入字典不变
- **AND** 只有有效载荷确有多个图层来源时才应用扁平来源平移与 `item_idx * 10000` 层序偏移；`[[F],S]`、`[[[F],S]]`、`[[F,S]]` 及交换顺序仍按公共层广播规则处理，不递归拍平更多包装

#### Scenario: Distinguish an ordinary single image sequence from independent sources

- **GIVEN** 红、蓝两张单帧图 A、B 与由 0.25、0.75 组成的单个掩码张量 M
- **WHEN** 分别向保存节点传入单个普通序列 `image=[[A,B]]` 和两个独立来源 `image=[A,B]`，并各自配 3 个目标批次
- **THEN** 普通序列按目标索引取图，三份 PSD 依次为红 alpha 63、蓝 alpha 191、红 alpha 63，第三批回退首项；两个独立来源与 3 个批次无法配对时在写入前以中文 ValueError 指出图像端口、来源数和批次数，不创建目录
- **AND** 普通序列的目标批次数少于序列项数时同样在写入前拒绝，不沿用旧实现截掉后续图像的静默结果；单张量、带名序列、无哨兵多帧命名、短掩码回退及多来源逐批分配规则不变

#### Scenario: Preserve single-element multi-frame sequence slicing in sentinel batches

- **GIVEN** 一个含红、蓝两帧的多帧张量 X 与对应 0.25、0.75 掩码
- **WHEN** 在批次哨兵路径分别传入 `[X]`、`[[X]]`、`[NamedImageList([X])]` 并按三个输出批次保存
- **THEN** 三个文件依次只有一张图像层，alpha 分别为 63、191、63；前两批按帧切分，第三批回退首帧
- **AND** 无哨兵时带名序列仍保留 `.names` 与多帧名称后缀

#### Scenario: Validate every output batch before creating files

- **WHEN** 批次哨兵有多个输出批次，且新增多来源媒体在任一批出现空掩码、空图像帧、图像与掩码空间尺寸不一致，或单个掩码广播到异尺寸图像来源而无法兼容
- **THEN** 在创建输出目录、调用编码器和写入任何文件前抛出中文 ValueError，指明端口与批次或来源定位；不产生输出目录、编码器调用或部分文件
- **AND** 单张图像来源只有一帧却配有多张掩码且无法确定配对时，同样在写入前报错，不静默忽略多余掩码；哨兵按批次逐一分配图像的既有合法形式保持可用
- **AND** 真实编码、磁盘写入或预览失败仍保留 NB-05 的部分产物与异常传播行为，不以写盘后删除补救

#### Scenario: Reject unassigned common layers without target batches

- **GIVEN** 扁平公共图层与批次哨兵混合，哨兵的目标批次列表为 `[]`，无论来源顺序如何
- **WHEN** 调用保存
- **THEN** 在创建目录与写入前抛出提及图层端口的中文 ValueError，不静默丢弃公共层
- **AND** `[[], []]` 表示两个可接收公共层的目标批次；其他哨兵存在有效目标批次时仍按最大批次数广播公共层

#### Scenario: Reject unrecognized nested layer sources

- **WHEN** 混合图层来源中含有无法识别的嵌套图层来源，或扁平来源、混合列表、单哨兵及多哨兵批次中含有非法图层项，包括任意路径中 `image` 不是张量的图层
- **THEN** 在去重、创建目录、计数、编码和写入前抛出中文 ValueError，指出图层端口、来源或批次及项位置，不静默跳过或无条件递归拍平；既有的单层包装、多扁平来源与哨兵包装继续有效
- **AND** 保持 NB-05 既有真实编码异常：`opacity`、非法 `mask`、`bfloat16`、`requires_grad` 等输入仍由原编码阶段传播，不统一捕获或提前改写；共享 `is_layer_dict` 与其他节点语义不变

#### Scenario: Prepare image-mask pairing and batch order without writing

- **GIVEN** 同尺寸红、蓝两帧 RGB 张量与 0.25、0.75 掩码，以及带 `batch_index`/`layer_order` 的 A、B、C、D 图层
- **WHEN** 执行保存准备而不打开文件或构造编码器
- **THEN** 图像派生图层按逆序帧与翻转后的对应掩码配对并保留名称与索引回退；层序与批次分组按 `layer_sort_key`（优先 `layer_order`，否则名称中第一段数字，否则为 0）升序准备编码，按 `batch_index` 升序分组，无 `batch_index` 的层保持输入顺序，结果可在写入前检查

#### Scenario: Keep ascending layer order ready for encoding

- **GIVEN** 单批次与多批次中各含层序不同的图层 A(`layer_order=20`)、B(`layer_order=10`)
- **WHEN** 执行保存准备与层序规划，不构造编码器
- **THEN** 批次内待编码顺序按排序键升序为 B 在 A 前，多批次按 `batch_index` 升序；准备阶段不编码、不反转原始图层；编码后的子层反转发生在编码构建阶段
