# Tasks

## 1. 规格

- [x] 1.1 proposal.md + tasks.md + specs 增量（node-package MODIFIED + ADDED）
- [x] 1.2 规格提交（openspec validate --strict 通过后提交，45cbf1f）

## 2. B0 linear_correct 方向修复（用户批准的行为变更）

- [x] 2.1 修改 `core/color.py` `linear_correct`：改为 `np.linalg.lstsq(pixels_t, pixels_r)` 最小二乘方向
- [x] 2.2 独立复现（50000 相关样本，修复后 MAE 1.5 vs 恒等映射 45.0）；复现证据存审查报告 B0 段
- [x] 2.3 重新生成 `tests/fixtures/color_baseline.npz`（seed=20261009，输入张量不变；`calibrate_linear_correct_*` 三组 + B1/B2 移除 eps 后的 `white_matrix/white_samples/white_debug/neutral_matched/neutral_gains`）；`color_baseline.json` 登记 `linear_correct_direction_fix` 条目
- [x] 2.4 回归测试 `test_linear_correct_solves_target_to_reference_direction`（r = t @ W + 噪声时 MAE < 恒等/5）

## 3. B1–B4 退化输入守卫（§5 缺陷修复）

- [x] 3.1 B1 `solve_white_balance` 近零块排除（logger.warning）+ 全块无效/全零标准值 ValueError + 回归测试 ×2
- [x] 3.2 B2 `match_neutral_colors` 源中性区亮度下限（< 1/255 线性值 ValueError）+ 回归测试
- [x] 3.3 B3 `audio_api_item` 声道数 ∈ {1,2} 校验 + 回归测试（mono/stereo 正常路径不变）
- [x] 3.4 B4 `smart_crop` MASK/IMAGE 尺寸批量一致性校验 + 回归测试；`test_tiny_crop` 掩码批量同步修正（1→2）

## 4. B5–B6 测试覆盖（无行为变更）

- [x] 4.1 B5 `test_root_basis_column_order_matches_declared_basis_without_colour`（basis_definition 逐列锁定，不依赖 colour）
- [x] 4.2 B6 `test_chart_quad_detection_covers_default_enabled_path`（detect_chart=True 主路径 + 回退路径 + 两路径矩阵差异）

## 5. 验证与归档

- [x] 5.1 全量 pytest 283 通过 / 172 跳过；Ruff（E4/E7/E9/F/B）仅既有 8 处 B905（不在本次范围）；verify_delivery manifest 已重建并通过
- [x] 5.2 `docs/验证报告.md` 处置表更新；`docs/代码审查报告-2026-12-11.md` B0–B6 状态标注
- [x] 5.3 归档 change 至 `openspec/changes/archive/2026-12-11-ecc-review-blockers/`
- [ ] 5.4 用户宿主复核受影响节点实际行为——待用户手动验证
