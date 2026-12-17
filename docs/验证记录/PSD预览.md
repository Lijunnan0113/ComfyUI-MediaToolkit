# 2026-12-16 PSD-D1 预览只读输入修复

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。

范围：`fix-psd-preview-mutation`（NB-05，已归档，见[任务清单](../../openspec/changes/archive/2026-12-16-fix-psd-preview-mutation/tasks.md)与[规格增量](../../openspec/changes/archive/2026-12-16-fix-psd-preview-mutation/specs/node-package/spec.md)）。基线 `85b2b99`（设计、提案、任务与规格增量同提交），生产代码实现提交 `f8d2697`（`fix: 隔离 PSD 预览对共享输入张量的写入`），重叠共享视图测试补强与归档见 `git log` 后续本地提交。规格增量在实施前核对无遗漏，未再次修订。只修改 [core/psd_write.py](../../core/psd_write.py) 的预览路径与[保存基线测试](../../tests/unit/test_psd_save_baseline.py)；节点接口、Schema、注册、混合模式、来源合并、计数器、自定义路径与失败残留保持基线。

## 根因与实际影响

- CPU 张量的 `.cpu().numpy()` 与输入共享内存（探针测得 `np.shares_memory(...) == True`，返回可写视图）。旧 `render_preview` 通过 `bg_np_preview[:, :, 3] *= opacity / 100` 与 `img_np[:, :, 3:] *= mask_np` 原地写入背景不透明度与图层掩码。默认输出目录保存因此累计修改调用方 RGBA 张量的 alpha；同一张量先写 PSD 再渲染预览，第二次保存的 PSD 也会读入被第一次预览改过的 alpha。自定义输出路径跳过预览，不触发该修改。
- 修复只写预览临时数组：3 通道展开结果本身是新数组；4 通道仅在背景不透明度非 100% 或图层带掩码时复制一份预览数组再就地乘 alpha，无缩放的 4 通道输入不复制，避免无条件复制整批大图。PSD 编码仍用显式掩码替代原 alpha（无掩码保留原 alpha），PNG 预览仍乘原 alpha 与掩码/背景不透明度；非浮点 4 通道背景在 opacity 100 的基线 dtype 转换错误路径保留，且同样不写输入。

## 修复前后数值与输入快照

离线探针使用 Python 3.15.2、torch 2.15.0 CPU、NumPy 2.5.3、pytoshop 1.2.1、psd-tools 1.28.0、Pillow 12.3.0，经真实临时目录写盘后用 PIL 与 `psd-tools` 回读。

| 样例（同一输入对象连续保存两次，默认输出目录） | 修复前 | 修复后 |
|---|---|---|
| 纯红 RGBA 背景，原 alpha=1，不透明度 50% | 输入 alpha `1 → 0.5 → 0.25`；PNG 像素 `[255,0,0,127] → [255,0,0,63]`；PSD 背景层 RGBA `[255,0,0,255] → [255,0,0,127]`（第二次读入已改输入），opacity 127 | 输入 alpha 保持 1；两次 PNG 均为 `[255,0,0,127]`；两次 PSD 均为 `[255,0,0,255]`、opacity 127；自定义目录仅写 PSD 且输入不变 |
| 白色 RGBA 图层，原 alpha=1，mask=0.5，opacity=255 | 输入 alpha `1 → 0.5 → 0.25`；PNG 像素 `[255,255,255,127] → [255,255,255,63]`；PSD 层 alpha 均 127 | 输入图像与 mask 不变；两次 PNG 均为 `[255,255,255,127]`；两次 PSD 均为 `[255,255,255,127]` |
| 白色 RGBA 图层，原 alpha=0.5，mask=0.5，opacity=255，无背景 | 输入 alpha `0.5 → 0.25 → 0.125`；PNG alpha `63 → 31`；PSD alpha 均 127 | 输入 alpha 保持 0.5；两次 PNG alpha 均 63；两次 PSD alpha 均 127（掩码替代原 alpha） |
| 非均匀 mask `[[0,0.25],[0.5,1.0]]` | 输入 alpha 被改为 `[[0,0.25],[0.5,1.0]] → [[0,0.0625],[0.25,1.0]]`；PNG alpha `[[0,63],[127,255]] → [[0,15],[63,255]]` | 输入图像与 mask 不变；两次 PNG alpha 均 `[[0,63],[127,255]]`；PSD 层 RGB 全白、alpha `[[0,63],[127,255]]`，逐像素核对 |
| 通过 image 端口传入共享 RGBA 批次 `[2,2,2,4]` 与 mask 0.25/0.75 | 输入 alpha 被改为 `[0.25,0.75] → [0.0625,0.5625]`；PNG 像素 `[255,255,255,207] → [255,255,255,150]` | 输入批次与 mask 不变；两次 PNG 均为 `[255,255,255,207]`；PSD 两层 alpha 191、63 |
| 两层共用 `[2,2,2,4]` 底层存储的不同视图，各自非均匀 mask | 底层 alpha 被各层 mask 覆盖并再次相乘；两次 PNG alpha 序列不同 | 底层张量、consumer 视图与 mask 不变；两次 PNG 与逐层独立副本对照及手算预期逐像素一致 |

## 失败回归与反向变异

- 原实现上新增/替换的 8 条缺陷回归失败、1 条无缩放对照通过（保存基线文件 `8 failed / 29 passed`，共 37 项）；`f8d2697` 修复后保存基线文件 `37 passed`，PSD 保存与节点相关专项 `79 passed`（复核补强后的 39 项见下节）。
- 隔离副本恢复背景原地乘法：`test_preview_keeps_shared_rgba_background_unchanged_across_runs` 与 `test_preview_rgba_views_are_read_only_and_copied_only_when_scaled` 失败（`2 failed / 35 passed`）。
- 隔离副本恢复图层原地乘法：`7 failed / 30 passed`，失败项为 6 条掩码图层回归与 `test_preview_rgba_views_are_read_only_and_copied_only_when_scaled`：`test_preview_keeps_shared_rgba_layer_image_and_mask_unchanged_across_runs`、`test_preview_multiplies_original_alpha_while_psd_replaces_it_with_mask`、`test_preview_nonuniform_mask_leaves_image_mask_and_repeated_pixels_stable`、`test_aliased_layer_views_match_independent_control_and_remain_unchanged`、`test_aliased_layer_preview_failure_propagates_and_preserves_inputs_and_psd`、`test_preview_through_image_port_keeps_shared_rgba_batch_and_masks_unchanged`。未变异副本 `37 passed`。
- 补充变异验证：4 通道转换改为无条件复制时 `test_preview_rgba_views_are_read_only_and_copied_only_when_scaled` 失败（`1 failed / 36 passed`，复制计数 `1 != 0`）；恢复背景原地乘法（含事后恢复写法）在只读视图上 `ValueError: output array is read-only`，同一测试失败。只读视图测试直接调用 `render_preview`，在背景不透明度 100/50、无遮罩/有遮罩四种路径核对复制次数 `0/1/0/1` 与输出像素；非浮点 4 通道背景在 opacity 100 的基线 `TypeError` 失败路径由 `test_preview_preserves_baseline_error_for_non_float_rgba_background` 锁定。
- 模拟 PNG 写入失败用例传播原 `OSError` 对象并只尝试写入一次（`png_calls == [1]`）、保留已写出的可读 PSD、无 PNG 残留且输入不变；真实文件回读覆盖重复保存计数器 `_00001_`/`_00002_`、UI 顺序、自定义路径无 PNG、无掩码 PSD alpha 127、PSD 层序/bbox/opacity/像素一致。

## 独立复核与重叠共享视图补强

- 独立复核结论：`f8d2697` 生产代码修复通过，未发现阻断性缺陷；发现共享视图回归测试盲区：原 `_aliased_layer_views` 使用 `shared[0]` 与 `shared[1]`，虽同属一个底层存储但像素区域不重叠，按输入内存地址复用预览临时数组的错误实现仍可通过全部 37 项保存基线测试。
- 测试补强：`shared_rgba_views` 夹具参数化 `separate`/`overlap`；`overlap` 用 `shared[:1].expand_as(shared)` 让两个不同 UID、位置与非均匀掩码的图层引用完全相同的 RGBA 像素区域，并以 `np.shares_memory` 明确断言输入重叠关系（`separate` 保留原非重叠视图对照）。正常保存使用同一对象连续保存两次，逐像素核对两份 PNG、独立副本对照与手算预期，并通过 `psd-tools` 对照两份 PSD 与独立副本；PNG 写入失败测试同步覆盖重叠视图，核对底层存储、消费者视图和掩码不变、已写 PSD 保留且原异常传播。保存基线文件由 37 项增至 39 项。
- 隔离副本反向变异：构造按 `data_ptr()` 复用已被前一个图层掩码修改的预览临时数组的错误实现（未进入正式项目）。在 `f8d2697` 原测试文件上 **37 passed**（证实漏报）；在新测试文件上 **1 failed / 38 passed**，失败项为 `test_aliased_layer_views_match_independent_control_and_remain_unchanged[overlap]`（左块 alpha 变为 `63,63,47,191` 而非 `63,127,191,255`）。正确实现在保存基线文件 **39 passed**，全量 **829 passed / 172 skipped**。

## 验证与跳过

全量 `.venv/bin/python -m pytest tests -q -rs`：829 通过 / 172 跳过。跳过原因为旧源码基线目录缺失 136 项、colour-science 未安装 36 项，均为既有前置条件。`.venv/bin/python -m ruff check .` 通过；`openspec validate --all --strict` 11 项通过（6 份正式规格 + 5 个剩余活动变更）；`python tools/verify_delivery.py --create` 与 `python tools/verify_delivery.py` 通过；`git diff --check` 通过。Schema、帮助、注册、迁移映射未改，无需重导出帮助。正式规格仅合并 NB-05，其余需求与五个活动变更保持原样。

剩余限制：未操作用户 ComfyUI/真实宿主，未验证 Photoshop 回读、浏览器预览或大图内存峰值；本项只修复 PSD-D1，PSD-D2 至 PSD-D4、提示词队列与 LoadPSD 缓存仍保留原状态。真实宿主中的连续保存表现按[手动验收清单](../手动验收清单.md)待用户手动验证。
