# Tasks

## 1. 审查

- [x] 1.1 五维度并行审查 + CRITICAL/HIGH 对抗验证（8 agents）
- [x] 1.2 30 项发现按严重度与协议证据分类处置

## 2. 修复（均含独立复现 + 回归测试）

- [x] 2.1 converter 外接 linearize_gamma 拒绝（HIGH）
- [x] 2.2 parse_rgb_values 坏行报错（HIGH）
- [x] 2.3 float16 软掩码转 float32（HIGH）
- [x] 2.4 小掩码 contour 回退（HIGH）
- [x] 2.5 LA-TIFF alpha 恢复 ×2（MEDIUM）
- [x] 2.6 负画布维度钳制（MEDIUM）
- [x] 2.7 日志与异常宽度 ×3（MEDIUM）
- [x] 2.8 死代码/重复实现/说明一致性（LOW）

## 3. 验证

- [x] 3.1 全量 pytest（275 通过 / 172 跳过）、Ruff、交付校验通过
- [x] 3.2 `docs/验证报告.md` 处置表；`docs/视频验证说明.md` 暂缓项登记表
- [x] 3.3 派生文档与交付清单再生
- [ ] 3.4 用户宿主复核受影响节点实际行为——待用户手动验证
