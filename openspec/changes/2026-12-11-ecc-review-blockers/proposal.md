# Change: 修复 ECC 全量审查确认的阻塞项

## Why

按用户授权执行的 ECC 全量代码质量审查（10 维度并行 + 对抗验证，报告见 `docs/代码审查报告-2026-12-11.md`）确认 7 条 HIGH 阻塞项。用户已批准 B0（linear_correct 方向错误）按数学正确方向修复；B1–B4 为退化输入静默产出（缺陷修复路径，§5）；B5–B6 为测试覆盖缺口（补测试，无行为风险）。所有 HIGH 项均经独立数值复现，复现证据保留于审查报告。

## What Changes

- **B0（用户批准的行为变更）**：`core/color.py` `linear_correct` 求解方向由「参考协方差为分母的 r→t 回归反向施加」改为「目标协方差为分母的 t→r 最小二乘」（`np.linalg.lstsq(pixels_t, pixels_r)`）。输出色相/饱和度由系统性错误变为正确。数值基线 `tests/fixtures/color_baseline.npz` 的 `calibrate_linear_correct_*` 三组数组重新生成；`tests/fixtures/color_baseline.json` 登记 B0 修复条目；`legacy_contracts.json` 契约面（输入/输出/枚举）不变，仅数值语义按 §5 缺陷流程变更。
- **B1**：`solve_white_balance` 求解前校验源采样块：任一 patch 出现通道值低于下限（1/255）时该块显式排除并 `logger.warning`；全零自定义标准值（weights 全零）与全块无效时抛带中文说明的 `ValueError`，不再用 `eps=1e-10` 除出恒等/清零/零矩阵。
- **B2**：`match_neutral_colors` 在 `extract_neutral_mean` 返回后校验源中性均值亮度：低于 1/255 抛带中文说明的 `ValueError`，不再输出 1e9 量级增益与饱和图。
- **B3**：`core/video.py` `audio_api_item` 显式校验声道数 ∈ {1, 2}，越界抛带中文说明的 `ValueError`，不再把 ≥3 声道静默按立体声错编码发给外部 API。
- **B4**：`nodes/image/smart_crop.py` execute 入口校验 MASK 与 IMAGE 批量及空间尺寸一致（`mask.shape[0] == B` 且 `mask.shape[1:] == (H, W)`），不一致抛带中文说明的 `ValueError`；不再混用掩码坐标系与图像坐标系。
- **B5**：新增不依赖 colour-science 的基函数顺序校验用例（按 `basis_definition(degree)` 逐列锁定 root_features 输出列与 D-C03 登记的顺序 RG,GB,RB）；colour 在场时的权威对照用例保留。
- **B6**：新增 `detect_chart_quad` + `order_chart_corners` 主路径用例：构造带四边形边框的色卡图，默认 `detect_chart=True` 执行 `ComputeColorCorrection`，断言检测分支生效与采样网格正确；补回退路径用例。
- 以上 B1–B4 均配独立复现证据与回归测试；输出变化全部按 §5 登记（旧的静默错误输出 → 明确报错或正确数值）。

## Impact

- 受影响 specs：`node-package`（MODIFIED：Runtime input validation 场景扩展到退化媒体输入与尺寸一致性；新增色彩统计校正语义需求条目）
- 数值语义：`linear_correct` 方法输出变化（B0，用户批准）；白平衡/中性匹配/音频编码/smart_crop 在退化输入下从静默错误输出变为明确报错（B1–B4）；正常输入路径逐字节不变
- 契约面：`legacy_contracts.json` 输入/输出/枚举/顺序不变；`color_baseline.npz` 仅 `calibrate_linear_correct_*` 三组数组重生成
- 涉及节点：CalibrateColorsFromReference（B0）、ComputeWhiteBalance/ApplyWhiteBalance（B1）、MatchNeutralColors（B2）、H3 提交节点参考音频（B3）、SmartCrop（B4）
- 测试总数预计 275 → 283+（新增 7 组回归用例）
