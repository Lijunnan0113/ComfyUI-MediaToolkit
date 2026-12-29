# API 图像生成

`MediaToolkit_GenerateImageByAPI` · MediaToolkit/图像

在一个节点中直填中转地址、密钥与模型，用一组参考图并发生成多张候选图。生成张数与最大并发数独立设置，每个请求都携带完整的参考图组与相同提示词。参考图按端口编号与批内次序展开，不同尺寸直接连接，不裁切不拼接。四种接口协议：Gemini 原生（默认，API易预设）、OpenAI Images（通用/GPT Image 2）、Chat Completions、RunningHub。部分成功时保留成图，状态口报告目标、已发、成功、失败与费用风险。启用前端扩展后，确认的直填密钥只缓存在 ComfyUI 后端进程内存中。普通工作流保留遮罩，API 格式导出为空串。重启宿主后重新填写。上游连线、未启用扩展的工作流和旧文件可能保留原文，分享前请检查。节点不跟随 HTTP 重定向，下载成图不发送鉴权头。创建被拒绝时不自动重发。发送后断线或解析失败可能已计费。线上效果与真实服务行为待用户手动验收。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| images | COMFY_AUTOGROW_V3 | — | 可选参考图组：按端口编号与批内次序展开，共同用于每一次生成；16 个端口。gemini-nano-banana-2.1 最多 14 张，GPT Image 2 最多 16 张，其他模型的列表和批次按服务商限制。原尺寸 PNG 保留有效透明度和重复图。未接图可文生图，已接图但全部为空时停止提交。 |
| prompt | STRING |  | 多行文本，可直填或连接单个 STRING。保留原文和首尾空白，不能全为空白。图 1、图 2 按参考图展开次序理解。 |
| api_format | COMFY_DYNAMICCOMBO_V3 | — | 按所选协议构造请求与解析响应：Gemini 原生（默认 API易路径）、OpenAI Images（generations/edits）、Chat Completions、RunningHub（先上传后异步任务）。切换协议只显示适用字段，不自动发送请求。 |
| api_key | STRING |  | 默认 API易 Gemini 可留空使用环境变量 APIYI_API_KEY，自定义地址不继承。只填原始密钥，无需 Bearer 前缀或网址。粘贴完整密钥可替换旧值，经典弹窗按回车确认。启用扩展后，确认时将密钥提交给宿主并显示全遮罩。远程访问请使用可信 HTTPS 连接。同一标签页刷新可复用，重启 ComfyUI 或更换服务地址后需重填。主动清空按空值处理。导出 API 格式时直填栏为空串，外部调用只需填写 api_key，沿用独立的 base_url。 |
| base_url | STRING | https://api.apiyi.com | 服务根地址，仅 HTTPS，允许末尾斜杠；Gemini 另接受以 /v1beta 结尾的地址。拒绝查询串、片段、凭据与完整请求地址。默认 API易：https://api.apiyi.com |
| model | STRING | gemini-nano-banana-2.1 | 填写服务商模型 ID，默认 gemini-nano-banana-2.1。Gemini 原生按模型调整比例和分辨率。旗舰版 gemini_3_pro 和快速版 gemini_3.1_flash 分别沿用 gemini-3-pro-image 和 gemini-3.1-flash-image 的选项，支持正式名和 -preview 版本。请求保留所填 ID，不回退默认模型。作为 URL 路径段时拒绝路径分隔符。 |
| image_count | INT | 1 | 本次生成的目标张数（1～16）。每张单独请求并携带全部参考图，失败不补发。大批量 4K 或 8K 会显著增加内存与费用。 |
| aspect_ratio | COMBO | 1:1 | 成图比例。auto 在 Gemini 与 Images 通用中省略比例，Chat 不追加比例约束，RunningHub 省略比例，Chat 固定比例以独立文本段发送，GPT Image 2 的 auto 发送 size=auto。Gemini Pro 支持 10 种固定比例，Flash、2.1、3 和未识别的 Gemini 模型另有 1:4、4:1、1:8、8:1。GPT Image 2 含 1:3、3:1。切换模型或协议后若当前值不适用会提示重新选择。仅约束成图，不裁切或缩放参考图。 |
| resolution | COMBO | 2K | 成图档位为 1K、2K、4K。Gemini 原生仅快速版 Flash 另有 512，仅至尊版 gemini-nano-banana-3 另有 8K。优享版 gemini-nano-banana-2.1 最高 4K。模型连线时展示全部档位，执行时按实际模型校验。Chat 不使用。GPT Image 2 仅固定比例时按档位计算尺寸，auto 各档均发送 size=auto。 |
| timeout_seconds | INT | 360 | 生成请求的网络超时（60～1200 秒），不含排队，不是整批或端到端时限。RunningHub 上传 60 秒，轮询总预算 600 秒，单次查询最多 30 秒且不超过剩余预算。成图下载 120 秒。生成超时不重试。 |
| google_search | BOOLEAN | False | 开启后 Gemini 请求携带 googleSearch 工具；可能单独计费。 |
| max_concurrency | INT | 2 | 本节点单批同时处理的张数上限（1～16，默认 2）。设为 1 时逐张生成。每张成功或普通失败后立即补位，查询和下载期间仍占用名额。确认创建返回 HTTP 401、403、404、413 或 429 后立即停止补位，保留在途结果。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | images | IMAGE | 成功图按原请求编号升序逐张组成的列表，每项为 CPU float32 RGB 张量 [1,H,W,3]，值域 0–1。保留每张图解码后的原始分辨率和像素，不缩放、裁切或补边，可按索引取单张。 |
| 1 | response | STRING | 成功请求的模型正文：单张直接输出，多张按编号标注；纯图或无正文为空串。 |
| 2 | status | STRING | 目标、已发、成功、失败与未提交统计，列出对应编号、原因及费用风险。无成功图时抛中文错误。 |
