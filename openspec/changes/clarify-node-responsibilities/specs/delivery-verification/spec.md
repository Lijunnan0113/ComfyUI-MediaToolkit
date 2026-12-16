## ADDED Requirements

### Requirement: Documentation entry points

本次交付的维护入口与使用入口 SHALL 分别帮助维护者判定节点职责、帮助用户组合已有节点，参数说明仍由 Schema 生成。

#### Scenario: Review a proposed node change

- **WHEN** 维护者评估可独立复用的工作流步骤和同一操作内部的复杂逻辑
- **THEN** AGENTS.md 提供两者的判断依据、仓库实例及保持现有契约的验证路径

#### Scenario: Find and connect existing nodes

- **WHEN** 用户从 README.md 查找示例、API 图像生成或其他分类的节点
- **THEN** 能找到对应的生成帮助，示例连线符合实际端口，文档不另行维护完整 ID 表或参数表
