# Node Package Specification — 变更增量（2026-12-14-savepsd-no-preview-on-custom-path）

## MODIFIED Requirements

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
