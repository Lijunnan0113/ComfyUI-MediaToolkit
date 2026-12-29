# Gemini Aspect Ratio Specification

## Purpose

从基准图宽高得到可直连「API 图像生成」Gemini 分支的固定画面比例，保留用户对参考图和成图分辨率的独立选择。

## Requirements

### Requirement: GA-01 只读基准图尺寸

系统 SHALL 在 `MediaToolkit/图像` 唯一注册原生 V3 节点 `MediaToolkit_MatchGeminiAspectRatio`「Gemini 画面比例匹配」。仅有必填 `image`（图像，IMAGE）和输出 `aspect_ratio`（画面比例，COMBO）。以列表接收输入，输出非列表单值。使用普通缓存，无隐藏输入、输出根、外部依赖或额外控件。只读取形状，不扫描或搬运像素，不改变张量、不写盘、不加载模型、不调用服务。

#### Scenario: 单图与空值

- **WHEN** 输入形状为 [B,H,W,C] 的非空 RGB 或 RGBA 张量
- **THEN** 根据 W 和 H 返回一个固定比例字符串，通道、像素内容和帧数不影响结果
- **WHEN** 输入为空列表、空项、非张量、维度不为四、批量或宽高为零、通道数不为 3 或 4
- **THEN** 抛出指出图像输入问题的中文 ValueError，不输出默认值

### Requirement: GA-02 精确匹配固定比例

候选 SHALL 由 `GEMINI_RATIOS` 按原序排除 `auto` 得到。选择使 `abs(ln(W/H) - ln(a/b))` 最小的标签 `a:b`。比较 `max(W*b,H*a)/min(W*b,H*a)` 的精确值，并列取先出现者。不使用面积、像素档位、尺寸适配的容差或参考图内容。

#### Scenario: 命中与近似

- **WHEN** 分别输入与 14 个固定候选同宽高比的图像或其等比缩放副本
- **THEN** 均输出对应原标签，保留 21:9 的写法，不输出 auto
- **WHEN** 宽高为 1170×2532、3000×1000、1000×3000
- **THEN** 依次得到 9:16、21:9、1:4

#### Scenario: 精确并列

- **WHEN** 宽高依次为 374×1000、375×1000、376×1000
- **THEN** 依次输出 1:4、9:16、9:16。中间项与 1:4 和 9:16 等距，按协议顺序取 9:16

### Requirement: GA-03 整组输入仅产生一个比例

节点 SHALL 接收宿主列表与张量批次。各张量按各自宽高独立匹配，匹配一致时只返回一个比例。出现冲突时以中文 ValueError 提示选择一张基准图，不逐张触发下游。

#### Scenario: 一致的列表和批次

- **WHEN** 分别接入 12×16 和 18×24 两张图组成的列表、12×16 的双帧批次，将比例交给「API 图像生成」的 `aspect_ratio`，原图同时作为参考图，Gemini 分支生成张数设为 1
- **THEN** 两种情况均只发出一个模拟生成请求，`generationConfig.imageConfig.aspectRatio` 为 3:4，分辨率仍由下游决定，两张参考图的尺寸、像素和顺序不变

#### Scenario: 独立基准图和冲突

- **WHEN** 基准图只连匹配节点，比例交给 Gemini 分支
- **THEN** 请求包含匹配比例，基准图不会自动作为参考图发送
- **WHEN** 列表中包含 16:9 和 9:16 两张基准图
- **THEN** 在下游执行前报错，零上传、零生成
