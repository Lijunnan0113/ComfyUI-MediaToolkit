# Gemini 画面比例匹配

`MediaToolkit_MatchGeminiAspectRatio` · MediaToolkit/图像

按原图或遮罩包围框匹配最近的 Gemini 固定比例，同时给出局部重绘裁剪的目标宽高。按宽高比的对数距离比较，并列时取协议表中靠前的比例。整批或列表只输出一组值，比例冲突时报错。需要参考图时，请另接「API 图像生成」的参考图输入。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | IMAGE | — | 非空 RGB 或 RGBA 图像 [B,H,W,C]。只读取形状，不缩放、裁切或上传图像。 |
| mask | MASK | — | 可接与原图同宽高的 [H,W] 或 [B,H,W] 浮点遮罩，值域 [0,1]，批量为 1 或与原图一致。按整批大于 0 的像素并集取包围框。未接或全零时使用原图尺寸。图像列表可共用一个遮罩或逐项配对。请与裁剪节点共用遮罩，匹配时不做扩张或反转。 |
| resolution | COMBO | 2K | 仅设置裁剪目标。1K、2K（默认）、4K 取 Gemini 3.1 Flash Image 对应档位，8K 取 gemini-nano-banana-3 预设。API 生成分辨率需另选，实际回图尺寸可能不同。AusBoss 的输出倍数建议设为 4。8K 的 8:1 和 1:8 长边为 22528 像素，超过其目标尺寸控件上限 16384，建议裁剪改用 4K。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | aspect_ratio | COMBO | 连接「API 图像生成」Gemini 分支的画面比例。输出固定比例，不含 auto。分辨率由下游设置，具体比例支持范围取决于模型。 |
| 1 | target_width | INT | 所选分辨率和匹配比例对应的宽度（像素），连接 AusBoss 局部重绘裁剪的 target_width。 |
| 2 | target_height | INT | 所选分辨率和匹配比例对应的高度（像素），连接 AusBoss 局部重绘裁剪的 target_height。 |
