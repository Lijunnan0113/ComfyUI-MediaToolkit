## MODIFIED Requirements

### Requirement: Optional dependencies degrade explicitly

系统 SHALL 在 `requirements.txt` 和 `pyproject.toml` 的 `project.dependencies` 中一致声明 PSD 读写依赖，不再单列 `psd` 可选组。pytoshop、psd-tools 与 ps_select 仍 SHALL 在执行时惰性导入。Photoshop 专机依赖 ps-select 和 pywin32 不进入默认依赖。缺少 PSD 读写库或可选库时，系统 SHALL 仍注册全部 60 个节点，仅让相关功能明确报错，不在导入时安装、下载或静默降级。

#### Scenario: Default installation includes PSD support

- **WHEN** 比较源码安装清单和标准包的默认依赖
- **THEN** 两者均包含 `psd-tools>=1.9,<2`、`pytoshop>=1.2,<2` 和 `six>=1.16,<2`，无需选择额外分组

#### Scenario: Cold start without optional libraries

- **WHEN** 屏蔽 PSD 读写库和可选库（含 ps_select 和 pywin32）后导入扩展
- **THEN** 60 个 Schema 可发现，PSD 读写失败时指明缺失的库，提示用 ComfyUI 的 Python 安装节点包的 `requirements.txt` 并重启
- **AND** BiRefNet 加载明确失败，Photoshop 对象选择仅执行时报告缺失运行条件
