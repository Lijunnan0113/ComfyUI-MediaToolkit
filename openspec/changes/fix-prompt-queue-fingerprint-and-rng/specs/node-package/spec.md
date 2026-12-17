## MODIFIED Requirements

### Requirement: NB-02 Stable workflow surface

节点包的注册、接口与执行方式 SHALL 保持现有工作流可观察契约，缓存钩子、隐藏值声明、输出根与生成文档不得漂移。

#### Scenario: Compare the registered package with the baseline

- **WHEN** 在相同固定 SDK 环境中对照 `tests/fixtures/legacy_contracts.json`、`tests/fixtures/haigc_contracts.json`、`resources/node_manifest.json` 与节点注册、Schema 及导出结果
- **THEN** 59 个 ID 唯一且集合不变（58 个迁移节点 + 1 个原生新增），58 条迁移映射、两份旧来源冻结契约保持不变
- **AND** 输入输出顺序、类型、动态字段、默认值、可选性、列表标志、隐藏值、输出根及缓存标志不变，同一版 Schema 重导出的帮助、Schema 清单与迁移映射文档和仓库产物逐字节一致。行为修复只允许对应节点的说明文字随规格同步

#### Scenario: Preserve cache hooks and hidden declarations

- **WHEN** 检查 59 个节点类的缓存钩子、`not_idempotent` 与最终化 `hidden` 声明
- **THEN** 在类 `__dict__` 中定义 `fingerprint_inputs` 的节点恰为 LoadImageByFolderIndex、ListSubfolders、LoadRGBAImage、OverlayLogoFromFile、SelectVideoWithConfirmation、PromptBatchQueue 六个；SelectVideo 每次返回不同随机值且不依赖已求值上游输入；PromptBatchQueue 的稳定指纹覆盖全部十个输入；其余按文件或目录身份计算
- **AND** `not_idempotent` 为真的节点恰为三个 H3 提交节点、FetchH3Regeneration、SelectVideoWithConfirmation；最终化 hidden 保持：三提交节点 `[PROMPT, UNIQUE_ID, EXTRA_PNGINFO]`、FetchH3Regeneration `[PROMPT, EXTRA_PNGINFO]`、SelectVideoWithConfirmation `[UNIQUE_ID, EXTRA_PNGINFO]`、GenerateImageByAPI `[UNIQUE_ID]`、SavePSD `[PROMPT, EXTRA_PNGINFO]`（输出节点的 PROMPT/EXTRA_PNGINFO 由 SDK finalize 自动追加）；保留 UNIQUE_ID 声明不做推测性清理
- **AND** 固定 SDK 缓存签名对 `not_idempotent=True` 节点（三提交、FetchH3Regeneration、SelectVideoWithConfirmation）把 node_id 并入签名；该 SDK 的 `include_unique_id_in_input` 对 V3 hidden 元组返回 False，`UNIQUE_ID` 声明不额外改变签名（GenerateImageByAPI 签名无 node_id）；`PROMPT` 不是签名输入

#### Scenario: Register and build layers without optional PSD libraries

- **WHEN** 屏蔽 `psd_tools` 和 `pytoshop` 后导入节点包，用有效图像构建图层并尝试写出 PSD
- **THEN** 全部节点仍能注册，图层构建成功，缺少写入库时保存明确失败，不返回成功产物或自动安装依赖

## ADDED Requirements

### Requirement: Prompt queue fingerprint and local shuffle

PromptBatchQueue SHALL 保留原列表、数量与队列信息输出，以完整输入计算稳定指纹，洗牌不得写入进程级随机状态。

#### Scenario: Distinguish all ten inputs independently

- **WHEN** 固定其余九项，依次只改变 `prompt_text`、`split_mode`、`custom_separator`、`skip_blank`、`strip_whitespace`、`shuffle`、`seed`、`prefix`、`suffix`、`min_chars` 中的一项
- **THEN** 十个用例各自的指纹都与对照不同。相同输入跨运行保持稳定，省略可选值与显式给默认值一致。中文、换行、前后缀中的分隔符不造成字段边界混淆

#### Scenario: Validate the complete SDK key

- **WHEN** 固定 SDK 在独立排队间比较相同输入、变化的字面参数及变化的上游链接，指纹阶段的链接值为 `None`
- **THEN** 相同图和参数可复用，字面参数或相关上游签名变化时下游得到新结果。未解析链接不得导致钩子异常或随机失效。分别观察指纹、完整键和模拟执行次数

#### Scenario: Keep seeded output and global randomness independent

- **WHEN** 输入四行 a、b、c、d，种子 7 且启用洗牌，交错运行其他种子后重试
- **THEN** 两次均输出 `["d","b","a","c"]`，总数 4，队列说明与原实现一致。关闭洗牌时保持行序。两种模式和空结果均不改变全局 random 状态
- **AND** 三种分割方式、空白过滤、去首尾空格、最少字符数、前后缀和说明格式保持原结果。空结果仍返回 `["无有效提示词"]`、0 和“提示词列表为空”
