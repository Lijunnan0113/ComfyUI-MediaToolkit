# PSD迁入与自定义路径

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

## HAIGC-PSD 迁入（2026-12-13-migrate-haigc-psd）

范围：第二来源 `Comfyui-HAIGC-PSD` 的 9 个注册节点迁为原生 V3（8 个进新分类 `MediaToolkit/PSD`，PromptBatchQueue 进 `MediaToolkit/流程`），节点总数 49→58；E-09 上传路由（`core/psd_upload.py`，`/mediatoolkit/psd/upload_psd`）与前端按钮（`web/psd_upload.js`）按例外带入；`HAIGC_MergeLayers` 不迁（未注册且全路径损坏）。

| 验证维度 | 状态 | 证据 |
|---|---|---|
| 58 节点注册与 Schema 契约 | 离线通过 | `tests/integration/test_native_schemas.py`：58 Schema 与 `legacy_contracts.json`（49）+ `haigc_contracts.json`（9，input_id_map 对齐中文输入名）逐字段一致 |
| 缺 psd-tools/pytoshop 降级 | 离线通过 | `tests/integration/test_optional_resources.py`：屏蔽集含 psd_tools/pytoshop，58 节点全注册，LoadPSD 执行抛中文 RuntimeError |
| E-09 上传路由 | mock 通过 | `tests/unit/test_psd_upload.py`：init/chunk/finish 全链路（mock multipart）、非 .psd 400、TTL 清理、错误不回显内部细节、100GB body 上限、路由注册 |
| 全量回归 | 离线通过 | pytest 354 passed / 172 skipped；Ruff 全部通过 |
| 节点行为（协议/缺陷冻结） | 离线通过 | `tests/unit/test_psd_nodes.py`：PSD_LAYERS 二形联合、批次哨兵、双模解包、间隔层键集、冻结缺陷（CombineUnits 偏移归零、LayerIterator 信息解析不可达、PromptBatchQueue 哈希漏项）、链式累积 |
| 交付面覆盖等式 | 离线通过 | `tools/verify_delivery.py` verify_manifest 按 create 同一规则枚举磁盘：204 文件清单内哈希全匹配；实测清单外新增文件被「交付面漂移」拦截，删除后恢复通过 |
| 生成文档同步 | 离线通过 | `tools/export_node_help.py` 重生成：schema_manifest 58 项、8 分类、docs/nodes/ 补 9 份 |
| PSD 真实读写（pytoshop/psd-tools） | **待用户手动验证** | 离线环境未安装两库；写入/读取路径仅静态核对与 mock，未实际生成/打开 PSD 文件 |
| 上传按钮与下载按钮实际交互 | **待用户手动验证** | 真实浏览器 + PromptServer 未执行；`web/psd_upload.js` 经静态对齐协议编写 |
| 路由在真实 PromptServer 行为与 100GB 上限影响 | **待用户手动验证** | on_load 注册时序经官方源码核实（main.py：PromptServer 构造先于 custom nodes 加载），未实际宿主执行 |
| 画布 PSD 分类配色 | **待用户手动验证** | 配色表/测试/离线 node 校验通过（8 分类互不相同）；真实渲染未验证 |

迁入时登记了 8 项疑似缺陷。图层分组字段互换、单元内偏移归零、队列指纹漏项与全局随机状态污染等保留行为见[已知问题](../已知问题.md)。后续复核更正了当时对 LayerIterator 的判断。迁入版本 `cb2f7cc` 已先解包再解析，较小尺寸的有效数组可触发裁剪，正常直连保持原图。见[迭代回归](../../tests/unit/test_psd_iterate_layers.py)。

评分（本增量）：准确性 4/5（离线可复现，读写未实际执行）；完整性 4/5（9 节点 + E-09 全交付，MergeLayers 明确不迁）；清晰性 5/5（三态标注）；可操作性 4/5（宿主验收清单待用户执行）；简洁性 4/5。整体 4.2/5，不代替用户宿主验收。

## PSD 依赖兼容性实测（2026-12-13，numpy 2.x / Python 3.15）

在本机测试 venv（numpy 2.5.3、Python 3.15.2）实际安装 psd-tools 1.28.0 + pytoshop 1.2.1 并跑端到端冒烟：BuildPSDLayers（2 批 + 间距间隔层）→ SavePSD 真实写盘（pytoshop RLE，PNG 预览生成）→ LoadPSD 真实读回（合成图 [1,138,48,3]、4 个图层、图层信息 JSON 键集完整）。结论：两库与 numpy 2.x、Python ≥3.11 兼容可用。

实测发现并已修复两处（commit 本轮）：

| 问题 | 根因 | 修复 |
|---|---|---|
| pytoshop 导入即崩 `ModuleNotFoundError: six` | pytoshop 1.2.1 元数据漏声明传递依赖 six（2018 年老包缺陷） | psd 可选组补 `six>=1.16,<2`（pyproject） |
| SavePSD 执行 `AttributeError: io.SavedImages` | `SavedImages` 位于 `comfy_api.latest.ui` 命名空间（SDK `_ui.py __all__`），不在 `io` | save_psd.py 改用 `from comfy_api.latest import ui` |

版本边界与安装矩阵：

| 环境 | 结论 |
|---|---|
| Python 3.11～3.15 + numpy ≥2.0 | psd-tools ≥1.9（wheel 含 C 扩展，3.11+ 有轮）+ pytoshop 1.2.1 + six 实测通过（3.15 实测；3.11～3.14 为 wheel 覆盖推断） |
| numpy 1.x 宿主 | psd-tools 1.9+ 兼容 1.x/2.x；pytoshop 纯 Python + six，未用 numpy ABI，预期兼容（未实测，宿主如遇问题报错信息会指向具体库） |
| 缺 packbits C 库 | 自动回退 RAW 压缩（旧行为保留），PSD 文件更大但功能不变 |
| 未安装任一库 | 58 节点照常注册，PSD 节点执行抛中文错误（降级测试锁定） |

仍待用户宿主验证：真实 ComfyUI 内的完整链路、前端按钮、多文件目录批量读取。

## 保存PSD文件自定义输出路径（2026-12-13-savepsd-output-path）

SavePSD 新增可选 STRING 输入 `output_path`（方案 1，参照 LayerStyle_Advance SaveImagePlus V2 custom_path）：留空=宿主 output 目录（现状与越界校验不变）；非空=绕过约束直接保存，目录自动创建，支持 `%date`/`%time` 变量，多批次共用同一路径。不可创建路径抛中文 ValueError，不静默回退。

| 验证维度 | 状态 | 证据 |
|---|---|---|
| 自定义目录写入（含中文目录名） | 离线通过 | test_save_psd_output_path_custom_directory：PSD 落在指定路径（2026-12-14 起不再生成 PNG，见下节） |
| `%date` 变量替换 | 离线通过 | test_save_psd_output_path_date_variable：YYYY-MM-DD 目录创建 |
| 留空保持现状 | 离线通过 | test_save_psd_output_path_empty_keeps_host_output |
| 不可创建路径显式失败 | 离线通过 | test_save_psd_output_path_uncreatable_fails：中文 ValueError |
| 附带修复 | 离线通过 | `_merge_layer_sources` 对「恰含 1 个 layer-dict 的扁平列表」不再盲解包（此前形状产出空层触发 pytoshop "No images found"；路径功能测试首次触达该形状，349→350 用例） |
| 真实共享盘/盘符写入、前端下载按钮在自定义路径下的表现 | **待用户手动验证** | 离线无 Windows/共享盘环境；下载按钮对自定义路径文件不可用（/view 仅服务宿主目录），属已知限制 |

## 保存PSD文件自定义路径不生成PNG预览（2026-12-14-savepsd-no-preview-on-custom-path）

用户宿主实测：单张预览 PNG 超过 50MB 时，运行几次后前端网页卡顿。用户决定（方案 A）：`output_path` 非空时不再渲染/写入 PNG 预览，只写 PSD；留空时行为不变（宿主 output 目录 + PNG 预览 + `/view` 下载）。不新增输入参数，Schema 仅更新 description/tooltip。

| 验证维度 | 状态 | 证据 |
|---|---|---|
| 自定义路径仅写 PSD、无 PNG | 离线通过 | test_save_psd_output_path_custom_directory：目录内仅 `.psd`，断言无 `.png` |
| 多批次自定义路径每批仅写 PSD | 离线通过 | test_save_psd_output_path_batched_custom_directory_no_preview：2 个 `.psd`，无 `.png` |
| 留空仍生成 PNG 预览 | 离线通过 | test_save_psd_output_path_empty_keeps_host_output：`.psd` 与 `.png` 同时存在 |
| 生成文档与 schema 清单同步 | 离线通过 | `export_node_help.py` 再生 `docs/nodes/MediaToolkit_SavePSD.md` 与 `resources/schema_manifest.json` |
| 大图工作流连续运行的前端流畅度 | **待用户手动验证** | 离线无真实前端；不生成预览的收益需用户宿主确认 |
