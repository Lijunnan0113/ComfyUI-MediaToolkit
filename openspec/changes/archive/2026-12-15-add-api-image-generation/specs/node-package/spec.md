## MODIFIED Requirements

### Requirement: V3-only registration

系统 SHALL 仅通过 `ComfyExtension` 与 `comfy_entrypoint` 注册节点，不定义 `INPUT_TYPES`、`RETURN_TYPES`、`NODE_CLASS_MAPPINGS` 等 V1 结构，也不向 `sys.path` 注入项目目录。节点总数为 59（CHW 49 + HAIGC-PSD 9 + 原生新增 1）。

#### Scenario: Host loads the pack

- **WHEN** ComfyUI 调用 `comfy_entrypoint`
- **THEN** 返回 `MediaToolkitExtension`，`get_node_list` 恰好列出 59 个类且与 `extension.py` 的 `NODE_CLASSES` 一致

#### Scenario: No V1 compatibility layer

- **WHEN** 静态扫描根入口、`extension.py`、`nodes/`、`core/`（含 `nodes/psd/` 与 E-09 路由代码）
- **THEN** 不存在 V1 注册字典、旧 ID 别名、`print` 或 `sys.path` 修改

### Requirement: Frozen node registry

运行注册 ID 集合 SHALL 等于 `resources/schema_manifest.json` 的 59 个唯一 ID。迁移映射 `resources/node_manifest.json` 只包含 58 个旧来源节点。首次发布后保持 ID 稳定（E-01）。HAIGC 来源的 9 行通过 `legacy_source` 指向第二冻结源目录，并携带 `input_id_map`（旧中文输入名 → 新英文输入 id）。

#### Scenario: Manifest parity

- **WHEN** 对比运行期 `NODE_CLASSES` 与 `node_manifest.json`
- **THEN** 迁移映射新 ID 是注册集合的子集，差集恰为 `MediaToolkit_GenerateImageByAPI`。两集合各自无重复，不伪造旧 ID 或映射

#### Scenario: Old IDs are not registered

- **WHEN** 检查 `get_node_list` 与 `resources/node_manifest.json`
- **THEN** 旧 CHW、HAIGC 与 Relay ID 不出现在运行注册中，转换器仅处理既有映射，不自动转换 Relay 工作流

### Requirement: Schema contract fields

原生新增节点 SHALL 按 api-image-generation 规格测试其独立契约。迁移节点 SHALL 声明中文 `display_name` 与 `description`、每个输入输出的中文 tooltip、与冻结契约一致的输入顺序/可选性/默认值/范围/枚举、输出类型与槽位、输出根与 list 标志；已批准例外（E-01～E-06、E-09 范围内的前端与路由）除外。V3 输入 id 为英文标识符，与冻结契约的旧中文输入名经 manifest `input_id_map` 对齐比对。

#### Scenario: Contract test passes

- **WHEN** 运行 `tests/integration/test_native_schemas.py`
- **THEN** 49 个 CHW Schema 与 `legacy_contracts.json` 逐字段一致；9 个 HAIGC Schema 与 `haigc_contracts.json` 逐字段一致（input id 经 `input_id_map` 映射），描述与 tooltip 覆盖全部字段

#### Scenario: New native node coverage

- **WHEN** 遍历新增原生节点的 Schema、动态分支和生成的帮助
- **THEN** 中文名称、说明、各分支输入输出和选项提示完整，顺序、默认值与张数边界可验证。新节点有自己独立的测试，不跳过任何旧契约断言

#### Scenario: Runtime input validation

- **WHEN** 通过连线或 API 传入非法参数（类型错误、越界、未声明枚举）
- **THEN** 节点抛出带中文说明的 `ValueError`，不静默选择其他算法

#### Scenario: Host list wrapping unwrapped before validation

- **WHEN** `is_input_list=True` 节点在宿主 `INPUT_IS_LIST` 下执行，widget 标量（STRING/COMBO/INT/FLOAT/BOOLEAN）以 `[值]` 包装形态到达 execute
- **THEN** 节点先解包 widget 标量再进入 schema 校验，合法填写正常执行；不解包直接校验导致「XX必须是文本」等恒误报属缺陷

### Requirement: Optional dependencies degrade explicitly

可选库（colour-science、safetensors、torchvision、PyAV、psd-tools、pytoshop 等）缺失时，系统 SHALL 仍注册全部 59 个节点，仅让相关功能给出明确错误；不得导入时安装、下载或静默降级。pytoshop 与 psd-tools SHALL 为执行时惰性导入，不进入 `requirements.txt`。

#### Scenario: Cold start without optional libraries

- **WHEN** 屏蔽可选库（含 psd_tools 与 pytoshop）后导入扩展
- **THEN** 59 个 Schema 可发现；PSD 读写节点执行时明确失败而非伪造结果；BiRefNet 加载明确失败而非返回伪造模型
