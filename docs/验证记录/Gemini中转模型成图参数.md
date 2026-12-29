# Gemini 中转模型成图参数

2026-12-28 · [IMG-08](../../openspec/specs/api-image-generation/spec.md#requirement-img-08-protocol-specific-controls) · [变更与文档依据](../../openspec/changes/archive/2026-12-28-fix-gemini-generation-options/proposal.md)

## 复现与结果

基线 `51bca9e` 的 Gemini 分支对所有模型统一接受 14 种固定比例，只允许 1K、2K、4K。通过固定 SDK 调用节点，传输替换为 RecordingTransport，目标一张。

| 模型 | 比例 / 档位 | 旧结果 | 修复后 |
|---|---|---|---|
| gemini_3_pro | 1:8 / 2K | 错发 1 次 | 提示画面比例，0 次 |
| gemini_3.1_flash | 1:8 / 512 | 拒绝，0 次 | 请求 1 次，imageSize 为字符串 512 |
| gemini-nano-banana-2.1 | 8:1 / 4K | 请求 1 次 | 请求 1 次，8K 仍被拒绝 |
| gemini-nano-banana-3 | 16:9 / 8K | 拒绝，0 次 | 请求 1 次，imageSize 为字符串 8K |

## 验证范围

- [协议回归](../../tests/integration/test_api_pipeline_a.py)覆盖 9 个 ID、15 种比例选项和 5 个档位，共 675 个组合。合法组合逐一检查模型路径、单次 POST 和 imageConfig，auto 省略比例。非法组合零请求。Images 通用、GPT Image 2 与 RunningHub 带参考图误传新增档位均在上传前拦截。
- [比例连线](../../tests/integration/test_match_gemini_aspect_ratio.py)覆盖 2K、512、8K 的红绿双图列表与张量批次，均只请求一次，逐图回读 PNG 尺寸、顺序与像素。匹配节点输出 8:1 接入 Pro 被拒绝。原有取消、401、重排队、缓存命中和上游变化的累计请求数依次为 0、1、2、2、3。
- 独立离线检查使用 `gemini_ok((255, 0, 0), (8192, 8192))` 构造内联 PNG 回包，调用 `run_node` 选择至尊版 1:1、8K。一次请求，网络超时参数 360 秒，解码结果为 float32 [1,8192,8192,3]，左上和右下像素均为 [1,0,0]。
- [前端模拟](../../tests/verify_api_linkage_js.js)使用固定 SDK 导出，核对切换、重载、模型连线与断开、无效值保留和重选。修正 Images 请求格式控件延迟出现时沿用旧模型选项的问题。两份 JS 的 node --check 和配色一致性测试通过。
- Linux x86_64，Python 3.15.3，SDK 08ff3c11，Node.js 24.22.3，PyTorch 2.15.0+cu132（CPU），NumPy 2.5.3，Pillow 12.3.0。全量从 1562 项通过增至 1582 项通过，跳过 172 项（旧来源缺失 136 项、colour 缺失 36 项）。Ruff 和 OpenSpec 严格校验通过。62 个节点中仅 API 图像生成的 Schema 改变，重复导出 64 份产物逐字节一致。

未使用真实宿主、GPU 或付费服务。两个下划线别名按用户给出的模型对应关系匹配，请求路径保留原 ID。实际中转站路由、返回尺寸与画布联动待[手动验收](../手动验收清单.md#api-图像生成)。
