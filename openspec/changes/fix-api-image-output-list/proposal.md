# API 图像生成节点输出逐张列表

## Why

`MediaToolkit_GenerateImageByAPI` 的 `images` 输出当前是单个 `[B,H,W,3]` 批量张量。下游列表类节点（如「选择第 N 项（任意列表）」）把它当作一个列表项，选索引 0 会拿到全部 B 张图，无法取单张；ComfyUI-relayapi 的图像生成节点每次输出单张 `[1,H,W,3]`，列表取项自然成立。

## What Changes

- 槽 0 `images` 声明为输出列表（`is_output_list=True`）：按原请求编号升序逐张输出，每项为 `[1,H,W,3]` CPU float32 RGB 张量，项数等于成功数；尺寸对齐与居中补黑边规则保持不变。
- 下游按索引取项得到单张图片；非列表节点按项逐次执行；`response`、`status` 仍为单值。
- 同步更新规格、Schema 说明、生成帮助、清单与回归测试。
