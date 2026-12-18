# API 参考图像素范围

在 `f454cf0` 上用固定 SDK 和模拟 HTTP 运行[参考图回归](../../tests/integration/test_api_pipeline_a.py)中的 `test_a07_clip_finite_pixels_only_when_encoding`。同一端口分别接入两项列表和两帧张量，目标一张。

| 输入 RGB | 修复前 | 修复后请求中的 PNG 像素 |
|---|---|---|
| (-0.0001, 0.5, 1.0001) | 第一张触发范围错误 | (0, 127, 255) |
| (1.5, -0.2, 0.25) | 整组未提交 | (255, 0, 63) |

两种输入在修复后各发起一次模拟请求。解码 PNG 确认顺序与量化结果，原张量不变。含 NaN 或 Inf 的组仍在本地拒绝，模拟请求为零。未调用线上服务，未验证真实宿主和 GPU。

见 [IMG-09 变更](../../openspec/changes/archive/2026-12-17-fix-api-reference-range/tasks.md)。
