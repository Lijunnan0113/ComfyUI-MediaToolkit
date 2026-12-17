## ADDED Requirements

### Requirement: PSD blend modes map by name

PSD 写入器 SHALL 将支持的中英文图层混合模式按语义映射为同一枚举，不依赖可选库的枚举声明顺序。保存层只转换写入值，保留原字典、预览算法与分组语义。

#### Scenario: Read every mapped mode from a real file

- **WHEN** 使用以下英文名和依次对应的中文名各保存一层，并用 psd-tools 通过层名核对真实记录
- **THEN** `normal, multiply, screen, overlay, darken, lighten, color_dodge, color_burn, hard_light, soft_light, difference, exclusion, hue, saturation, color, luminosity` 均读出各自同名的大写枚举
- **AND** 正常、正片叠底、滤色、叠加、变暗、变亮、颜色减淡、颜色加深、强光、柔光、差值、排除、色相、饱和度、颜色、明度分别读出与同位置英文名相同的枚举。测试预期独立于生产表和依赖遍历顺序

#### Scenario: Preserve normal fallback and group semantics

- **WHEN** 普通图层使用空值、未知值、首尾带空白的受支持模式，或由图像、间隔层和批次组自动生成写入记录
- **THEN** 空值、未知值、默认图像层和间隔层读为 NORMAL。名称去首尾空白后匹配，批次组保持 PASS_THROUGH。层序、图层像素、透明度、PNG 和 UI 与本项修改前一致
- **AND** 屏蔽 pytoshop 时节点仍可注册，保存时按既有规则明确失败
