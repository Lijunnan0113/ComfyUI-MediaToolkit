# Change: 保存PSD文件支持自定义输出路径

## Why

用户需要把 PSD 直接保存到 Windows 共享盘（`\\NAS\share`）、盘符路径（`D:\PSD输出`）或其他任意位置。当前 `filename_prefix` 的子目录被官方 `folder_paths.get_save_image_path` 强制限制在宿主 output 目录内。参照 LayerStyle_Advance 的 SaveImagePlus V2（`py/save_image_plus.py` custom_path 模式：非空即 `os.makedirs` + 直接写盘，无白名单），用户确认采用**方案 1（完全放开）**：路径由使用者自担，与读取侧（LoadPSD 任意路径）对称。

## What Changes

- `MediaToolkit_SavePSD` 新增可选 STRING 输入 `output_path`（显示名「输出路径」，默认空）：
  - 留空 = 现状不变（宿主 output 目录 + `get_save_image_path` 越界校验保留）；
  - 非空 = 绕过 output 约束：`os.path.normpath` 后直接使用，目录不存在时创建，失败抛中文 `ValueError`；
  - 支持 `%date`（YYYY-MM-DD）与 `%time`（HH-MM-SS）变量替换，与 SaveImagePlus 一致；
  - 多批次递归保存共用同一路径；
  - PNG 预览与 PSD 同目录；UI 返回的 subfolder 相对于该路径根，下载按钮 `/view` 仅对宿主 output/temp 内文件有效——自定义路径下前端下载按钮不可用（提示用户从目标路径直接取文件），属已知限制，写入 tooltip 与验证报告。
- 契约测试：该输入为新增可选输入，V1 契约无对应旧字段——按 node-package 规格既有例外机制在 `test_native_schemas.py` 中将 `output_path` 列入新增输入豁免清单。
- `docs/nodes/MediaToolkit_SavePSD.md`、`resources/schema_manifest.json` 由生成器再生。

## Impact

- 修改：`nodes/psd/save_psd.py`、`tests/integration/test_native_schemas.py`（新增输入豁免）、`tests/unit/test_psd_nodes.py`（新增行为用例）、生成文档两份。
- 安全边界变化：非空 `output_path` 时可写宿主任意可创建路径——与 LoadPSD 读取侧一致，用户 2026-12-13 明确选择方案 1 并知悉风险。
- 待用户宿主验证：真实共享盘/盘符写入、`%date`/`%time` 替换、下载按钮在自定义路径下的行为。
