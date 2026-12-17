# 2026-12-17 PSD-D3 混合模式按名称写入修复

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

范围：`fix-psd-blend-mode-mapping`（已归档；见[提案](../../openspec/changes/archive/2026-12-17-fix-psd-blend-mode-mapping/proposal.md)、[任务清单](../../openspec/changes/archive/2026-12-17-fix-psd-blend-mode-mapping/tasks.md)与[规格增量](../../openspec/changes/archive/2026-12-17-fix-psd-blend-mode-mapping/specs/node-package/spec.md)）。基线 `75c064a`（Phase 2 正式归档提交），实现提交 `87434d6`（`fix: 按名称写入 PSD 混合模式`）。只修改 [core/psd_write.py](../../core/psd_write.py) 的混合模式名称解析、[混合模式回归](../../tests/unit/test_psd_blend_modes.py)、验证报告、已知问题与手动验收清单、任务清单及交付清单；预览公式 `blend_numpy`、读取侧 `psd_read.py`、图层协议、Schema、其他节点及其他活动变更未改。以下实施自测结果与后续独立复核证据分开记录。

## 根因与基线回读

[get_blend_mode](../../core/psd_write.py) 原先把 16 个英文名与 `pytoshop.enums.BlendMode.__members__.values()` 按位置配对。pytoshop 枚举从 `pass_through` 起始（随后为 `normal`、`dissolve`、`darken`、`multiply` 等），与英文名表位置整体错开；中文名使用显式属性映射，结果正确。默认自动图层与间隔层使用英文 `normal`，修复前同样被写成 PASS_THROUGH，而批次组显式写入 `pass_through`。

真实临时 PSD 逐个写入并由 `psd-tools` 回读的中英文对照（16 对）：

| 英文名 | 修复前回读 | 修复后回读 | 中文名（修复前后一致） |
|---|---|---|---|
| normal | PASS_THROUGH | NORMAL | 正常 → NORMAL |
| multiply | NORMAL | MULTIPLY | 正片叠底 → MULTIPLY |
| screen | DISSOLVE | SCREEN | 滤色 → SCREEN |
| overlay | DARKEN | OVERLAY | 叠加 → OVERLAY |
| darken | MULTIPLY | DARKEN | 变暗 → DARKEN |
| lighten | COLOR_BURN | LIGHTEN | 变亮 → LIGHTEN |
| color_dodge | LINEAR_BURN | COLOR_DODGE | 颜色减淡 → COLOR_DODGE |
| color_burn | DARKER_COLOR | COLOR_BURN | 颜色加深 → COLOR_BURN |
| hard_light | LIGHTEN | HARD_LIGHT | 强光 → HARD_LIGHT |
| soft_light | SCREEN | SOFT_LIGHT | 柔光 → SOFT_LIGHT |
| difference | COLOR_DODGE | DIFFERENCE | 差值 → DIFFERENCE |
| exclusion | LINEAR_DODGE | EXCLUSION | 排除 → EXCLUSION |
| hue | LIGHTER_COLOR | HUE | 色相 → HUE |
| saturation | OVERLAY | SATURATION | 饱和度 → SATURATION |
| color | SOFT_LIGHT | COLOR | 颜色 → COLOR |
| luminosity | HARD_LIGHT | LUMINOSITY | 明度 → LUMINOSITY |

## 实际修复

- 以显式 `_BLEND_MODES` 建立 16 对中英文名称到枚举成员名的映射（中文→英文、英文→同名），`get_blend_mode` 去除首尾空白后按名称查找 `BlendMode[name]`，不再依赖 `__members__` 顺序。
- 保留惰性导入 `import_pytoshop_enums()` 与缺依赖中文报错；空值、纯空白与未知名称回退 `normal`。未扩展大小写别名，`MULTIPLY`、`pass_through` 仍按未知值回退 NORMAL。
- 未修改 `blend_numpy` 预览公式、`psd_read.py` 读取侧、Schema 或原始图层字典；保存入口只转换写入值。

## 回归、真实回读与兼容性

[混合模式回归](../../tests/unit/test_psd_blend_modes.py) 共 34 项；测试内的 16 对预期表独立写明，不由生产映射或枚举遍历生成。

- 修复前 **18 failed / 16 passed**：16 个英文参数化用例失败，16 个中文用例通过；空白/回退用例因 `" multiply "` 错位失败；自动图层/组用例因间隔层与默认图像层错写 PASS_THROUGH 失败。修复后 **34 passed**。
- 逐项真实回读：16 对英文/中文均读出同名大写枚举；层名、opacity=181 与 RGBA 像素 `[255,0,0,127]` 保持不变。
- 回退与空白：`None`、空串、纯空白、`unknown`、`MULTIPLY`、`pass_through` 读为 NORMAL；`" multiply "` 读为 MULTIPLY，`" 滤色 "` 读为 SCREEN。
- 自动图层与批次组：默认路径生成 PNG+PSD 及两项 UI；顶层 `批次 1`、`批次 2` 为 PASS_THROUGH，子层 `item0`、`item1` 与 `space`、`图层4` 为 NORMAL；层序与 PNG 像素符合预期。
- 兼容性对照（隔离副本旧映射与当前实现各写一次）：16 个中文模式加 7 个边界值共 23 层的 PSD，层名、类型、顺序、混合模式、透明度与逐层 RGBA 完全一致；自动图层场景的 UI 与 PNG 像素完全一致，PSD 仅 `space` 与 `图层4` 两处混合模式由 PASS_THROUGH 修正为 NORMAL，批次组与子层模式不变。
- 缺依赖：[可选资源测试](../../tests/integration/test_optional_resources.py) 在屏蔽 pytoshop 等可选库时确认 59 个节点仍可注册，SavePSD 抛含 `pytoshop` 的中文 RuntimeError 且不产生 PSD/PNG。

## 反向变异

在隔离临时副本（`git archive HEAD` 加本轮固定实现与测试，未写项目工作区）验证：

| 状态 | 专项测试结果 |
|---|---|
| 当前实现 | **34 passed** |
| 恢复旧位置映射（使用基线 `core/psd_write.py`） | **18 failed / 16 passed**：16 个英文用例、空白/回退用例与自动图层/组用例失败，16 个中文对照仍通过 |

旧映射同时复现 16 个英文目标全部错位，确认英文用例能够识别回退，中文对照不受影响。

## 验证与剩余限制

- 全量 `.venv/bin/python -m pytest tests -q -rs`：**923 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 未安装 36 项）；`ruff check .` 通过；`openspec validate --all --strict` **10/10** 通过（6 份正式规格 + 4 个活动变更，本项仍为活动变更）；`tools/export_node_help.py` 无生成差异；交付清单已更新并验证；`git diff --check` 通过。
- 未操作用户 ComfyUI、未部署、未调用付费服务。Photoshop 中混合模式的实际显示与合成效果待用户按[手动验收清单](../手动验收清单.md)验证；PSD-D4、提示词队列与 LoadPSD 缓存保持未修复。本项任务 2.2 未勾选，未归档，待独立复核；未进入 Phase 4。

## 独立复核与正式归档（87434d6 后）

以下为独立复核方执行的证据，与本报告前文本轮自行执行的结果分开记录。

- 独立复核通过 `87434d6` 并批准正式归档；32 层真实 PSD 回读全部正确（16 对中英文模式），**144 项专项回归通过**，PNG、RGBA 像素、透明度、层序与 UI 等保持一致。
- 归档与最终验证：已勾选任务 2.2，并执行 `openspec archive fix-psd-blend-mode-mapping --yes`，归档至 [2026-12-17-fix-psd-blend-mode-mapping](../../openspec/changes/archive/2026-12-17-fix-psd-blend-mode-mapping/tasks.md)。正式 [node-package 规格](../../openspec/specs/node-package/spec.md) 仅新增 `PSD blend modes map by name` 要求（2 个场景），原有 17 项要求逐项保留且文本未变（合并后共 18 项）；其余正式规格未改，另外三个活动变更原样保留。归档后全量 `.venv/bin/python -m pytest tests -q -rs`：**923 passed / 172 skipped**（跳过仍为旧源码基线 136 项、colour-science 36 项）；Ruff 通过；`openspec validate --all --strict` **9/9 通过**（6 份正式规格 + 3 个活动变更）；`tools/verify_delivery.py --create` 与验证 **317 个文件通过**；`git diff --check` 通过；Schema 与生成帮助未变。
- 剩余限制：Photoshop 中混合模式的实际显示与合成效果、真实宿主画布与 PNG 预览按[手动验收清单](../手动验收清单.md)待用户手动验证；PSD-D4、提示词队列与 LoadPSD 缓存保持未修复，未进入 Phase 4。未操作宿主、未推送、未部署、未调用付费服务。
