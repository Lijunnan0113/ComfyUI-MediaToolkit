# 2026-12-17 Photoshop 工具模式校准

[返回报告](../验证报告.md) · [正式规格 PS-03](../../openspec/specs/photoshop-object-selection/spec.md#requirement-ps-03-原库调用与工作区) · [核心实现](../../core/photoshop_selection.py) · [回归用例](../../tests/unit/test_photoshop_selection.py)

## 现场与复现

原图 6570×4380，框 (1406,935,3760,2416) 按左、上、宽、高传入。现场请求的 `toolModeProfile` 为 null，`003-select-tool.json` 显示文档匹配，在 selecting-object-tool 阶段报 `TOOL_MODE_UNCONFIRMED`。用户校准的 Photoshop 26.5.0（26.5 (20250318.r.16 0a154be)）读回矩形 0、套索 1。该结果仅用于对照，不将其扩展为通用规则。

修复前，放入校准文件的 4 项回归均在检查调用参数时因缺少 `tool_mode_profile` 失败。修复后，缺文件沿用默认行为，有文件传递绝对路径。手动重排队重新检查路径，失败不自动重试，工作区清理不影响校准文件。路径为目录或无法取得文件状态时在写图前失败。

## 验证范围

- 原库 JSX 离线对照。在 Node.js 中运行 ps-select 0.1.3 的 `common.jsx` 工具模式校验函数，模拟 File 和日志中的应用标识。无配置复现同一错误，使用本机校准得到 `calibrated-profile`，模拟变更 build 后再次被拒绝。
- 原库 wheel 离线对照。使用临时目录、中文及空格路径，模拟 Windows 平台和 Worker 边界。实际调用 `select_by_bbox`，从生成的 `request.json` 读回 `toolModeProfile`，经原库选项还原、文件读取和配置字段校验。一次模拟 Worker 输出 8×6 灰度 PNG，回读 MASK 为 [1,6,8]、值 128/255，工作区清理后校准文件仍在。
- 固定 SDK 和 pytest。Photoshop 单元、集成及原生 Schema 共 149 项通过。全量 1194 项通过，172 项跳过（旧源码缺失 136，缺 colour-science 36），固定 SDK 弃用警告 520 条。Ruff、OpenSpec 严格校验和交付清单校验通过。
- 未启动 ComfyUI、Photoshop 或真实 Worker。实际鼠标框选、文档关闭、大图选区效果与缓存命中后的宿主行为待[专机验收](../手动验收清单.md#photoshop-对象选择)。
