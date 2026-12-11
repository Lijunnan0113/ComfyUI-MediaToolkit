# H3 Video Specification

## Purpose

MiniMax-H3 视频再生成节点的提交、查询、下载与视频确认中继：定义缓存范围内的任务复用、安全下载与原子替换、两次 Queue 确认语义，以及依赖供应商协议而登记暂缓的安全限制。

## Requirements

### Requirement: Cache-scoped task reuse

提交节点 SHALL 仅在自身与全部祖先缓存签名仍有效时复用 task_id；不承诺跨重启或清缓存后的 exactly-once。

#### Scenario: Valid ancestor cache

- **WHEN** 重复 Queue 且提交及祖先缓存有效
- **THEN** 不再次 POST，复用已有 task_id

#### Scenario: Unknown POST outcome

- **WHEN** POST 网络失败但可能已被远端接受
- **THEN** 报"结果未知"，不自动用 GET 重试规则再次创建任务

### Requirement: Safe download

下载 SHALL 使用宿主 output 目录、合法 task_id 文件名、临时文件与原子替换；失败或取消不污染成品，空文件不单独视为完整缓存。

#### Scenario: Interrupted download

- **WHEN** 下载中断、长度不符或解码失败
- **THEN** 临时文件被清理，成品目录不出现不完整文件

### Requirement: Confirmation relay

视频选择中继 SHALL 两次 Queue 确认：同选择同媒体版本放行、改选或媒体版本变化失效、缺输入每次阻止、服务重启重新确认；身份不明时明确报错而非静默放行。

#### Scenario: Same selection within same context

- **WHEN** 相同选择与媒体版本在后续 Queue 执行
- **THEN** 透传原 VIDEO 对象

#### Scenario: Missing selected input

- **WHEN** 已确认但当前输入缺失
- **THEN** 阻止该次放行，不因已记录确认而输出 None

### Requirement: Registered security limitations

已确认但依赖供应商协议或官方控件方案的安全限制（SSRF 面、重定向转发凭据、空响应轮询、API key 控件持久化）SHALL 记录于 `docs/视频验证说明.md`，并附暂缓原因与所需证据。

#### Scenario: Recorded deferral

- **WHEN** 审查确认存在协议依赖的安全限制
- **THEN** 视频验证说明的"已登记"表包含对应条目，而非静默忽略
