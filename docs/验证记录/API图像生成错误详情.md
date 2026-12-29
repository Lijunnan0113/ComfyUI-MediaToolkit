# API 图像生成错误详情

2026-12-28 · [IMG-15 与 IMG-16](../../openspec/specs/api-image-generation/spec.md#requirement-img-15-safe-diagnostics-and-credential-continuity) · [变更](../../openspec/changes/archive/2026-12-28-show-provider-error-details/proposal.md)

## 复现与结果

基线 `8d09103`。固定 SDK 调用节点，模型 `gemini-nano-banana-3`，1:1、8K，目标一张，无参考图。RecordingTransport 模拟 503，响应头含 `X-Request-ID: req-87654321`，错误对象包含 `type=relay_route_error`、`code=region_closed` 和下表消息。两次独立执行各发一次 POST。

| 模拟消息 | 原日志中的失败原因 | 现在的单项警告 |
|---|---|---|
| 分组 demo 没有可用通道，本区暂停服务 | HTTP 503 | 保留完整消息、type、code 和请求 ID |
| 分组 demo 无可用渠道，模型 gemini-nano-banana-3 | HTTP 503，无可用渠道 | 保留完整消息、type、code 和请求 ID |

上述内容为模拟回包。客户端只能展示服务端实际返回的字段，无法追溯旧请求中丢弃的正文或查询供应商内部日志。

## 验证范围

- [诊断测试](../../tests/integration/test_api_diagnostics.py)新增 16 项。修复前首批 12 项均失败。修复后覆盖四种协议、陌生错误码、嵌套 JSON、纯文本、控制字符、敏感回显、短提示词、超长或不可读正文、反序完成、HTTP 200 业务错误与成功恢复。RunningHub 临时查询失败只出现一次，随后终态失败对应下一次查询，合计一次创建、两次查询。
- [HTTPError 与派发](../../tests/integration/test_api_image_compatibility.py)核对拒绝响应头先停止补位、等待提示仅供参考。[异常链](../../tests/integration/test_api_pipeline_c.py)核对实际提示词和任务标识回显。[取消与重排队](../../tests/integration/test_api_key_widget.py)依次模拟取消、401、重新排队成功、缓存命中、密钥变化，累计生成请求为 0、1、2、2、3。
- HTTP 错误正文读取上限 8192 字节，另读 1 字节判断超限。安全详情最多显示 4096 字符，过深结构折叠。纯文本要求 text/plain。网页、二进制、超限或读取失败时保留状态和受控提示。HTTP 2xx 内的业务失败仅选取小响应中的错误相关字段。下载不展开正文。服务商可能在自由文本中夹带无法识别的私人信息，分享日志前仍需检查。
- 离线全量 1598 项通过、172 项跳过（旧来源缺失 136 项、colour 缺失 36 项）。Ruff、OpenSpec 严格校验通过。未更改节点端口、前端、缓存策略或重试行为。未运行真实宿主、GPU 或付费 API。宿主日志显示待[手动验收](../手动验收清单.md#api-图像生成)。
