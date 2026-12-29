# Gemini 局部重绘目标宽高

2026-12-29 · 基线 `6ccb590` · 规格提交 `e43d1af` · [归档](../../openspec/changes/archive/2026-12-29-extend-gemini-aspect-ratio/) · [正式规格 GA-01 至 GA-05](../../openspec/specs/gemini-aspect-ratio/spec.md) · [节点帮助](../nodes/MediaToolkit_MatchGeminiAspectRatio.md)

## 离线结果

Linux，Python 3.15.3，PyTorch 2.15.0+cu132（CPU 和 meta 张量），NumPy 2.5.3。Comfy CLI 返回随包指南，端口、列表调度和缓存核对使用[固定 ComfyUI SDK](../../.agents/sdk-reference/SOURCE.json) `08ff3c11`。

- 在原实现上先运行新增断言，确认旧节点仅返回一个值且不接受遮罩或分辨率。实现后[节点回归](../../tests/integration/test_match_gemini_aspect_ratio.py)和[对应连线契约](../../tests/integration/test_native_schemas.py)共 121 项通过。只输入 1170×2532 图像时得到 9:16、1536、2752。比例可连 Gemini 的 COMBO，两个 INT 经执行器送入「取较大整数」，下游只执行一次，得到 2752。
- 1K、2K、4K 的 42 组尺寸与 [GR-02 测试基线](../../tests/unit/test_image_resize.py)一致，8K 的 14 组按 [Google 图像生成文档](https://aistudio.google.com/docs/image-generation)对应表核对。1000×1400 按 3:4 直接取 2K 的 1792×2400。尺寸适配的自动匹配和 63 个预设选项不变。
- 横图上 600×1100 的正值区域得到 9:16。全零使用原图，单点匹配 1:1，双帧两个点合并为 9×16。同样两点分作列表时逐项处理。另以 NumPy 种子 20261229 生成 512 组非连续遮罩，逐组用非零坐标极差加一或空白原图宽高对照，全部一致。
- 对照 AusBoss 的[遮罩包围框](https://github.com/ausboss/ComfyUI-AusBoss/blob/151369a08166736f0a75271ea84f34e900527129/nodes/_inpaint_crop_helpers.py#L67-L81)、[尺寸取整](https://github.com/ausboss/ComfyUI-AusBoss/blob/151369a08166736f0a75271ea84f34e900527129/nodes/_inpaint_crop_helpers.py#L500-L518)和[控件范围](https://github.com/ausboss/ComfyUI-AusBoss/blob/151369a08166736f0a75271ea84f34e900527129/nodes/node_inpaint_crop_stitch.py#L112-L154)。离线枚举 56 组，输出倍数 32、8、4 分别有 14、3、0 组需要向上取整。仅 8K 的 8:1 和 1:8 超过控件上限 16384。匹配节点保留 22528 原值。
- 62 个节点中仅此节点的 Schema 改变。重复导出 64 份生成文件，内容逐字节一致。58 条迁移映射及文档、两份冻结契约与基线相同。

## 模拟请求与缓存

固定 SDK 执行，替换 HTTP 传输。生成张数为 1。

| 场景 | 结果 |
|---|---|
| 只传比例 | 14 种比例各一次请求，基准图不随比例发送。另用遮罩匹配 9:16，选择 `gemini-nano-banana-3` 和 8K，目标宽高 6120×10880，模拟请求中仅含提示词和生成配置 |
| 红、绿两张参考图 | 12×16 与 18×24 列表、12×16 双帧批次均得到 3:4 和 1792×2400。下游分别选 2K、8K、512，每种组合只请求一次。解码两张参考图，尺寸、顺序、像素完全一致 |
| 比例冲突 | 图像列表或遮罩列表产生不同标签时，报错且零请求 |
| 模拟重排 | 发送前取消、401、重排成功、原样重排、更换同一比例的基准图、仅改匹配档位，累计请求数依次为 0、1、2、2、3、4。最后一次裁剪目标为 5504×3072，API 仍为 16:9 和 2K |

## 验收边界

全量测试从 1598 项通过增至 1678 项通过，0 项失败。两次均跳过 172 项，其中旧源码缺失 136 项，缺少 colour-science 36 项。1299 条警告来自固定 SDK 的 asyncio 弃用提示。Ruff、OpenSpec 严格校验和交付清单校验通过。

未在用户宿主运行 ComfyUI 或 AusBoss，未使用 GPU、下载模型或调用付费 API。真实连线、保存重载、裁剪结果、服务端支持范围与实际回图尺寸待[用户手动验证](../手动验收清单.md#gemini-画面比例匹配)。

## 共用遮罩与裁剪档位

2026-12-29 · 基线 `9b77dfe` · 规格提交 `a584b83` · [审查修正归档](../../openspec/changes/archive/2026-12-29-refine-gemini-crop-matching/) · [回归测试](../../tests/integration/test_match_gemini_aspect_ratio.py)

先在旧实现运行新增测试，126 项中有 2 项失败。修正后全部通过。

| 检查 | 旧实现 | 修正后 |
|---|---|---|
| 8 张 3840×2160 图共用一张遮罩，正值区域 900×1600 | 像素校验、包围框计算和比例匹配各 8 次 | 各 1 次，同样输出 9:16、1536、2752 |
| 模拟 API 模型增加 512 档位，3:2 图选 512 | 控件出现 512，查表引发 KeyError | 仍只提供 1K、2K、4K、8K，查表前抛出中文 ValueError |

CPU 与 meta 张量对照覆盖二维和三维遮罩、全零及局部正值、共用和逐项配对、RGB 和 RGBA、不同批量和宽高、全部四档。216 组输出和 648 组异常信息均与基线相同。修改共用遮罩后再次执行会重新计算。两个独立遮罩仍计算两次。

重新导出后 Schema、节点帮助、迁移映射均无差异。Comfy CLI 1.30.0 返回随包指南，实际列表调度用固定 SDK `08ff3c11` 校验。模拟请求覆盖参考图、缓存、取消和重排。全量 1683 项通过，跳过项与基线一致（旧源码缺失 136 项，缺少 colour-science 36 项）。真实宿主、AusBoss、GPU 和线上服务未运行。
