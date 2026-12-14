# Change: 迁入 HAIGC-PSD 节点（9 个 V3 节点 + E-09 上传/下载前端）

## Why

用户要求将 `/home/lijunnan0113/Program/Comfyui-HAIGC-PSD` 的节点加入 ComfyUI-MediaToolkit。该包提供 PSD 读取（分层输出）、PSD 组装保存、图层过滤/迭代/合并单元与提示词批量队列能力，与既有 49 节点不重叠。用户已确认四项范围决策：

1. 分块上传路由、`_client_max_size` 调整与 `js/` 上传/下载按钮**全部带入**，登记为新例外 **E-09**；
2. `PromptBatchQueue`（提示词批量队列）**迁入**，分类 `MediaToolkit/流程`；
3. `HAIGC_MergeLayers`（源码存在但从未注册且全路径损坏）**不迁**；
4. 勘察发现的疑似缺陷**冻结旧行为、只登记**，后续按重构方案 §5 处理。

## What Changes

- 新分类 `MediaToolkit/PSD`（8 个 PSD 节点）；`PromptBatchQueue` 进既有 `MediaToolkit/流程`；节点总数 49 → **58**。
- 新目录 `nodes/psd/`（8 个节点文件 + 空 `__init__.py`）；共享逻辑进 `core/psd_layers.py`（图层 dict 协议 + 批次哨兵键 + `io.Custom` 类型单点定义 + 双模输入解包）、`core/psd_write.py`（pytoshop 写入、混合模式映射、背景适配、画布计算）、`core/psd_read.py`（psd-tools 读取、bbox/效果栅格化、图层信息 JSON）。
- 新节点文件 `nodes/workflow/prompt_batch_queue.py`（1 个节点）。
- V3 转换：`io.Custom("PSD_LAYERS"/"HAIGC_BG_CONFIG"/"HAIGC_IMAGE_STACK")` 模块级单点定义（仓库 `BBOX` 先例）；`INPUT_IS_LIST → Schema(is_input_list=True)`；`OUTPUT_IS_LIST → Output(is_output_list=True)`；SavePSD 用 `Schema(is_output_node=True)` + `NodeOutput(ui=...)`；`psd-tools`/`pytoshop` 进 `[project.optional-dependencies] psd` 组并加入缺依赖降级测试的屏蔽集。
- **E-09（新增例外）**：`extension.py` 注册分块上传路由（init/chunk/finish 三动作，目标 `input/input_psd/`，仅 `.psd` 后缀）并调高 aiohttp body 上限（100GB）；`web/psd_upload.js` 提供 SavePSD 下载按钮与 LoadPSD「选择PSD文件」上传按钮（serialize=false，不写入工作流 JSON）。相比旧实现收紧：分块路径补 `.psd` 后缀检查、上传会话加 TTL 清理、错误响应不回显内部异常细节。
- 依赖加载行为修正：旧包 pytoshop 顶层硬导入会让整包加载失败；迁移后 pytoshop/psd-tools 均为执行时惰性导入，缺失时相关节点执行报明确中文错误，**节点注册不受影响**（符合 node-package「Optional dependencies degrade explicitly」既有规格）。
- `resources/node_manifest.json` 新增 9 行（`old_id` 为 HAIGC 原始 ID，`legacy_source` 指向 `/home/lijunnan0113/Program/Comfyui-HAIGC-PSD` 内文件）；冻结契约单独落 `tests/fixtures/haigc_contracts.json`（不覆盖既有 49 条 CHW 基线），`tools/freeze_legacy_contracts.py` 扩展 `--manifest` 参数以支持第二冻结源。
- `docs/重构方案.md` 更新：范围（49→58 节点）、新增 E-09 行、目录树补 `nodes/psd/`、缺陷登记小节。
- 疑似缺陷登记（冻结旧行为，本轮不改）：LayerIterator 图层信息解析用未解包参数致裁剪不可达；CombineUnits 归一化抹掉单元内 x/y 偏移；batch_index/layer_order 在两个分支语义互换；SavePSD `get_val` 对多来源输入静默取首项；LayerFilter/LayerIterator 裸 `except` 吞坏 JSON；PromptBatchQueue IS_CHANGED 哈希漏 6 个参数 + `random.seed` 污染全局 RNG；LoadPSD 无文件指纹（磁盘文件变更不触发重执行）。
- 命名：V3 输入 id 全英文（如 `image`/`mask`/`layers`），中文界面名进 `display_name`/`tooltip`；节点 ID 去 `(HAIGC)` 后缀。`legacy_contracts` 比对通过 manifest 的 `input_id_map`（旧中文名 → 新英文 id）对齐。

## Impact

- **受影响规格**：`node-package`（计数、契约测试覆盖第二冻结源、降级测试屏蔽集）、`canvas-branding`（新分类配色 + E-09 前端范围）、`delivery-verification`（交付清单新增文件）。
- **新增文件**：`nodes/psd/*.py`（9 个含 `__init__.py`）、`core/psd_*.py`（3 个）、`nodes/workflow/prompt_batch_queue.py`、`web/psd_upload.js`、`tests/fixtures/haigc_contracts_extended.json`、对应单元测试。
- **修改文件**：`extension.py`、`pyproject.toml`（psd 依赖组）、`web/media_toolkit_branding.js`（新分类色）、`resources/node_manifest.json`、`tools/freeze_legacy_contracts.py`、`tests/integration/test_native_schemas.py`、`tests/integration/test_optional_resources.py`、`tests/unit/test_web_branding.py`、`openspec/project.md`、`README.md`、`docs/重构方案.md`。
- **待用户宿主验证**：PSD 实际读写效果、上传按钮在真实宿主的可用性、路由在真实 PromptServer 的行为、100GB 限制调整的实际影响。离线验收仅覆盖 Schema/契约/降级/上传路由单元行为（mock aiohttp）。
- 不实施：HAIGC_MergeLayers（不迁）；已登记缺陷的行为修复（后续 change）；Cyclist 或其他未在清单中的 HAIGC 源文件。
