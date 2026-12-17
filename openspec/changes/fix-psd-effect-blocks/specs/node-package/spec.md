## ADDED Requirements

### Requirement: Retain supplied PSD effect blocks on the intended layer

保存服务 SHALL 仅将已随图层字典提供、可验证且可以唯一定位目标的受支持原始效果块写回对应 PSD 叶层。不得向背景、组标记或其他叶层错误注入。已有图层协议、读取侧栅格化及端口保持不变。

#### Scenario: Round trip a real editable effect descriptor

- **GIVEN** 两个普通图层名称相同且像素不同，只有红层带合法 Base64 编码的 `lfx2` 块，其中投影启用且不透明度为 50%
- **WHEN** 分别无背景和带锁定背景保存，再使用 psd-tools 读取文件
- **THEN** 只有红层含该键和相同的样例载荷，解析为已启用的 50% DropShadow。蓝层与背景没有此效果。原有名称、层 ID、背景保护和锁定块保留
- **AND** 使用不同来源顺序、单批次排序和两个不同有效载荷重复验证，效果与对应叶层身份一致，每个受支持的键仅有一份记录

#### Scenario: Skip unsafe injection without damaging other records

- **WHEN** 出现损坏的 Base64、非法键或载荷、冲突的重复键、被编码器略去的透明层、无法可靠定位的记录或暂不支持的分组注入
- **THEN** 无法安全处理的块跳过并记录可定位的警告，不泄露块内容、不覆盖既有块、不将其移给相邻图层。存在其他有效图层时生成的文件仍可读，安全可定位的有效块不受损
- **AND** 无效果输入保持原输出。缺少依赖、编码失败或磁盘写入失败仍按原异常规则处理。离线块回读与 Photoshop 可编辑性分别记录
