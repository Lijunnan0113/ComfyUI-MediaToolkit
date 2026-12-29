# 按 Gemini 模型选择成图比例和分辨率

用户在「API 图像生成」输入中转站模型 ID、画面比例和分辨率，节点应按该模型构造原生请求，无效组合在上传和生成前停止，合法组合维持每张一次请求。

## Why

固定 SDK 与模拟传输在 51bca9e 复现。至尊版 16:9 / 8K 和快速版 1:8 / 512 均被全局三档预检拒绝（零请求）。旗舰版 1:8 / 2K 反而发出一次请求。现有协议表无法区分模型，连线也无法绕开分辨率预检。

核对 API易 的 [Pro](https://docs.apiyi.com/api-capabilities/nano-banana-image/overview)、[Flash](https://docs.apiyi.com/api-capabilities/nano-banana-2-image/overview)、[2.1](https://docs.apiyi.com/api-capabilities/gemini-nano-banana-2.1/overview) 与 [3](https://docs.apiyi.com/api-capabilities/nano-banana-3/overview)。用用户的两个中转别名匹配相应模型的能力，保留实际请求 ID。

## What Changes

沿用模型文本输入和现有 COMBO，扩展 IMG-08。保持默认模型、默认 2K、参考图、重试、缓存与其他协议语义。独立的 Gemini 比例匹配与尺寸适配节点不变。无在线探测，无付费调用。
