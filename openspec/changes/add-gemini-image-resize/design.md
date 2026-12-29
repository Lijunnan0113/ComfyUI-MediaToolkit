# 从 1hewNodes 提取哪些逻辑

评审基线为 MediaToolkit `90dae4e` 和 [ComfyUI-1hewNodes `cf7e3d5`](https://github.com/1hew/ComfyUI-1hewNodes/tree/cf7e3d5465365f93d05afd82553aedefddf7db2f)。以下宽高均按像素、宽在前。GR 编号对应[功能规格](specs/gemini-image-resize/spec.md)。

## 一条处理路径

以 640×480 图像、固定 512×512、`crop` 为例。取正中间 480×480，缩放为 512×512。主掩码描述这张输出图的有效区域，整张为 1。需要与源图尺度接近的结果时，把这对主输出按同一比例缩放为 480×480。输入若带掩码，它和图像使用同一个裁剪框。

| 上游可核对位置 | 需要的行为 | 在 MediaToolkit 的安排 |
|---|---|---|
| [3.1 Flash 的预设与端口](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_31_flash_image.py#L13-L115) | 4 档各 14 个比例、7 个自动选项、默认值和两对输出 | 一张有序尺寸表同时生成选项和匹配候选，按下文校准 4 项 |
| [3.0 Pro 的匹配方法](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_30_pro_image.py#L139-L183) 和 [3.1 单档分支](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_31_flash_image.py#L139-L168) | 裸自动先选档，单档限定候选，双档联合匹配 | 一次选出目标宽高。省去单档查找后拼回预设字符串、再由父类查表的往返 |
| [3.0 Pro 的执行分支](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_30_pro_image.py#L245-L413) 和 [插值](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_30_pro_image.py#L449-L459) | 中心裁切、等比居中补边、直接拉伸，图像与掩码各自插值 | 只计算一次几何参数，按是否有输入补全对应输出，避免三套输入分支各复制三种变换 |
| [共享颜色与补边](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/utils/_image_ops.py#L566-L716) | 常量、每边均色、整图均色、边缘延拓、镜像、透明和 RGBA | 只提取该节点使用的补边功能。沿用 Torch 和 Pillow，无需复制通用图像工具库 |
| [3.1 的源尺度计算与输出](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_31_flash_image.py#L170-L224) | 参考面积、约分后的整数比例、从主结果再次采样 | 用整数尺寸计算参考面积，省去上游仅用来读取宽高的临时图像和掩码。保留最终采样顺序，不套用 3.0 的长边限制 |

### 代码边界

- `core/image_resize.py` 只处理尺寸数据和张量。用普通函数分别选尺寸、计算几何参数、执行像素变换和求源尺度。复用 `core/tensors.py` 的张量约定。`core/compositing.py` 中的 Logo 缩放包含预乘和不同插值，保持原用法。
- `nodes/image/resize_image_for_gemini.py` 只声明中文 V3 Schema，沿用 `validate_parameters`，调用核心函数，按端口顺序返回。`extension.py` 只注册新类。两端都接入时沿用 `nodes/image/smart_crop.py` 的批量及宽高一致约定。
- `core/api_protocols.py` 属于请求层，`IMG-02` 要求参考图保留原比例。该节点没有请求职责，无需导入生成协议、扩展其分辨率选项、读取密钥或同步模型控件。
- 不移植旧 ID、选项别名、连线探测、列表拆包、缓存指纹、动态加载和通用环境检查。两项媒体输入均缺失时给出简短提示，空白画布交给「图像或纯色背景」。上游即使选择默认 2k 与 4k 双档，无输入时也会生成 1024×1024。固定颜色支持完整写法，省去上游私有字母缩写与拼写错误默认为白色的分支。
- 上游采用 [Apache-2.0](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/LICENSE)。实现时注明参考文件、版本与改写范围，若直接改编源码则随交付保留相应声明和许可文本。运行时无需安装 1hewNodes。

## 尺寸证据

2026-12-28 按 `gemini-3.1-flash-image`、档位和比例逐项比对 [Google 的 3.1 Flash Image 表](https://aistudio.google.com/docs/image-generation#aspect-ratios-and-image-size)、[1hewNodes 的表](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_31_flash_image.py#L13-L74) 和 [Pydantic AI 的尺寸实现](https://github.com/pydantic/pydantic-ai/blob/5f2e1892f344bf070b19ef90669a27a57aef9933/pydantic_ai_slim/pydantic_ai/images/_google_geometry.py#L12-L34)。[GR-02](specs/gemini-image-resize/spec.md#requirement-gr-02-gemini-31-flash-image-尺寸表) 保存完整的 56 项拟用值。`0.5k` 对应请求档位 `512`。

| 比对结果 | 项数 | 选取依据 |
|---|---:|---|
| 三方一致 | 37 | 直接使用一致值。包含 512 档的 4:1、1:4 和 1k 以上的 21:9 |
| Google 表有差异，另两方一致 | 15 | 8:1、1:8 的全部 8 项，4:1、1:4 的 1k 至 4k 共 6 项，以及 21:9 的 512 档。Pydantic AI 对这几行明确注明实际 API 观测值，保留 1hewNodes 尺寸 |
| 只有 1hewNodes 值不同 | 4 | 512 档的 3:2、2:3、4:3、3:4，暂取 Google 与 Pydantic AI 一致的值，待原始回包核实 |

例如，Google 的 512 档 21:9 列为 792×168，Pydantic AI 的[回放测试](https://github.com/pydantic/pydantic-ai/blob/5f2e1892f344bf070b19ef90669a27a57aef9933/tests/test_images.py#L2480-L2505)核对请求中的 `imageSize` 和 `aspectRatio`，并直接读取返回 JPEG 的尺寸，得到 784×336。1k 档 1:8 则采用 352×2928，依据见[实测说明](https://github.com/pydantic/pydantic-ai/pull/5357)。按标签推导整数比例、将每档简单翻倍或统一对齐到 16 都会改错部分预设。

| 512 档待核实 | 上游尺寸 | 提案尺寸 |
|---|---|---|
| 3:2 / 2:3 | 624×416 / 416×624 | 632×424 / 424×632 |
| 4:3 / 3:4 | 592×448 / 448×592 | 600×448 / 448×600 |

上游[修订记录](https://github.com/1hew/ComfyUI-1hewNodes/commit/e8ddb8b0c1bcd4d6a03e6ef755dfbf5f00a9d0a5)提到按 16 对齐，不能由此确认这 4 项的服务端尺寸。本次未调用付费服务，也没有逐项取得原始返回图。复核时优先读取已有原始回包的图像头，记录模型 ID、请求档位、比例、日期和解码宽高，排除代理二次缩放、缩略图及保存后处理。若有差异，同步修订 GR-02、尺寸常量和独立测试期望，不在节点内探测服务。这里只约定本地输出，不能保证远端每次生成相同尺寸。

在离线进程中，将提案表提供给上游的选档与匹配方法，逐项以预设宽高作为输入。56 项经 `auto` 都选回自身。该检查验证表和匹配算法能配合使用，服务端尺寸仍以上述证据为准。

## 两个复现与一个对照

使用仓库固定 SDK `08ff3c11`、Python 3.15.3、Torch 2.15.0 CPU 张量离线执行上游节点，固定 `[0.5k] 512x512 (1:1)`，默认白色。下表记录上游结果，修正列为待实现的验收条件。

| 输入与操作 | 上游观察 | 原因与修正 |
|---|---|---|
| 仅接 640×480 RGB，`crop` | 主图 512×512，主掩码 640×480。接「遮罩质心裁剪」触发尺寸不一致。两张掩码均值都是 0.75 | [此处](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_30_pro_image.py#L296-L301)画出原图内的裁剪区域，随后源尺度又缩放了错误掩码。主掩码应为 512×512 全 1，源尺度掩码为 480×480 全 1 |
| 仅接 640×480 全 1、全 0 两张 MASK，遍历三种变换 | 四端口批量均呈 `1、2、1、2`，两帧掩码中心仍为 1、0 | [三处分支](https://github.com/1hew/ComfyUI-1hewNodes/blob/cf7e3d5465365f93d05afd82553aedefddf7db2f/nodes/image_resize/image_resize_gemini_30_pro_image.py#L303-L358)把配套图像批量写死为 1。用掩码批量生成配套图像，四端口都应为 2 |
| 黑白两帧配 0.75、0.25 软掩码，遍历三种变换 | 每个端口均有两帧，掩码中心值依次为 0.75、0.25 | 保持逐帧对应和灰度。补边时仅新增区域掩码为 0。只接图像的 `pad` 在该例中掩码均值为 0.75，属于正确结果 |

## 计算顺序和易错点

1. **匹配。** 预设名先确定候选范围，再执行 GR-03。实测上游 `auto (1k)` 下，2050×1000 对 1376×768 和 1584×672 的比例误差约为 0.13469、0.13961。两者都在容差内，后者面积更近。改为 2000×1000 时只剩前者。两例可检出直接取最近比例的错误。
2. **几何。** 令 `r=w/h` 为目标实际比例。裁剪时源偏宽就保留高度，宽取 `round(H×r)`，否则保留宽度，高取 `round(W/r)`。补边时乘 `min(w/W,h/H)` 后分别取整。两者都按 GR-04 居中。拉伸使用完整源矩形。图像和掩码共用这些整数，只在插值及边缘填充值上分开。
3. **配对。** 无掩码时按主画布有效区生成掩码。仅掩码时直接在主尺寸生成同批纯色图。两者都有时分别应用相同的框和偏移。掩码的数值不从图像 alpha 推导，补边颜色也不参与掩码运算。
4. **源尺度。** 主裁剪用最近整数，计算参考面积时按 GR-06 向内或向外取整。源尺度两路均从完成的主结果缩放，延续 3.1 的像素语义。例如 1376×768 约分为 43:24，1920×1080 源图裁切后的副本为 1935×1080。它可能略大于源图，也会继承主图缩放造成的细节损失。
