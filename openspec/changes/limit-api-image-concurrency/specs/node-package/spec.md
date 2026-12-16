## MODIFIED Requirements

### Requirement: API image generation node contract

原生新增节点 `MediaToolkit_GenerateImageByAPI`（显示名「API 图像生成」，分类 `MediaToolkit/图像`）SHALL 按 api-image-generation 能力规格运行：四种协议按唯一选项构造请求并解析终稿；生成张数和最大并发数独立，完成后动态补位；参考图按端口编号、列表次序与批内次序稳定展开（上限 14）；部分成功保留成图并按原编号升序逐张输出各自原尺寸图像。D1 未决时保留宿主普通缓存，不得隐式开启重复计费。

#### Scenario: New native node coverage

- **WHEN** 遍历新增原生节点的 Schema、动态分支和生成的帮助
- **THEN** 中文名称、说明、各分支输入输出和选项提示完整，顺序、默认值与张数边界可验证；新节点有自己独立的测试，不跳过任何旧契约断言
