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

#### Scenario: Parameter guards are tested with valid media

- **WHEN** 参数守卫测试传入非法参数（如未声明的枚举值、越界数值）
- **THEN** 用例同时提供合法媒体张量，`pytest.raises` 带 `match=` 锁定该守卫的中文消息；被测守卫删除时对应用例失败（不由 None 守卫或无关分支代为通过）

#### Scenario: Contract fixture fields are consumed

- **WHEN** 运行契约测试
- **THEN** `legacy_contracts.json` 的 `output_list`、`old_widget_ids` 等冻结字段被逐项断言消费，改动冻结值时测试失败

## ADDED Requirements

### Requirement: Test assertions target product code

测试断言 SHALL 作用于仓库被测代码的真实行为：参数化组合用例的路径切换 patch SHALL 打在被测函数实际读取的模块全局上；自证测试（只断言测试内构造数据的恒等式、标准库随机性或 fixture 预写值）SHALL 改写为调用被测代码或移除。

#### Scenario: Colour library path switching reaches the solve path

- **WHEN** colour 库组合用例 patch 库存在性并调用求解/应用路径
- **THEN** patch 打在 `mediatoolkit.core.matrix_protocol`（被测函数的实际模块全局），用例 docstring 登记"组合在有 colour 环境才执行"

#### Scenario: Fingerprint tests exercise declared inputs

- **WHEN** 测试声称验证指纹不依赖已解析上游输入
- **THEN** 用例传入不同 `selected`/未解析上游参数组合断言指纹互不相等，而非仅断言随机性

### Requirement: Legacy source path configuration

新旧对照测试的旧源码目录 SHALL 统一经 `MEDIATOOLKIT_LEGACY_SOURCE` 环境变量解析（默认值 `仓库外/CHW` 不变），不得硬编码。

#### Scenario: Environment variable enables all legacy comparisons

- **WHEN** 设置 `MEDIATOOLKIT_LEGACY_SOURCE` 指向旧源码目录
- **THEN** 全部新旧对照测试（含 H3、模型加载、视频缺陷复现）按该目录解析并执行，无硬编码路径残留

### Requirement: Guard and failure branch coverage

用户可达的缺陷修复分支与防护分支 SHALL 有执行断言：`reverse_rows` 解析与翻转、白平衡 `reverse_patches`/`sample_ratio` 降采样/`custom_ref_values` 正常解析/色块不足状态、smart_crop 空掩码回退、`LoadRGBAImage` 路径穿越拒绝、H3 `_checked_media` 超限与 `normalize_task_id` 空 task_id。

#### Scenario: M12 reverse_rows regression

- **WHEN** 传入含合法行号与非法项的 reverse_rows
- **THEN** 合法值翻转对应行序，非法项抛出带中文说明的 `ValueError`

#### Scenario: Smart crop empty mask fallback

- **WHEN** 掩码无前景像素（全部 ≤ 0.5）
- **THEN** 裁剪框回退图像中心，输出形状符合契约

#### Scenario: Input directory traversal rejected

- **WHEN** `LoadRGBAImage` 收到解析后位于 input 目录之外的路径
- **THEN** 抛出 `ValueError`，不读取仓库外文件
