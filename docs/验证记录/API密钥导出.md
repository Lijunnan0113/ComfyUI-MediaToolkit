# API 图像生成密钥导出验证

2026-12-21 · Linux x86_64 · Python 3.15.3 · Node.js 24.22.3 · torch 2.15.0 · NumPy 2.5.3 · Pillow 12.3.0 · [固定 SDK](../../.agents/sdk-reference/SOURCE.json) 08ff3c11

## 复现与修正

在 `373f750` 用假密钥复现。普通工作流中控件有遮罩，但 API 导出调用 `serializeValue()`，结果在 `api_key` 中包含旧前缀 `⟦mtk:1⟧`、服务地址与完整假密钥。执行时还会把原文写入 `api_key_store.json`。原有测试把序列化返回完整密钥视为通过，未检查实际需要分享的 API 对象。

对照本地参考仓库 `aa5173f` 的 `js/relay_api_settings.js`，其遮罩控件也通过序列化回调返回真实值。ComfyUI 前端 v1.61.21 在[生成 prompt](https://github.com/Comfy-Org/ComfyUI_frontend/blob/v1.61.21/src/utils/executionUtil.ts#L119-L142) 时调用该回调，随后[提交队列](https://github.com/Comfy-Org/ComfyUI_frontend/blob/v1.61.21/src/platform/queue/submission/queueSubmission.ts#L292-L392)才将结果交给 [queuePrompt](https://github.com/Comfy-Org/ComfyUI_frontend/blob/v1.61.21/packages/api-client/src/ComfyApi.ts#L1409-L1451)。因此只在提交队列的副本中放入临时引用。导出直填栏保持空字符串。

按规格提交 `a19f872` 先建立回归，旧实现未通过空串导出和内存绑定检查。修正后，确认编辑通过宿主 POST 存入进程内存，浏览器标签页只保存随机引用。[宿主入队回调](https://github.com/Comfy-Org/ComfyUI/blob/08ff3c11b3a85eb07c2c06f21cb378ac2e086840/server.py#L1032)将本次凭据固定为任务引用。外部调用在 `inputs.api_key` 传原始字符串即可，地址始终由 `base_url` 单独提供。详见 [IMG-06](../../openspec/specs/api-image-generation/spec.md#requirement-img-06-credential-isolation) 和[归档任务](../../openspec/changes/archive/2026-12-21-fix-api-key-export/tasks.md)。

## 验证结果

- **前端模拟**　[控件测试](../../tests/verify_api_key_js.js)覆盖经典弹窗、Vue 输入框、逐字输入、粘贴、清空、编辑期间导出、刷新、子图和 20 轮挂载与移除。节点 180 的 API 导出为 `"api_key": ""`，保存与排队没有改写导出对象。空栏粘贴遮罩曾被当成空值，新增回归后改为提示重填。
- **凭据与重启**　[集成测试](../../tests/integration/test_api_key_widget.py)用模拟宿主注册 POST 和入队回调，检查工作流、节点及地址绑定，旧文件不变。另启独立 Python 进程，确认它拒绝前一进程的画布和排队引用。输入未设置环境变量。
- **PNG 回读**　对画布和外部调用分别取入队后的 prompt 和 workflow，用 Pillow 写入临时 PNG 再读回。两份元数据中均无直填原文，直接重交图片里的任务引用会提示重填。
- **模拟 HTTP 与缓存**　仅替换节点 180 的 `inputs.api_key` 后发出一次模拟请求，核对鉴权头使用外部密钥，画布仍可使用原值。地址错配时上传与创建均为 0 次。固定 SDK 缓存测试中，取消、401、手动重排、成功后原样重排和换密钥重排分别新增 0、1、1、0、1 次请求。
- **检查**　两份 JS 的 `node --check`、前端模拟及 32 项定向测试通过。全量 1186 项通过，172 项跳过，固定 SDK 弃用警告 508 条。移除了依赖明文文件读写的测试，旧编辑回调的逐项检查并入前端模拟。Ruff、OpenSpec 严格校验、派生帮助与交付校验通过。

未操作真实 ComfyUI、GPU 或在线服务。浏览器扩展加载、真实宿主历史及成图元数据见[手动验收](../手动验收清单.md#控件和凭据)。保护范围限图像生成节点的直填栏，旧文件、上游文本节点及其他插件另行检查。
