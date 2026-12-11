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

#### Scenario: Required media input is None

- **WHEN** 必填媒体输入（IMAGE/MASK/VIDEO/AUDIO 等非 widget 类型）的值为 None（上游合法输出 None）
- **THEN** `validate_parameters` 抛出带中文说明的 `ValueError`（说明该输入来自产出 None 的上游），而非裸 AttributeError

#### Scenario: Channel and shape guards

- **WHEN** 图像处理节点收到 1/2 通道输入（要求 RGB 的拼接/混合）或非 [B,H,W,C] 张量（尺寸读取）
- **THEN** 节点抛出带中文说明的 `ValueError`，不静默产出违反 Schema 的输出

#### Scenario: Non-finite mask rejected

- **WHEN** 掩码相似度比较收到含 NaN/Inf 的 MASK
- **THEN** 节点抛出带中文说明的 `ValueError`，不把非有限值静默二值化为前景/背景或误判满分

#### Scenario: Bounding box fields validated

- **WHEN** 检测框 STRING 解析出的项缺字段、含布尔/非有限数值
- **THEN** 节点抛出包含框索引与字段名的 `ValueError`

## ADDED Requirements

### Requirement: Self-contained regression baselines

六个图像/掩码节点（smart_crop、image_stack、alpha_blend、masked_blend、edge_sharpen、image_max_dimension）SHALL 拥有不依赖 MEDIATOOLKIT_LEGACY_SOURCE 的自包含黄金输出基线，使 execute 主体至少有一组无条件断言。

#### Scenario: Golden baseline runs anywhere

- **WHEN** 在无旧源码目录的环境中运行回归测试
- **THEN** 六个节点的黄金基线用例全部执行并通过，不因 MEDIATOOLKIT_LEGACY_SOURCE 缺失而跳过
