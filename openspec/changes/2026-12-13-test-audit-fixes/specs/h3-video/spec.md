# h3-video Delta

## MODIFIED Requirements

### Requirement: Cache-scoped task reuse

提交节点 SHALL 仅在自身与全部祖先缓存签名仍有效时复用 task_id；不承诺跨重启或清缓存后的 exactly-once。该契约 SHALL 通过真实节点类绑定官方缓存组件验证，不得仅用假注册表模拟节点身份。

#### Scenario: Valid ancestor cache

- **WHEN** 重复 Queue 且提交及祖先缓存有效
- **THEN** 不再次 POST，复用已有 task_id

#### Scenario: Unknown POST outcome

- **WHEN** POST 网络失败但可能已被远端接受
- **THEN** 报"结果未知"，不自动用 GET 重试规则再次创建任务

#### Scenario: Not-idempotent contract is bound to real nodes

- **WHEN** 把真实 `SubmitH3TextRegeneration`/`FetchH3Regeneration`/`SelectVideoWithConfirmation` 注入官方 `CacheKeySetInputSignature` 的节点注册表
- **THEN** SDK `NOT_IDEMPOTENT` classproperty 从真实 schema 派生为 True，官方缓存对其签名包含 unique_id；从 schema 删除 `not_idempotent=True` 时该测试失败
