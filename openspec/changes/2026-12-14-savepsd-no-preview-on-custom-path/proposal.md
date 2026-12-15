# Change: 保存PSD文件在自定义输出路径下不再生成PNG预览

## Why

用户宿主实测：单张预览 PNG 超过 50MB 时，运行几次后 ComfyUI 前端网页卡顿。根因是 `MediaToolkit_SavePSD` 每次执行都无条件用 `render_preview` + `save_preview_png` 在输出目录合成并写入一张与画布等大的 PNG（`nodes/psd/save_psd.py` `_save_single`），且把该 PNG 作为 `images` 第一项返回给前端；画布越大、图层数越多，PNG 越大，前端累积渲染的预览图越多，卡顿越明显。

用户 2026-12-14 决定按方案 A 处理：自定义 `output_path` 非空时不生成 PNG 预览，只写 PSD。留空时维持现状（宿主 output 目录 + PNG 预览 + `/view` 下载）。

## What Changes

- `MediaToolkit_SavePSD` 在 `output_path` 非空时：`_save_single` 跳过 `render_preview`/`save_preview_png`，不渲染画布、不写 PNG；UI `images` 仅包含 PSD 条目（供前端定位输出），`psd_filename`/`subfolder` 不变。
- `output_path` 留空时：行为与现状一致，仍生成 PNG 预览并与 PSD 同目录。
- 多批次（`_execute_batched`）沿用同一规则：自定义路径下每批只写 PSD。
- 不新增输入参数，不改变节点 Schema、输入顺序、默认值与契约 fixture。
- 更新节点 `description`/`output_path` tooltip，说明自定义路径不生成预览。
- 更新验证报告小节（三态标注）。

## Impact

- 修改：`nodes/psd/save_psd.py`、`tests/unit/test_psd_nodes.py`（自定义路径用例断言无 PNG、留空用例断言有 PNG）、`docs/nodes/MediaToolkit_SavePSD.md` 与 `resources/schema_manifest.json`（再生）、`docs/验证报告.md`。
- 行为变化仅限 `output_path` 非空的分支；旧契约 fixture 与 `test_native_schemas.py` 豁免清单不受影响（无新增输入）。
- 已知限制不变：自定义路径下前端「下载PSD」按钮不可用（`/view` 仅服务宿主 output/temp）。
- 待用户宿主验证：大图工作流连续运行的前端流畅度。
