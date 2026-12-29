## MODIFIED Requirements

### Requirement: V3-only registration

系统 SHALL 仅通过 `ComfyExtension` 与 `comfy_entrypoint` 注册节点，不定义 `INPUT_TYPES`、`RETURN_TYPES`、`NODE_CLASS_MAPPINGS` 等 V1 结构，也不向 `sys.path` 注入项目目录。节点总数为 62（49 CHW + HAIGC-PSD 9 + 原生新增 4）。

#### Scenario: Host loads the pack

- **WHEN** ComfyUI 调用 `comfy_entrypoint`
- **THEN** 返回 `MediaToolkitExtension`，`get_node_list` 恰好列出 62 个类且与 `extension.py` 的 `NODE_CLASSES` 一致

#### Scenario: No V1 compatibility layer

- **WHEN** 静态扫描根入口、`extension.py`、`nodes/`、`core/`（含 `nodes/psd/` 与 E-09 路由代码）
- **THEN** 不存在 V1 注册字典、旧 ID 别名、`print` 或 `sys.path` 修改

### Requirement: Frozen node registry

运行注册 ID 集合 SHALL 等于 `resources/schema_manifest.json` 的 62 个唯一 ID。迁移映射 `resources/node_manifest.json` 只包含 58 个旧来源节点。首次发布后保持 ID 稳定（E-01）。HAIGC 来源的 9 行通过 `legacy_source` 指向第二冻结源目录，并携带 `input_id_map`（旧中文输入名 → 新英文输入 id）。

#### Scenario: Manifest parity

- **WHEN** 对比运行期 `NODE_CLASSES` 与 `node_manifest.json`
- **THEN** 迁移映射新 ID 是注册集合的子集，差集恰为 `MediaToolkit_GenerateImageByAPI`、`MediaToolkit_PhotoshopObjectSelection`、`MediaToolkit_ResizeImageForGemini` 和 `MediaToolkit_MatchGeminiAspectRatio`。两集合各自无重复，不伪造旧 ID 或映射

#### Scenario: Old IDs are not registered

- **WHEN** 检查 `get_node_list` 与 `resources/node_manifest.json`
- **THEN** 旧 CHW、HAIGC 与 Relay ID 不出现在运行注册中，转换器仅处理既有映射，不自动转换 Relay 工作流

### Requirement: Optional dependencies degrade explicitly

系统 SHALL 在 `requirements.txt` 和 `pyproject.toml` 的 `project.dependencies` 中一致声明 PSD 读写依赖，不再单列 `psd` 可选组。pytoshop、psd-tools 与 ps_select 仍 SHALL 在执行时惰性导入。Photoshop 专机依赖 ps-select 和 pywin32 不进入默认依赖。缺少 PSD 读写库或可选库时，系统 SHALL 仍注册全部 62 个节点，仅让相关功能明确报错，不在导入时安装、下载或静默降级。

#### Scenario: Default installation includes PSD support

- **WHEN** 比较源码安装清单和标准包的默认依赖
- **THEN** 两者均包含 `psd-tools>=1.9,<2`、`pytoshop>=1.2,<2` 和 `six>=1.16,<2`，无需选择额外分组

#### Scenario: Cold start without optional libraries

- **WHEN** 屏蔽 PSD 读写库和可选库（含 ps_select 和 pywin32）后导入扩展
- **THEN** 62 个 Schema 可发现，PSD 读写失败时指明缺失的库，提示用 ComfyUI 的 Python 安装节点包的 `requirements.txt` 并重启
- **AND** BiRefNet 加载明确失败，Photoshop 对象选择仅执行时报告缺失运行条件

### Requirement: NB-02 Stable workflow surface

节点包的注册、接口与执行方式 SHALL 保持现有工作流可观察契约，缓存钩子、隐藏值声明、输出根与生成文档不得漂移。

#### Scenario: Compare the registered package with the baseline

- **WHEN** 在相同固定 SDK 环境中对照 `tests/fixtures/legacy_contracts.json`、`tests/fixtures/haigc_contracts.json`、`resources/node_manifest.json` 与节点注册、Schema 及导出结果
- **THEN** 62 个 ID 唯一，包含原有 61 个 ID 和新增的 `MediaToolkit_MatchGeminiAspectRatio`（58 个迁移节点 + 4 个原生新增），58 条迁移映射、两份旧来源冻结契约保持不变
- **AND** 原有 61 个节点的输入输出顺序、类型、动态字段、默认值、可选性、列表标志、隐藏值、输出根及缓存标志不变，同一版 Schema 重导出的帮助、Schema 清单与迁移映射文档和仓库产物逐字节一致。行为修复只允许对应节点的说明文字随规格同步

#### Scenario: Preserve cache hooks and hidden declarations

- **WHEN** 检查 62 个节点类的缓存钩子、`not_idempotent` 与最终化 `hidden` 声明
- **THEN** 在类 `__dict__` 中定义 `fingerprint_inputs` 的节点恰为 LoadImageByFolderIndex、ListSubfolders、LoadRGBAImage、OverlayLogoFromFile、SelectVideoWithConfirmation、PromptBatchQueue、LoadPSD 七个；SelectVideo 每次返回不同随机值且不依赖已求值上游输入；PromptBatchQueue 的稳定指纹覆盖全部十个输入；其余按文件或目录身份计算
- **AND** `not_idempotent` 为真的节点恰为三个 H3 提交节点、FetchH3Regeneration、SelectVideoWithConfirmation；最终化 hidden 保持：三提交节点 `[PROMPT, UNIQUE_ID, EXTRA_PNGINFO]`、FetchH3Regeneration `[PROMPT, EXTRA_PNGINFO]`、SelectVideoWithConfirmation `[UNIQUE_ID, EXTRA_PNGINFO]`、GenerateImageByAPI `[UNIQUE_ID]`、SavePSD `[PROMPT, EXTRA_PNGINFO]`（输出节点的 PROMPT/EXTRA_PNGINFO 由 SDK finalize 自动追加）；保留 UNIQUE_ID 声明不做推测性清理
- **AND** 固定 SDK 缓存签名对 `not_idempotent=True` 节点（三提交、FetchH3Regeneration、SelectVideoWithConfirmation）把 node_id 并入签名；该 SDK 的 `include_unique_id_in_input` 对 V3 hidden 元组返回 False，`UNIQUE_ID` 声明不额外改变签名（GenerateImageByAPI 签名无 node_id）；`PROMPT` 不是签名输入

#### Scenario: Register and build layers without PSD libraries

- **WHEN** 屏蔽 `psd_tools` 和 `pytoshop` 后导入节点包，用有效图像构建图层并尝试写出 PSD
- **THEN** 全部节点仍能注册，图层构建成功，缺少写入库时保存明确失败，不返回成功产物或自动安装依赖
