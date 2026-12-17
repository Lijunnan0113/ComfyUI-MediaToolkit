## MODIFIED Requirements

### Requirement: NB-02 Stable workflow surface

节点包的注册、接口与执行方式 SHALL 保持现有工作流可观察契约，缓存钩子、隐藏值声明、输出根与生成文档不得漂移。

#### Scenario: Compare the registered package with the baseline

- **WHEN** 在相同固定 SDK 环境中对照 `tests/fixtures/legacy_contracts.json`、`tests/fixtures/haigc_contracts.json`、`resources/node_manifest.json` 与节点注册、Schema 及导出结果
- **THEN** 59 个 ID 唯一且集合不变（58 个迁移节点 + 1 个原生新增），58 条迁移映射、两份旧来源冻结契约保持不变
- **AND** 输入输出顺序、类型、动态字段、默认值、可选性、列表标志、隐藏值、输出根及缓存标志不变，同一版 Schema 重导出的帮助、Schema 清单与迁移映射文档和仓库产物逐字节一致。行为修复只允许对应节点的说明文字随规格同步

#### Scenario: Preserve cache hooks and hidden declarations

- **WHEN** 检查 59 个节点类的缓存钩子、`not_idempotent` 与最终化 `hidden` 声明
- **THEN** 在类 `__dict__` 中定义 `fingerprint_inputs` 的节点恰为 LoadImageByFolderIndex、ListSubfolders、LoadRGBAImage、OverlayLogoFromFile、SelectVideoWithConfirmation、PromptBatchQueue、LoadPSD 七个；SelectVideo 每次返回不同随机值且不依赖已求值上游输入；PromptBatchQueue 的稳定指纹覆盖全部十个输入；其余按文件或目录身份计算
- **AND** `not_idempotent` 为真的节点恰为三个 H3 提交节点、FetchH3Regeneration、SelectVideoWithConfirmation；最终化 hidden 保持：三提交节点 `[PROMPT, UNIQUE_ID, EXTRA_PNGINFO]`、FetchH3Regeneration `[PROMPT, EXTRA_PNGINFO]`、SelectVideoWithConfirmation `[UNIQUE_ID, EXTRA_PNGINFO]`、GenerateImageByAPI `[UNIQUE_ID]`、SavePSD `[PROMPT, EXTRA_PNGINFO]`（输出节点的 PROMPT/EXTRA_PNGINFO 由 SDK finalize 自动追加）；保留 UNIQUE_ID 声明不做推测性清理
- **AND** 固定 SDK 缓存签名对 `not_idempotent=True` 节点（三提交、FetchH3Regeneration、SelectVideoWithConfirmation）把 node_id 并入签名；该 SDK 的 `include_unique_id_in_input` 对 V3 hidden 元组返回 False，`UNIQUE_ID` 声明不额外改变签名（GenerateImageByAPI 签名无 node_id）；`PROMPT` 不是签名输入

#### Scenario: Register and build layers without optional PSD libraries

- **WHEN** 屏蔽 `psd_tools` 和 `pytoshop` 后导入节点包，用有效图像构建图层并尝试写出 PSD
- **THEN** 全部节点仍能注册，图层构建成功，缺少写入库时保存明确失败，不返回成功产物或自动安装依赖

## ADDED Requirements

### Requirement: LoadPSD cache follows the selected files

LoadPSD SHALL 在可确定读取目标时按所选文件的路径和内容计算稳定指纹，目录使用实际读取顺序下的文件名与内容身份。指纹与读取共用选择规则，保留原有接口、输出、错误和可选库加载边界。

#### Scenario: Replace a file without changing its size or timestamp

- **WHEN** 静态路径先读红层，原样再排队，然后同路径替换为等长且修改时间相同的蓝层，再原样排队
- **THEN** 固定 SDK 启用缓存时模拟执行累计次数为 1、1、2、2，逐层输出依次为红、红、蓝、蓝。文件身份计算可重复进行，指纹阶段不调用 PSD 解码器，不整文件读入内存

#### Scenario: Track the effective file set

- **WHEN** 留空文件路径，依次在目录内增删、改名或同名替换 PSD 文件，再改动无关后缀和子目录文件
- **THEN** 仅有效文件集合、顺序、文件名或内容变化影响目录指纹。非递归、扩展名大小写不敏感，沿用字符串排序。读到的合成图、逐层输出、名称与 JSON 对应最新文件集
- **AND** 文件路径去首尾空白和双引号后非空时仅选文件，不扫描备用目录。切换输出模式或索引改变完整键，保留原读取语义

#### Scenario: Failure and recovery do not reuse stale success

- **WHEN** 有成功缓存后删除文件、清空目录、使目标不可读或损坏，再恢复有效内容
- **THEN** 失效期间不得返回原成功结果或转读备用目录。实际执行保留读取、索引和缺依赖错误。恢复后可正常取得对应内容

#### Scenario: Unresolved paths avoid false identity

- **WHEN** 文件路径链接未求值，或文件路径确定为空且目录链接未求值
- **THEN** 不把未知值解释为空路径，不扫描有歧义的目录。路径未求值导致无法选定目标时禁止跨 Queue 复用，并用模拟下游计数记录额外重算风险
- **AND** 文件路径已确定非空而备用目录链接未求值时，文件指纹仍按当前文件身份稳定生成。不得把全局时钟或随机值作为所有 LoadPSD 调用的指纹

#### Scenario: Count reloads and downstream executions across queues

- **GIVEN** 固定 SDK 启用缓存，LoadPSD 接一个只记录执行次数的普通下游节点。保持其他输入和上游签名不变，连续排队四次。第三次前在相同路径用蓝层 PSD 覆盖红层 PSD，文件大小和修改时间不变
- **WHEN** 分别使用已知文件路径、已知非空文件路径配未求值备用目录、未求值文件路径、空文件路径配未求值目录。连线在实际执行时提供相同的文件或只含该文件的目录
- **THEN** 四种场景依次读到红、红、蓝、蓝。前两种场景中 LoadPSD 和直接下游各自的累计执行次数均为 1、1、2、2。后两种场景中各自的累计执行次数均为 1、2、3、4
- **AND** 文件内容检查次数与节点执行次数分开记录。节点说明提示路径未知时重新读取可能使下游付费请求再次提交。验证不发起实际付费请求

#### Scenario: Do not cache successful loads under a failed file check

- **GIVEN** 缓存检查与实际执行发生在不同时间。检查时文件缺失、目录不存在或为空，随后文件在执行前生成，首次加载成功
- **WHEN** 下一次排队时文件再次缺失或目录再次为空
- **THEN** 不能复用上一次成功的图像。执行保留原有错误，直接下游不执行。恢复为蓝图后能读取新图，文件不变时可再次复用
- **WHEN** 连续两次排队的文件、目录成员或目录枚举在指纹阶段暂不可读，实际执行时均可读，第二次已用同大小、同时间戳的蓝图覆盖红图
- **THEN** 两次加载及下游分别得到红、蓝。不能把缺失、空目录或检查失败的标记当作可跨次复用的文件身份。恢复正常检查后，首次重新建立内容指纹，随后可正常复用
- **AND** 仍遵守非空文件路径优先。检查失败不得尝试备用目录、提前解码或吞掉执行错误。已知且可验证的文件、目录以及未求值路径继续遵循方案 A
