# Tasks

## 1. 规格

- [x] 1.1 proposal.md + tasks.md + specs 增量（node-package MODIFIED + ADDED）
- [ ] 1.2 规格提交（openspec validate --strict 通过后提交）

## 2. B0 linear_correct 方向修复（用户批准的行为变更）

- [ ] 2.1 修改 `core/color.py` `linear_correct`：改为 `np.linalg.lstsq(pixels_t, pixels_r)` 最小二乘方向
- [ ] 2.2 独立复现（50000 相关样本对照，MAE 正确解 vs 旧实现）存档于审查报告 B0 段
- [ ] 2.3 重新生成 `tests/fixtures/color_baseline.npz` 的 `calibrate_linear_correct_*`（seed=20261009，reference/target/mask 输入不变）；更新 `color_baseline.json` 登记条目
- [ ] 2.4 回归测试：新增方向正确性用例（r = t @ W + 噪声时输出对参考统计的 MAE 显著低于恒等映射）

## 3. B1–B4 退化输入守卫（§5 缺陷修复）

- [ ] 3.1 B1 `solve_white_balance` 近零块排除 + 全零标准值/全块无效报错 + 回归测试
- [ ] 3.2 B2 `match_neutral_colors` 源中性区亮度下限 + 回归测试
- [ ] 3.3 B3 `audio_api_item` 声道数校验 + 回归测试（mono/stereo 正常路径不变）
- [ ] 3.4 B4 `smart_crop` MASK/IMAGE 尺寸批量一致性校验 + 回归测试；同步修正 test_tiny_crop 中错配断言

## 4. B5–B6 测试覆盖（无行为变更）

- [ ] 4.1 B5 不依赖 colour 的基函数顺序校验用例（D-C03 顺序 RG,GB,RB 逐列锁定）
- [ ] 4.2 B6 detect_chart_quad 主路径 + 回退路径用例（detect_chart=True 默认路径）

## 5. 验证与归档

- [ ] 5.1 全量 pytest + Ruff + verify_delivery 通过
- [ ] 5.2 `docs/验证报告.md` 处置表更新；`docs/代码审查报告-2026-12-11.md` B0–B6 状态标注
- [ ] 5.3 归档 change 至 `openspec/changes/archive/2026-12-11-ecc-review-blockers/`
- [ ] 5.4 用户宿主复核受影响节点实际行为——待用户手动验证
