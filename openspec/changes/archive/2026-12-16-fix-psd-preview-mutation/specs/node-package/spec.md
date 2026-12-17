## MODIFIED Requirements

### Requirement: NB-05 Observable PSD save effects

保存服务 SHALL 按下述路径契约产生文件，节点按实际产物返回 UI 信息。预览 SHALL 只读调用方提供的图像、背景及掩码，包括与这些输入共享存储的视图。纯准备阶段和实际写入阶段分别验收。场景中标注为冻结缺陷的副作用仅用于保持已登记缺陷的兼容行为，不是永久产品目标；修复须经独立缺陷规格变更并更新对应回归。

#### Scenario: Observe default files and UI order

- **WHEN** 输出路径留空，向临时宿主输出目录保存一个有效图层
- **THEN** 生成一份可读 PSD 和一份 PNG 预览，UI 的 `images` 依次为 PNG、PSD，文件名与实际产物一致

#### Scenario: Default directory writes preview per batch

- **WHEN** 输出路径留空，保存含两个有效批次的哨兵字典
- **THEN** 按批次顺序为每批写出 PNG 预览与 PSD，UI `images` 按批次依次为 PNG、PSD（两批共四条）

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

#### Scenario: Preserve background adaptation call order

- **GIVEN** 背景配置包含图像且适应模式为「图层适应背景(居中)」
- **WHEN** 保存有效图层
- **THEN** 画布边界函数按既定顺序调用两次：第一次就地改写图层位置/尺寸适配背景，第二次取最终画布边界；画布尺寸等于背景尺寸，输出与基线一致

#### Scenario: Preserve encoding call order and first exception propagation

- **GIVEN** 单批次与多批次各含层序不同的异常图层：A(`layer_order=20`, `opacity=300`) 与 B(`layer_order=10`, `mask="bad"`)，或 A(`layer_order=20`, bfloat16 图像) 与 B(`layer_order=10`, `requires_grad=True` 图像)
- **WHEN** 通过真实保存节点或记录调用顺序与首个失败位置的可控编码替身执行保存
- **THEN** 每批按 `layer_sort_key` 升序调用 `build_nested_image`（先 B 后 A），随后反转已编码的子层；单批次与多批次复用同一编码顺序逻辑；可控替身记录到升序调用并在首个失败处停止
- **AND** 首个向上传播的异常来自先编码的 B：分别保持 `AttributeError` 与 `RuntimeError`，不吞掉异常、不统一异常类型、不引入额外参数处理策略
- **AND** 正常图层的最终 PSD 回读层序、分组、画布与 UI 顺序保持基线

#### Scenario: Pair images and masks in written PSD layers

- **GIVEN** 同尺寸两帧 RGB 张量（第一帧纯红、第二帧纯蓝）与两张掩码（全 0.25、全 0.75），以宿主列表包装形态调用保存节点并写入临时目录
- **WHEN** 使用 psd-tools 按文件记录顺序回读生成的 PSD
- **THEN** 图层依次为「图层1」RGBA `(0, 0, 255, 191)`、「图层2」RGBA `(255, 0, 0, 63)`，名称、顺序、RGB 像素与透明度一致
- **AND** 非均匀掩码逐像素对应各自帧；单张掩码广播到所有帧；掩码批次数量不足时按翻转后的第 0 项回退（已登记冻结缺陷的旧行为保留，修复须经独立缺陷规格变更并更新此场景）

#### Scenario: Preserve batch group ordering in written PSD layers

- **GIVEN** 图层 A(`batch_index=0`, `layer_order=20`)、B(`0`, 10)、C(`1`, 30)、D(`1`, 5)，按 A、B、C、D 输入
- **WHEN** 保存并回读 PSD
- **THEN** 顶层依次为「批次 1」「批次 2」，子层记录顺序分别为 B、A 与 D、C
- **AND** 单批次多层按层序降序回读；相同 `layer_order` 保持稳定排序反转后的结果；缺失 `layer_order` 按名称中第一段数字回退；批次层/组后接无批次层并保持其输入顺序；背景层位于所有图层与组之前

#### Scenario: Repeated previews leave shared inputs intact

- **GIVEN** 两个独立样例，初始 alpha 均为 1。纯红 CPU RGBA 背景的不透明度为 50%，白色 CPU RGBA 图层的掩码为 0.5、图层不透明度为 255
- **WHEN** 每个样例使用同一输入对象连续两次在默认输出目录保存，分别回读 PSD 与 PNG
- **THEN** 每次返回后所有输入与原快照逐元素相等，另一分支持有的视图读取原值。两份背景 PNG 均为红色且 alpha 为 127，两份图层 PNG 均为白色且 alpha 为 127。每个样例的两次 PSD 图层像素、属性和层序一致
- **AND** 自定义路径无预览且输入不变，背景适配仅改写去重后的图层副本。显式掩码在 PSD 编码时仍替代原 alpha，预览时仍乘原 alpha
- **AND** 对无背景、原 alpha 为 0.5、掩码为 0.5、图层不透明度为 255 的白色图层，PNG 的 alpha 为 63，PSD 图层的 alpha 为 127，输入 alpha 仍为 0.5

#### Scenario: Isolate aliased layers even on preview failure

- **WHEN** 多个图层使用同一张量的视图且各自有不同的非均匀掩码，分别执行正常保存和模拟 PNG 写入失败
- **THEN** 正常预览与每层独立复制输入的对照逐像素相同。两种路径都不改变底层张量和掩码，失败时传播原异常并保留已写出的 PSD

#### Scenario: Preserve preview side effects, counters, and partial artifacts

- **WHEN** 同一输入对象先后触发两次默认路径预览和一次自定义目录保存
- **THEN** 只有前两次产生 PNG，三次均保存 PSD。预览的可观察副作用限于生成预览文件及返回相应 UI，输入存储不得被写入

- **WHEN** PSD 写入在写出部分字节后失败，或 PSD 完成后预览渲染/PNG 写入失败，或多批次后续批次失败
- **THEN** 异常向上传播且不返回 UI，已创建或部分写入的 PSD 与先前批次产物保留，不自动清理或重试
- **WHEN** 目标目录已存在同前缀的既有产物
- **THEN** 每批按 `_N` 前缀和 `folder_paths` 计数器递增命名，UI 顺序与实际文件一致
