# Change: 多维度代码审查与缺陷修复

## Why

用户要求全面代码审查（代码洁癖）。以 5 维度并行审查 + 对抗验证执行（bugs / silent-failures / security / consistency / maintainability），共 30 项发现，按 `docs/重构方案.md` §5 纪律处置：先复现、再修复、配回归测试；协议依赖项登记暂缓。

## What Changes

- 修复（14 项，均带复现与回归测试）：
  - convert_workflow API 分支外接 `linearize_gamma` 连线被静默丢弃
  - `parse_rgb_values` 坏行静默跳过导致色块目标错位
  - CUDA float16 软掩码 `cv2.resize` 崩溃
  - 相同小掩码（contourArea≤10）相似度误报 80 分
  - LA（灰度+alpha）TIFF 在 LoadRGBAImage 与 Logo 加载中 alpha 丢失
  - 负坐标框在无图像画布路径产生负维度崩溃
  - 轮询/缓存/字体三处日志与异常宽度；死代码 4 处；重复实现合并（rgb_u8 转发）；display_name 误标；说明矛盾 2 处
  - 测试宿主隔离修复（schema_manifest 混入测试残留）
- 登记暂缓（6 项，见 `docs/视频验证说明.md`）：空响应轮询、重定向转发 Authorization、下载大小上限、SSRF 面、API key 控件持久化、VIDEO URL 直传供应商
- 按设计保持（非缺陷）：smart_crop 偶数化比例（UNCERTAIN，旧契约行为）、user_folder 任意路径、BiRefNet exec_module、色卡检测回退、金字塔双实现

## Impact

- 受影响 specs：`workflow-conversion`（MODIFIED：外接连线拒绝）、`node-package`（MODIFIED：参数校验/日志一致性）、`h3-video`（ADDED：登记的安全限制要求）
- 数值语义：大掩码路径逐字节不变；小掩码场景按 §5 缺陷流程登记后修正（80→100）
- 测试总数 264 → 275 通过
