# 2026-12-28 Gemini 图像尺寸适配离线验证

[返回验证报告](../验证报告.md) · [正式规格 GR-01～GR-06](../../openspec/specs/gemini-image-resize/spec.md) · [归档任务](../../openspec/changes/archive/2026-12-28-add-gemini-image-resize/tasks.md) · [节点帮助](../nodes/MediaToolkit_ResizeImageForGemini.md)

范围：`add-gemini-image-resize` 阶段 01～04 离线实现与回归、阶段 05A 正式规格与文档合并、阶段 05B 审核勘误与 wheel 声明校验，以及阶段 05C OpenSpec 归档与最终交付收尾（规格提交 `4482aa3`，实现提交 `2c35205`，归档至 [2026-12-28-add-gemini-image-resize](../../openspec/changes/archive/2026-12-28-add-gemini-image-resize/)，归档任务 17/17 完成）。实现见[核心计算](../../core/image_resize.py)与[节点入口](../../nodes/image/resize_image_for_gemini.py)，测试见[核心单元测试](../../tests/unit/test_image_resize.py)、[节点集成测试](../../tests/integration/test_resize_image_for_gemini.py)与[帮助导出回归](../../tests/unit/test_export_node_help.py)。

## 1. 上游来源、参考文件与改写范围

- **上游仓库与固定提交**：`ComfyUI-1hewNodes`（`https://github.com/1hew/ComfyUI-1hewNodes`），固定提交 `cf7e3d5`（完整哈希 `cf7e3d5465365f93d05afd82553aedefddf7db2f`，Apache-2.0 许可，原作者 `1hew <wangyihe1127@gmail.com>`，该提交下无 `NOTICE` 文件）。
- **参考文件**：
  - `nodes/image_resize/image_resize_gemini_31_flash_image.py`
  - `nodes/image_resize/image_resize_gemini_30_pro_image.py`
  - `utils/_image_ops.py`
- **本地改写与归属**：
  1. [core/image_resize.py](../../core/image_resize.py) 合并为单一有序表 `GEMINI_RESOLUTIONS`（同时提供选项与匹配候选），移除父类/子类继承、单档字符串往返与 `PRESET_ALIASES` 旧别名映射。
  2. 512 档 `3:2`、`4:3`、`3:4`、`2:3` 四项暂取 Google 官方文档与 Pydantic AI 一致值（`632×424`、`600×448`、`448×600`、`424×632`），不沿用上游 16 对齐值（`624×416`、`592×448`、`448×592`、`416×624`）。
  3. 用精确有理数比值比较 `Fraction(max(A, B), min(A, B))` 替代浮点对数差进行面积匹配，消除几何中点并列误差。
  4. 统一计算 `ResizeGeometry` 并同时用于图像和掩码，修复上游两项掩码配对与批量缺陷。
  5. 精简并严格化 `pad_color` 解析（移除单字母/短缩写与静默回退白色）；以周期三角形索引修复单像素反射轴死循环；双三次插值后立即截断到 `[0,1]` 再计算均色与补边。
  6. 直接从尺寸计算 GR-06 参考面积和源尺度宽高，避免分配临时源尺寸图像与掩码；`crop`/`pad` 的参考尺寸使用整数运算，`stretch` 和最终比例倍数按规格使用平方根与取整，源尺度两路均从完成后的主输出缩放。
  7. 保持无 ComfyUI 宿主导入的纯 PyTorch/Pillow 核心实现与统一中文 `ValueError` 校验。
  - 上游完整 Apache-2.0 许可文本与改写归属声明已随源码保存在 [ComfyUI-1hewNodes.LICENSE.txt](../../resources/licenses/ComfyUI-1hewNodes.LICENSE.txt) 与 [ComfyUI-1hewNodes.ATTRIBUTION.txt](../../resources/licenses/ComfyUI-1hewNodes.ATTRIBUTION.txt)。

## 2. 两项上游掩码缺陷的复现与修正

在独立离线环境中运行上游 `cf7e3d5` 节点（固定 `[0.5k] 512x512 (1:1)`，默认白色）复现了以下问题，并保留双输入软掩码对照：

| 复现输入 | 上游旧结果 | MediaToolkit 修正结果 |
|---|---|---|
| 仅输入 640×480 RGB 图像，`crop` | 主图 512×512，主掩码保持 640×480；接「遮罩质心裁剪」触发尺寸不一致报错，两张掩码均值 0.75 | 主图与主掩码均为 512×512，源尺度图与源尺度掩码均为 480×480，两掩码全为 1；与显式传入同尺寸全 1 掩码结果 `torch.equal` 完全一致，两对输出均可直接接入「遮罩质心裁剪」 |
| 仅输入 `[2,480,640]` 全 1 / 全 0 掩码，遍历 `crop`、`pad`、`stretch` | 四输出批量呈 `1、2、1、2`（配套图像批量写死为 1） | 四输出批量均为 2；主掩码与源尺度掩码中心值按序为 1、0；配套 RGB 纯色图按指定颜色或默认白色生成，两对输出接入「遮罩质心裁剪」均保持 `B=2` 与逐像素精确值 |
| 对照：黑白两帧配 0.75、0.25 软掩码，遍历三种变换 | 四输出均保留 2 帧，中心掩码保持 0.75、0.25 | 保持逐帧对应、软掩码数值及 `pad` 补边区严格为 0；全零掩码保持全 0 |

## 3. 56 个固定尺寸与 7 个自动选项验证

- 核对 `GEMINI_RESOLUTIONS` 56 项尺寸与 GR-02 表格顺序、标签唯一性（`PRESET_OPTIONS` 共 63 项：7 个自动选项在前，56 个固定项在后）。
- 56 项固定预设逐项命中精确宽高；将表内全部 56 个尺寸作为源输入经 `auto`、对应单档及所含双档匹配均返回自身。
- 校验 `auto` 档位边界（1×1 至 10000×10000）、单档/双档范围、`2050×1000`（`auto (1k)` 0.02 容差内面积更近选 `1584×672`）与 `2000×1000`（超出容差选 `1376×768`），以及横竖图与极端比例样例。
- 拒绝旧 512 对齐值（`624x416`、`592x448`、`448x592`、`416x624`）、别名、带空白标签与非法尺寸类型。

## 4. 面积几何中点浮点误差与 Fraction 修复

- 在 `auto`（2k/4k 几何中点 `4096×2048`）及 `auto (1k | 2k)`（4:3 几何中点 `1680×1280`、3:4 几何中点 `1280×1680`）及双档跨度中点（`2752×768`、`5504×1536`）等精确中点处，浮点 `abs(ln(A) - ln(B))` 易受舍入偏差破坏先出现者胜出规则。
- 改用单调等价的精确有理数比值 `Fraction(max(area_a, area_b), min(area_a, area_b))` 比较后，所有几何中点及 ±1 邻域均精确按预期稳定择优与并列取先。

## 5. crop、pad、stretch 与源尺度计算

- 验证 `crop` 居中内切（含奇数余量左/上整除、右/下余 1、Python `round` 与最小边 1）、`pad` 等比居中有效区（640×480→512×384 位于行 `[64,448)`）及 `stretch` 全源矩形映射。
- 验证同环境 CPU `float32` 双三次插值（`align_corners=False`）与独立参考计算逐项满足 `atol=1e-6, rtol=0`，高对比阶跃边界过冲在主输出与源尺度输出中均已截断至 `[0,1]`；`float16`/`bfloat16`/`float32`/`float64` 输入统一返回 `float32` 并保留输入所在设备，输入张量零原地修改。
- 验证 GR-06 源尺度样本：640×480→512×512 在 `crop`/`pad`/`stretch` 下分别得到 `480×480`、`640×640`、`554×554`；1920×1080→1376×768 `crop` 精确使用约分比例 `43:24` 得到 `1935×1080`；并通过 1px 高频棋盘格确认源尺度结果从已完成的主输出再次缩放，而非直接对原图重裁剪。

## 6. 补边模式、透明通道、镜像与单像素边界

- 覆盖灰度 `0～1`、逗号 RGB（0～1 与 0～255 分界）、`#RGB`/`#RRGGBB`、Pillow 颜色名、`edge`、`average`、`extend`、`mirror`、`transparent` 与空字符串；验证仅在实际消费颜色的路径才解析 `pad_color`（有图像的 `crop`/`stretch` 忽略非法颜色串，有图像的 `pad` 与纯掩码路径拒绝非法颜色）。
- 验证多帧下 `edge`（各边逐通道均值）与 `average`（缩放夹紧后内容区均值）逐帧独立计算不跨帧平均；`mirror` 多周期反射与 `1×512`/`512×1` 单像素轴无死循环并重复该像素；RGB 选择 `transparent`/空串输出 RGBA（补边透明黑，内容 alpha=1），半透明 RGBA 在常量补边下保留内容区 alpha 并令补边 alpha=1；更换任意补边颜色与模式均不改变输出掩码。

## 7. 固定 SDK 节点 Schema、批次与下游联调

- 固定 SDK `08ff3c11` 下验证 `ResizeImageForGemini` 的 `define_schema()`、`FINALIZE_SCHEMA()`、`GET_NODE_INFO_V1()` 与 `EXECUTE_NORMALIZED()`：端口顺序、类型、默认值、63 项 `preset_size`、3 项 `fit`、中文说明与提示、`is_output_node=False`、`is_input_list=False`、`not_idempotent=False`、`hidden=[]`、无 `fingerprint_inputs`。
- `ResizeImageForGemini.execute` 在仅图像、仅掩码、图像与掩码配对、透明补边及缺输入/维数失配/非法参数等场景下与核心函数及校验规则完全一致。
- 两次独立单图（明显不同色块与非对称标记 + 不同软掩码）与一次 `B=2` 张量批次执行经 `torch.equal` 验证逐帧完全一致，无丢帧、串色、换序或跨次状态残留。
- 缺陷 A、B 的两组输出直接送入 `CropImageByMaskCentroid.execute(..., "1:1", 1, 1, 1.0)` 验证真实联调通过。

## 8. Markdown 默认值竖线转义缺陷及修复

- **复现**：旧版 [tools/export_node_help.py](../../tools/export_node_help.py) 仅转义 `tooltip` 中的 `|`，未处理默认值。对于默认值为 `auto (2k | 4k)` 的 `preset_size` 输入，生成行 `| preset_size | COMBO | auto (2k | 4k) | ... |` 被解析为 5 个单元格，与 4 列表头错位。
- **修复**：在 [tools/export_node_help.py](../../tools/export_node_help.py) 中提取 `_escape_markdown_cell` 并同时应用于输入表默认值和 `tooltip` 列；导出后的 [MediaToolkit_ResizeImageForGemini.md](../nodes/MediaToolkit_ResizeImageForGemini.md) `preset_size` 行输出 `| preset_size | COMBO | auto (2k \| 4k) | ... |`（4 个单元格），而 [schema_manifest.json](../../resources/schema_manifest.json) 与运行时 Schema 保持未转义原串 `'auto (2k | 4k)'`。

## 9. 注册表、迁移映射与导出稳定性

- `extension.NODE_CLASSES` 与 `get_node_list()` 均包含 **61** 个唯一注册 ID，差集相对于 58 项 [node_manifest.json](../../resources/node_manifest.json) 恰为 `MediaToolkit_GenerateImageByAPI`、`MediaToolkit_PhotoshopObjectSelection`、`MediaToolkit_ResizeImageForGemini`。
- 运行 `.venv/bin/python tools/export_node_help.py` 两次，全部导出文件逐字节一致；[schema_manifest.json](../../resources/schema_manifest.json) 原有 60 条记录与基准逐条相等，原有 60 份 `docs/nodes/*.md` 与[节点迁移映射](../节点迁移映射.md)保持不变。
- `test_optional_resources.py` 子进程冷启动屏蔽全部可选库后仍完整注册 61 个节点且导入期零次可选依赖尝试。
- **离线 wheel 与交付清单（05B 阶段，实现提交 `2c35205`）**：在 `pyproject.toml` 的 `[tool.setuptools.package-data]` 中补充 `"resources/licenses/*.txt"` 后，在临时目录副本执行 `.venv/bin/python -m build --wheel --no-isolation` 构建 `comfyui_mediatoolkit-0.1.0-py3-none-any.whl`（共 170 个条目，未包含 `tests/` 或 `.agents/`，且未在仓库写入构建产物）；经 `zipfile` 核对，`mediatoolkit/resources/licenses/ComfyUI-1hewNodes.LICENSE.txt`（11357 字节）与 `mediatoolkit/resources/licenses/ComfyUI-1hewNodes.ATTRIBUTION.txt`（2164 字节）连同 `core/image_resize.py`、`nodes/image/resize_image_for_gemini.py`、`docs/nodes/MediaToolkit_ResizeImageForGemini.md`、`resources/schema_manifest.json` 均存在且与源码逐字节一致。[交付清单](../../resources/delivery_manifest.json)由 381 项更新为 **388** 项（新增 `core/image_resize.py`、`nodes/image/resize_image_for_gemini.py`、`openspec/specs/gemini-image-resize/spec.md`、`docs/nodes/MediaToolkit_ResizeImageForGemini.md`、`docs/验证记录/Gemini图像尺寸适配.md` 及两份上游许可/归属声明共 7 项，0 项删除），`.venv/bin/python tools/verify_delivery.py` 校验通过。
- **OpenSpec 归档与最终清单收尾（05C 阶段）**：使用 `openspec archive add-gemini-image-resize --skip-specs -y` 归档至 [2026-12-28-add-gemini-image-resize](../../openspec/changes/archive/2026-12-28-add-gemini-image-resize/)，原活动变更目录 `openspec/changes/add-gemini-image-resize/` 已移除，归档目录完整包含 `proposal.md`、`design.md`、`tasks.md`（17/17 完成）、`specs/gemini-image-resize/spec.md` 与 `specs/node-package/spec.md`，历史增量与 `proposal.md`、`design.md` 未作修改；`openspec/specs/` 下全部 8 份正式规格与归档前逐字节一致。归档后重建并校验 [交付清单](../../resources/delivery_manifest.json)，最终覆盖保持 **388** 项（移除 5 条旧活动变更路径并纳入 5 条对应归档路径，核心、节点、帮助、Schema 与上游声明等冻结摘要均保持不变）。

## 10. 执行环境、测试结果、跳过项与未验证范围

### 本工作区实际执行结果（05C 归档后）

- **运行环境**：Linux x86_64，Python 3.15.3，torch 2.15.0+cu132，NumPy 2.5.3，Pillow 12.3.0，OpenCV 5.0.0，固定 SDK `08ff3c11`（无 Node.js、无 `MEDIATOOLKIT_LEGACY_SOURCE`、无可选库 `colour`）。
- **定向验证（05B 阶段实测；05C 未修改实现与测试源码，并在归档后重跑全量 `pytest`）**：`test_image_resize.py` **313 passed**、`test_resize_image_for_gemini.py` **12 passed**、`test_export_node_help.py` **2 passed**、`test_native_schemas.py` **7 passed**、`test_optional_resources.py` **1 passed**、`test_workflow_surface_baseline.py` **6 passed**、`test_psd_upload.py` **10 passed**。
- **全量离线验证（05C 归档后实测）**：`.venv/bin/python -m pytest tests -q -rs` 执行 **1511 passed, 179 skipped, 507 warnings**；跳过项为缺少 `node` 的前端测试 7 项、缺少 `MEDIATOOLKIT_LEGACY_SOURCE` 的旧源码对照测试 136 项、缺少可选色彩库 `colour` 的测试 36 项；507 条警告来自固定 SDK `comfy_api/internal/__init__.py:143` 的 `asyncio.iscoroutinefunction` 弃用提示。
- **静态、规格与交付检查（05C 归档后实测）**：`.venv/bin/python -m ruff check .` 通过；`openspec validate --all --strict` 全部通过（**8 passed, 0 failed**，不再包含 `change/add-gemini-image-resize`）；`git diff --check` 无输出；`.venv/bin/python tools/verify_delivery.py` **388** 项通过。

### 独立审核与各阶段的 OpenSpec 校验

在含 Node.js 的 CPU 环境中，05B 实现提交和 05C 归档提交的全量 `pytest` 均为 **1518 passed, 172 skipped, 508 warnings**，Ruff 均通过。该环境额外运行了开发环境跳过的 7 项前端测试。

独立审核分别从三个提交导出源码，在临时目录运行 `openspec validate --all --strict`。校验范围包括正式规格和活动变更，已归档的变更不再计入。

| 提交 | 正式规格 | 活动变更 | 严格校验 |
|---|---:|---:|---|
| `4482aa3` 规格提交，增量尚未合并 | 7 | 1 | 8 passed, 0 failed |
| `2c35205` 阶段 05B，正式规格已合并 | 8 | 1 | 9 passed, 0 failed |
| `3c254d3` 阶段 05C，变更已归档 | 8 | 0 | 8 passed, 0 failed |

固定 SDK `execution.py` 的列表调度与双帧张量批次执行结果逐像素一致，两对输出均可接入「遮罩质心裁剪」。旧导出器将含竖线的默认值拆开，导致表格出现 5 列。阶段 04 修复转义后表格恢复为 4 列，全部 63 份导出产物重复生成后逐字节一致。

### 未验证范围（待用户手动验收）

- 真实 ComfyUI 宿主加载、画布检索、E-08 分类配色、保存/重载往返及真实 GPU（CUDA）执行与实际工作流往返。
- 512（`0.5k`）档四项暂定尺寸（`3:2` `632×424`、`4:3` `600×448`、`3:4` `448×600`、`2:3` `424×632`）及全部 56 项预设在真实 Gemini 3.1 Flash Image 原始回包中的校验（未调用付费 API）。见[已知问题](../已知问题.md#流程与图像)与[手动验收清单](../手动验收清单.md#gemini-图像尺寸适配)。

## 11. 掩码采样与半像素取整

2026-12-28 在 Linux、Python 3.15.3、PyTorch 2.15.0+cu132 的 CPU 上复查 `2c7a6cf`。按规格提交 `466f75a` 更新[核心回归](../../tests/unit/test_image_resize.py)与[节点联调](../../tests/integration/test_resize_image_for_gemini.py)。以下列号从 0 开始。

| 场景 | 修复前 | 修复后 |
|---|---|---|
| 768×768 列 122 的白线与掩码，默认适配后接质心裁剪 | 主掩码只保留列 326、327，源尺度掩码全 0，裁剪遗漏目标 | 主掩码覆盖列 325～327，源尺度掩码仅列 122 有效，0.25 倍裁剪保留白线 |
| 1536×1536 列 301 的白线及 0.75 软掩码缩至 512×512 | 图像有线，掩码丢线 | 三种适配方式均保留目标列 100 的白线和 0.75 掩码 |
| 480×720 列 30 的掩码拉伸到 424×632 | 旧采样落到目标列 27，另试 `nearest-exact` 时丢线 | 目标列 26 取源列 30 |
| 1920×1372 裁切至 600×448，源和目标同时转置后复测 | 裁切宽度 1837，转置后高度 1838 | 1837.5 两个方向都取 1838 |
| 768×432 补边至 424×632，3584×840 补边至 4128×1024 | 内容高度分别为 239、967 | 238.5 取 238，967.5 取 968 |

[核心计算](../../core/image_resize.py)以整数索引定位目标像素中心所在的源像素区间，主掩码与源尺度掩码走同一条路径。图像仍用双三次插值，边缘灰度可能跨越最近邻的选区边界。核对位置时使用独立的双精度中心坐标和已知标记。缩小图像时，未被采样中心命中的细节仍可能消失。裁切和补边用 `Fraction` 保留精确比例至最终取整。

- 旧实现运行更新后的专项测试，8 个新增用例和 2 个改用独立参考值的既有用例失败，323 项通过。修复后全部 333 项通过。全量离线测试 1526 项通过、172 项跳过、508 条警告。缺少旧源码跳过 136 项，缺少 `colour` 跳过 36 项。
- 另用 34 种源宽与预设中的 52 种不同目标宽交叉核对。当前 CPU 环境的 `nearest-exact` 有 74 组至少一列偏离中心公式，整数索引全部 1768 组相符。用整数商余数独立核对 29568 组裁切与补边几何，全部一致。
- 61 个节点的 Schema 仅本节点两个源尺度输出提示变化。重复导出的 63 份文件逐字节一致。补边仍按 GR-06 计算外接画布，输入与目标的宽高比差异过大时可能占用大量内存。未实际分配极端画布。
- 固定 SDK 下执行了节点和质心裁剪。未操作真实宿主、GPU 或 Gemini 服务，远端尺寸的验证范围沿用第 10 节。
