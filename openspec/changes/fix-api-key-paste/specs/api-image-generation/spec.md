## MODIFIED Requirements

### Requirement: IMG-06 Credential isolation

系统 SHALL 优先使用直填 Key，仅当 Gemini 协议、精确默认服务地址和空 Key 同时成立时才回退至 `APIYI_API_KEY`。鉴权凭据只能传给配置的 API 服务。节点 SHALL 明示未受控件保护的明文输入可能被工作流或元数据保存。

#### Scenario: Browser-entered API key

- **WHEN** 在已加载扩展的节点中填写密钥并排队
- **THEN** 画布与普通工作流只保留遮罩，执行 prompt 使用由宿主进程公钥加密且绑定 Base URL 的密文。同一节点输入未变时复用密文，清空后不复用密钥
- **AND** 仅剩遮罩、地址不符、密文损坏或进程密钥失效时阻止生成，不回退到明文或环境密钥。外部客户端原有的明文 API 输入仍可用

#### Scenario: Replace a masked key by pasting

- **WHEN** 在经典或 Vue 画布上，用户向已填或重载后仅有遮罩的 Key 栏任意位置粘贴完整密钥，确认编辑并运行
- **THEN** 无需先全选或清空，执行密文解出本次粘贴的完整值。普通工作流只保存遮罩。旧值、遮罩和其他节点的输入不参与拼接
- **AND** 只恢复遮罩时显示需重填。参与执行的节点收到含遮罩的字面量时在宿主输入校验阶段拒绝，不泄露值，不猜测缺失部分，不使用环境密钥。显式清空仍遵循 IMG-06，连线值在执行时校验

#### Scenario: Endpoint changes and downloads

- **WHEN** 切换至自定义服务且密钥为空，或目标服务器返回重定向，或图片由不同域名提供
- **THEN** 自定义服务不继承环境密钥，不跟随 API 重定向，下载不发送 API 鉴权头。拒绝不合法的资源地址且不记录敏感值
