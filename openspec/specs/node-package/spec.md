# Node Package Specification

## Purpose

定义节点注册、Schema 契约、生成文档与依赖边界：49 个原生 V3 节点通过 ComfyExtension 注册，冻结的输入输出与数值语义不被重构破坏，可选依赖缺失时按节点给出明确错误。

## Requirements

### Requirement: V3-only registration

系统 SHALL 仅通过 `ComfyExtension` 与 `comfy_entrypoint` 注册节点，不定义 `INPUT_TYPES`、`RETURN_TYPES`、`NODE_CLASS_MAPPINGS` 等 V1 结构，也不向 `sys.path` 注入项目目录。

#### Scenario: Host loads the pack

- **WHEN** ComfyUI 调用 `comfy_entrypoint`
- **THEN** 返回 `MediaToolkitExtension`，`get_node_list` 恰好列出 49 个类且与 `extension.py` 的 `NODE_CLASSES` 一致

#### Scenario: No V1 compatibility layer

- **WHEN** 静态扫描根入口、`extension.py`、`nodes/`、`core/`
- **THEN** 不存在 V1 注册字典、旧 ID 别名、`print` 或 `sys.path` 修改

### Requirement: Frozen node registry

节点 ID SHALL 与 `resources/node_manifest.json` 一致：49 个唯一 `MediaToolkit_*` ID，首次发布后保持稳定（E-01）。

#### Scenario: Manifest parity

- **WHEN** 对比运行期 `NODE_CLASSES` 与 `node_manifest.json`
- **THEN** 新 ID 集合完全相等，各 49 项，无重复

#### Scenario: Old IDs are not registered

- **WHEN** 检查 `get_node_list` 与 `resources/node_manifest.json`
- **THEN** 旧 CHW ID 不出现在运行注册中，旧 ID 仅由离线转换工具映射

### Requirement: Schema contract fields

每个节点 SHALL 声明中文 `display_name` 与 `description`、每个输入输出的中文 tooltip、与 `tests/fixtures/legacy_contracts.json` 一致的输入顺序/可选性/默认值/范围/枚举、输出类型与槽位、输出根与 list 标志；已批准例外（E-01～E-06）除外。

#### Scenario: Contract test passes

- **WHEN** 运行 `tests/integration/test_native_schemas.py`
- **THEN** 49 个 Schema 与冻结契约逐字段一致，描述与 tooltip 覆盖全部字段

#### Scenario: Runtime input validation

- **WHEN** 通过连线或 API 传入非法参数（类型错误、越界、未声明枚举）
- **THEN** 节点抛出带中文说明的 `ValueError`，不静默选择其他算法

#### Scenario: Host list wrapping unwrapped before validation

- **WHEN** `is_input_list=True` 节点在宿主 `INPUT_IS_LIST` 下执行，widget 标量（STRING/COMBO/INT/FLOAT/BOOLEAN）以 `[值]` 包装形态到达 execute
- **THEN** 节点先解包 widget 标量再进入 schema 校验，合法填写正常执行；不解包直接校验导致「XX必须是文本」等恒误报属缺陷

### Requirement: Optional dependencies degrade explicitly

可选库（colour-science、safetensors、torchvision、PyAV 等）缺失时，系统 SHALL 仍注册全部 49 个节点，仅让相关功能给出明确错误；不得导入时安装、下载或静默降级。

#### Scenario: Cold start without optional libraries

- **WHEN** 屏蔽可选库后导入扩展
- **THEN** 49 个 Schema 可发现；BiRefNet 加载明确失败而非返回伪造模型

### Requirement: Generated help stays in sync

节点帮助与 `resources/schema_manifest.json` SHALL 由 `tools/export_node_help.py` 从 Schema 生成，生成结果是唯一参数说明副本。

#### Scenario: Regeneration is stable

- **WHEN** Schema 未变时重跑生成器
- **THEN** `docs/nodes/*.md` 与 `schema_manifest.json` 字节不变

### Requirement: Test host isolation

测试宿主目录 SHALL 每进程独立（`tempfile.mkdtemp`），不得跨进程残留测试文件或污染生成的文件选项。

#### Scenario: No cross-run residue

- **WHEN** 运行测试套件后独立执行 `tools/export_node_help.py`
- **THEN** 生成的文件选项中不包含测试产生的临时文件

### Requirement: SavePSD custom output path

保存PSD文件节点 SHALL 提供可选 STRING 输入 `output_path`：留空时沿用宿主 output 目录与官方越界校验（现状不变，PSD 与 PNG 预览同目录生成）；非空时按用户指定路径直接保存（`os.path.normpath` 后使用，目录不存在则创建，支持 `%date`/`%time` 变量替换，多批次共用同一路径），并且 SHALL NOT 渲染或写入 PNG 预览，UI `images` 仅含 PSD 条目。路径创建失败 SHALL 抛出中文错误。该行为为用户 2026-12-13 确认的有意安全边界放宽（方案 1，与 LoadPSD 读取侧对称），前端下载按钮对自定义路径文件不可用属已知限制；不生成预览为用户 2026-12-14 决定（大预览 PNG 累积导致前端卡顿）。

#### Scenario: Empty path keeps host output directory

- **WHEN** `output_path` 留空执行保存
- **THEN** PSD 与 PNG 预览写入宿主 output 目录，行为与既有契约一致（含越界拦截）

#### Scenario: Custom path saves outside output directory

- **WHEN** `output_path` 填写 `D:\PSD输出`、`\\NAS\share\psd` 或 `/mnt/nas/psd` 等绝对路径并执行
- **THEN** 目录不存在时被创建，仅 PSD 写入该目录，不生成 PNG 预览，不受 output 目录限制

#### Scenario: Multi-batch custom path writes one PSD per batch without preview

- **WHEN** `output_path` 非空且图层输入为批次哨兵字典
- **THEN** 每个批次写出一个 PSD，均不生成 PNG 预览

#### Scenario: Date-time variables expand

- **WHEN** `output_path` 包含 `%date` 或 `%time`
- **THEN** 分别替换为 YYYY-MM-DD 与 HH-MM-SS 后再落盘

#### Scenario: Uncreatable path fails explicitly

- **WHEN** `output_path` 指向无法创建的位置（如权限不足）
- **THEN** 节点抛出带中文说明的错误，不静默回退到 output 目录

#### Scenario: Contract test exemption

- **WHEN** 契约测试比对 SavePSD 的输入清单
- **THEN** `output_path` 作为新增可选输入被列入豁免清单，不影响其余逐字段比对
