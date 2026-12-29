# 为 Gemini 比例匹配追加局部重绘目标宽高

输入基准图、可选遮罩和分辨率，用户取得可连接 API 图像生成的比例及供局部重绘裁剪使用的两个整数像素值，计算不改图、不写盘、不发请求。

## Why

现有节点只有比例。图像最大尺寸只能给出长边，Gemini 图像尺寸适配会变换像素并按面积和比例另选画布。局部重绘需要在裁剪前用同一个比例确定画布，避免把裁剪结果回接成环。遮罩区域的方向可能与原图不同。

## What Changes

- 保留节点 ID、必填图像和第 0 个比例输出，增加可选遮罩和默认 2K 的分辨率控件，追加目标宽度和目标高度。旧 API 输入可省略两项。无需新节点或旧工作流转换。
- 遮罩取正值包围框，同批合并，空白回退原图。沿用固定比例距离、并列顺序和整组一致规则。
- 按用户选择复用 Flash 的 1K、2K、4K 固定预设，8K 按 [Google 图像生成文档](https://aistudio.google.com/docs/image-generation) 的 `gemini-nano-banana-3` 表。尺寸按标签查表，不再次匹配。下游 API 模型、分辨率、参考图仍独立选择。
- 对照 AusBoss 的[裁剪逻辑](https://github.com/ausboss/ComfyUI-AusBoss/blob/151369a08166736f0a75271ea84f34e900527129/nodes/_inpaint_crop_helpers.py#L458-L518)和[控件范围](https://github.com/ausboss/ComfyUI-AusBoss/blob/151369a08166736f0a75271ea84f34e900527129/nodes/node_inpaint_crop_stitch.py#L112-L154)，标明输出倍数与 8K 超长边限制。包内不依赖 AusBoss。

## Impact

仅修改 [Gemini 比例匹配契约](specs/gemini-aspect-ratio/spec.md)，登记数、迁移映射、原比例语义、Flash 尺寸适配预设和 API 协议保持不变。新输入进入普通缓存键，改选可能使下游重新请求。固定 SDK 与模拟传输离线验收，真实画布、GPU、外部插件和线上生成留给手动验收。
