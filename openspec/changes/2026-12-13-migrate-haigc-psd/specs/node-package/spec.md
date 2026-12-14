# Node Package Specification — 变更增量（2026-12-13-migrate-haigc-psd）

## MODIFIED Requirements

### Requirement: V3-only registration

系统 SHALL 仅通过 `ComfyExtension` 与 `comfy_entrypoint` 注册节点，不定义 `INPUT_TYPES`、`RETURN_TYPES`、`NODE_CLASS_MAPPINGS` 等 V1 结构，也不向 `sys.path` 注入项目目录。节点总数为 58（原 49 + HAIGC-PSD 迁入 9）。

#### Scenario: Host loads the pack

- **WHEN** ComfyUI 调用 `comfy_entrypoint`
- **THEN** 返回 `MediaToolkitExtension`，`get_node_list` 恰好列出 58 个类且与 `extension.py` 的 `NODE_CLASSES` 一致

#### Scenario: No V1 compatibility layer

- **WHEN** 静态扫描根入口、`extension.py`、`nodes/`、`core/`（含 `nodes/psd/` 与 E-09 路由代码）
- **THEN** 不存在 V1 注册字典、旧 ID 别名、`print` 或 `sys.path` 修改

### Requirement: Frozen node registry

节点 ID SHALL 与 `resources/node_manifest.json` 一致：58 个唯一 `MediaToolkit_*` ID，首次发布后保持稳定（E-01）。HAIGC 来源的 9 行通过 `legacy_source` 指向第二冻结源目录，并携带 `input_id_map`（旧中文输入名 → 新英文输入 id）。

#### Scenario: Manifest parity

- **WHEN** 对比运行期 `NODE_CLASSES` 与 `node_manifest.json`
- **THEN** 新 ID 集合完全相等，各 58 项，无重复

#### Scenario: Old IDs are not registered

- **WHEN** 检查 `get_node_list` 与 `resources/node_manifest.json`
- **THEN** 旧 CHW 与 HAIGC ID 不出现在运行注册中，旧 ID 仅由离线转换工具映射

### Requirement: Schema contract fields

每个节点 SHALL 声明中文 `display_name` 与 `description`、每个输入输出的中文 tooltip、与冻结契约一致的输入顺序/可选性/默认值/范围/枚举、输出类型与槽位、输出根与 list 标志；已批准例外（E-01～E-06、E-09 范围内的前端与路由）除外。V3 输入 id 为英文标识符，与冻结契约的旧中文输入名经 manifest `input_id_map` 对齐比对。

#### Scenario: Contract test passes

- **WHEN** 运行 `tests/integration/test_native_schemas.py`
- **THEN** 49 个 CHW Schema 与 `legacy_contracts.json` 逐字段一致；9 个 HAIGC Schema 与 `haigc_contracts_extended.json` 逐字段一致（input id 经 `input_id_map` 映射），描述与 tooltip 覆盖全部字段

#### Scenario: Runtime input validation

- **WHEN** 通过连线或 API 传入非法参数（类型错误、越界、未声明枚举）
- **THEN** 节点抛出带中文说明的 `ValueError`，不静默选择其他算法

### Requirement: Optional dependencies degrade explicitly

可选库（colour-science、safetensors、torchvision、PyAV、psd-tools、pytoshop 等）缺失时，系统 SHALL 仍注册全部 58 个节点，仅让相关功能给出明确错误；不得导入时安装、下载或静默降级。pytoshop 与 psd-tools SHALL 为执行时惰性导入，不进入 `requirements.txt`。

#### Scenario: Cold start without optional libraries

- **WHEN** 屏蔽可选库（含 psd_tools 与 pytoshop）后导入扩展
- **THEN** 58 个 Schema 可发现；PSD 读写节点执行时明确失败而非伪造结果；BiRefNet 加载明确失败而非返回伪造模型

## ADDED Requirements

### Requirement: PSD layer protocol stays frozen

PSD 图层数据协议 SHALL 与旧 HAIGC 实现逐键一致：图层 dict 固定键（`__haigc_layer_uid`、`image`、`mask`、`name`、`opacity`(0-255)、`blend_mode`(原样字符串)、`x`、`y`、`width`、`height`）、分支性可选键（`batch_index`、`layer_order`）与批次哨兵 dict 形状（`__haigc_psd_layer_batches__` 键）原样保留；PSD_LAYERS 值保持「扁平列表 | 批次哨兵 dict」二形联合；间隔层（spacer）键集原样（无 batch_index/layer_order）。已登记缺陷的旧行为在本轮冻结不变。

#### Scenario: Layer dict round-trip

- **WHEN** BuildPSDLayers 输出经 CombineUnits 再输入 SavePSD
- **THEN** 图层 dict 键集、哨兵形状与旧实现一致，SavePSD 能按 uid 去重并按 batch_index 分组

#### Scenario: Frozen defect behavior

- **WHEN** LayerIterator 收到损坏的图层信息 JSON 或 CombineUnits 处理带单元内偏移的图层
- **THEN** 行为与旧实现一致（裁剪不触发/偏移归零），缺陷仅在登记文档中，不在本轮修复

### Requirement: HAIGC legacy contracts from second source

冻结契约 SHALL 支持第二来源：`tools/freeze_legacy_contracts.py` 支持 `--manifest` 与 `--output` 参数且默认行为不变；`tests/fixtures/haigc_contracts_extended.json` 冻结 9 个 HAIGC 节点的完整 V1 契约；契约测试按 manifest 分组消费两个 fixture，不改既有 49 条 CHW 冻结值。

#### Scenario: Freeze from HAIGC source

- **WHEN** 以 `Comfyui-HAIGC-PSD` 为源目录、扩展 manifest 运行冻结工具
- **THEN** 生成含 9 条 HAIGC 契约的 fixture，每条含 inputs/outputs/output_root/input_list/output_list/function/old_widget_ids

#### Scenario: CHW baseline untouched

- **WHEN** 对比 `legacy_contracts.json`
- **THEN** 既有 49 条记录字节不变

### Requirement: E-09 PSD upload routes and frontend

扩展 SHALL 注册 PSD 分块上传路由并附带前端按钮（新例外 E-09）：`extension.py` 提供 `register_psd_upload_routes(server_app)`，在宿主 `comfy_entrypoint` 生命周期内由 PromptServer 注册；分块上传协议（init/chunk/finish）目标目录为 `folder_paths.get_input_directory()/input_psd/`；init/chunk/finish 全路径强制 `.psd` 后缀与文件名净化；上传会话带 TTL 过期清理；错误响应不回显内部异常细节；aiohttp body 上限调整为 100GB。前端 `web/psd_upload.js` 提供 SavePSD 下载按钮与 LoadPSD「选择PSD文件」按钮（serialize=false，不写入工作流 JSON，不新增节点控件）。

#### Scenario: Chunked upload rejects non-PSD

- **WHEN** init 或 legacy 上传携带非 `.psd` 文件名
- **THEN** 返回 400 中文错误，不落盘任何文件

#### Scenario: Upload session TTL cleanup

- **WHEN** 上传会话超过过期时间未被完成
- **THEN** 其临时目录与缓存条目在后续请求触发时被清理

#### Scenario: Error responses stay generic

- **WHEN** 上传处理发生内部异常
- **THEN** 响应正文仅含通用中文错误与状态码，不包含服务器路径或堆栈细节

#### Scenario: Frontend buttons do not alter schemas

- **WHEN** 加载 `web/psd_upload.js` 并新建 SavePSD/LoadPSD 节点
- **THEN** 仅追加 serialize=false 的按钮，Schema、输入输出与工作流 JSON 不变
