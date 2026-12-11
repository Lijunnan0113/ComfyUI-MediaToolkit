# node-package Delta

## MODIFIED Requirements

### Requirement: Schema contract fields

每个节点 SHALL 声明中文 `display_name` 与 `description`、每个输入输出的中文 tooltip、与 `tests/fixtures/legacy_contracts.json` 一致的输入顺序/可选性/默认值/范围/枚举、输出类型与槽位、输出根与 list 标志；已批准例外（E-01～E-06）除外。媒体输入（IMAGE/MASK/VIDEO/AUDIO）的退化形态 SHALL 按下述校验场景明确报错，不静默产出错误结果。

#### Scenario: Contract test passes

- **WHEN** 运行 `tests/integration/test_native_schemas.py`
- **THEN** 49 个 Schema 与冻结契约逐字段一致，描述与 tooltip 覆盖全部字段

#### Scenario: Runtime input validation

- **WHEN** 通过连线或 API 传入非法参数（类型错误、越界、未声明枚举）
- **THEN** 节点抛出带中文说明的 `ValueError`，不静默选择其他算法

#### Scenario: Mismatched mask and image dimensions

- **WHEN** SmartCrop 收到的 MASK 与 IMAGE 批量数或空间尺寸不一致
- **THEN** 节点抛出带中文说明的 `ValueError`（说明两侧尺寸），不再混用掩码坐标系与图像坐标系静默裁剪

#### Scenario: Audio channel count guard

- **WHEN** H3 参考音频输入的 AUDIO waveform 声道数大于 2
- **THEN** 编码前抛出带中文说明的 `ValueError`，不把多声道数据按立体声错编码后上传外部服务

#### Scenario: Degenerate color sampling rejected

- **WHEN** 白平衡/中性匹配的源采样为近零值（任一采样通道均值 < 1/255，或全部采样块无效，或自定义标准值全零）
- **THEN** 节点抛出带中文说明的 `ValueError` 或显式排除无效块并告警，不输出恒等/清零/天文数字增益矩阵

## ADDED Requirements

### Requirement: Color calibration statistics semantics

色彩校正的统计方法 SHALL 按「由目标预测参考」方向求解并施加：`linear_correct` 使用以目标协方差（或等价最小二乘 `np.linalg.lstsq(pixels_t, pixels_r)`）为分母的 t→r 回归；数值基线 `color_baseline.npz` 记录修复后输出。

#### Scenario: Linear regression direction

- **WHEN** 构造参考 = 目标 @ 已知线性映射 W + 噪声 的相关样本执行 `linear_correct`
- **THEN** 实际施加的矩阵逼近 W 的逆（t→r 映射），输出对参考统计的 MAE 显著低于恒等映射

#### Scenario: Regenerated baseline stays locked

- **WHEN** 运行 `test_calibration_unchanged_baseline`（linear_correct × 三档 strength）
- **THEN** 输出与重新生成的 `color_baseline.npz` 逐字节一致，正常输入路径不受守卫影响
