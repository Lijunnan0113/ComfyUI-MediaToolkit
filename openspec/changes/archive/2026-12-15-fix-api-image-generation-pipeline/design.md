# 三部分设计与接口约束

以 `0965545` 为基线。所有仓库路径从根目录解析。现行行为见 `openspec/specs/api-image-generation/spec.md`，新增行为见 [IMG-08 至 IMG-15](specs/api-image-generation/spec.md)。下文标为“建议”的实现方式可调整，验收结果保持一致。

## 1. 运行路径和责任分配

```text
V3 输入 → 解析当前分支 → 预检所有控件、地址和张量
  → 按输入顺序准备 M 张图 → RunningHub 等待全部上传成功
  → 为 N 个编号各提交一次 → 各自解析或查询 → 必要时隔离下载
  → 逐项更新进度 → 按成功的原始编号排序 → 组批、正文、状态
```

| 位置 | 责任和主要改动 |
|---|---|
| `nodes/image/generate_image_by_api.py` | `define_schema`、`_protocol_options`、`_validate_config` 对齐。`execute` 在启动并发前完成整批准备。`_run_concurrent` 汇总中断和进度。`_assemble_outputs` 与 `_format_status` 保留原编号 |
| `core/api_protocols.py` | 维护能力定义、素材与协议映射、RunningHub 上传和查询、终稿选择、正文提取。检查 `build_generation_request` 内的惰性编码是否重复 |
| `core/api_http.py` | 地址规范化、无重定向传输、剩余超时、取消检查、发送记录、隔离下载。保留可注入传输和时钟 |
| `web/` 与 Schema | 仅影响本节点的参数联动。保持既有 `web/api_key.js` 的密钥控件生命周期，不覆盖配色钩子、全局组件或其他节点 |
| `core/api_credentials.py`、`extension.py` | 现有凭据及公钥路由的回归范围。没有复现证据时不改加密协议 |

参照只读 `../ComfyUI-relayapi/nodes_image_generator.py` 的多行 STRING、比例表、Images 表单、`_extract_image` 和 `_rh_*`。此项目独立运行，不导入该包，不复制其错误回显、整段抓取链接、明文密钥保存或只取批次首帧的行为。

## 2. A · 参数联动与预检

### 2.1 保留 V3 实际形态

固定 SDK 为 `.agents/sdk-reference/SOURCE.json` 指向的 `08ff3c11`。宿主 `execution.py` 调用 `comfy_api/latest/_io.py` 的 `get_finalized_class_inputs` 与 `build_nested_inputs`。`is_input_list=True` 时，顶层协议是字典，选择值和叶子控件才是单元素列表。示意如下，省略其他字段。

```json
{
  "prompt": ["第一行\n第二行"],
  "api_format": {
    "api_format": ["v1/images"],
    "request_format": {
      "request_format": ["GPT Image 2"],
      "quality": ["high"],
      "moderation": ["low"]
    }
  },
  "aspect_ratio": ["4:5"],
  "images": {}
}
```

以上为 `execute` 收到的局部输入。API prompt 使用扁平路径，如 `api_format.request_format.quality`。测试从扁平输入进入 SDK，沿用 `tests/integration/test_api_generation_concurrency.py::run_node`，不要把手工拼好的字典当作唯一集成证据。提示词只去首尾空白，保留内部换行。禁止对字典或列表调用 `str()` 掩盖类型问题。

### 2.2 能力表与 UI

建议在 Python 中保持一份分支能力定义，由其生成 Schema 可声明的选项、前端联动元数据和后端允许值。顶层 `aspect_ratio` 保持原 ID，Schema 声明各分支比例的去重并集，实例控件筛选当前子集。验证 SDK 的 `extra_dict` 能否将元数据传到节点定义，若不能则从同一来源生成静态数据并测试一致性。禁止 JS 独立维护第二套比例表。

| 分支 | 比例来源与映射 | 有效附加选项 |
|---|---|---|
| Gemini `v1beta/models` | 保持 `GEMINI_RATIOS`，auto 省略 `aspectRatio` | 分辨率、思考强度、返回内容、Google 搜索 |
| Images 通用 `v1/images` | 原 `IMAGES_GENERIC_RATIOS` 加 4:5，auto 省略 `aspect_ratio` | 分辨率映射为 `image_size`，`response_format=url` |
| Images / GPT Image 2 | 原 GPT 比例加 4:5，保留 1:3、3:1，auto 对应 `size=auto` | 分辨率和比例决定 `size`，发送 `quality`、`moderation` |
| Chat `v1/chat/completions` | 通用比例，非 auto 在原提示词前加一次比例约束 | 隐藏分辨率和搜索，不把旧值写进正文或状态 |
| RunningHub `runninghub-/openapi/v2` | 通用比例，沿用 auto 明确映射到 1:1 的规则 | 分辨率转小写，画质只接受 medium/high |

**4:5 的决策依据**　现行 IMG-02 明确要求四协议支持三图换装的 4:5 用例，原通用比例表缺少它。保留原场景，补齐客户端映射。GPT Image 2 需要同步补比例数值和 1K 固定档。建议仅新增 4:5 的 1K 尺寸 `896x1120`，2K、4K 沿用现有换算并验证宽高均为 16 的倍数、最长边不超过 3840、像素不超过对应档预算且宽高比相对误差不超过 5%。该建议是本地映射，尚无真实服务验收。遇服务拒绝，提示当前模型或参数不兼容，不改比例重发。

**工作流兼容**　控件筛选不改变顶层字段的序列化次序。切换分支后，如旧比例无效，以下拉框外的控件提示标明需重选，保留可诊断的旧值直到用户明确选择。前端不提供非法值作为可选项，后端拒绝直接提交的非法组合。隐藏字段在宿主仍要求输入时保留合法占位默认值，执行时只消费活动字段。切换与恢复均不得清空、复制或重绑密钥。若现有宿主无法保留 ID 与控件顺序，先按治理规则提出迁移变更，禁止直接移动字段造成旧工作流错位。

### 2.3 地址与素材

- 先按结构校验 URL，再按路径段处理末尾版本。保留 HTTPS、主机、端口与代理前缀。`https://relay.example/proxy/v1/` 加 Images 编辑端点得到 `https://relay.example/proxy/v1/images/edits`。`/proxy/v1beta/` 加 Gemini 时仅一个 `v1beta`。不做全串替换，不探测地址。
- 区分用户填写的地址和用于构造请求的根地址。浏览器和 Python 现有 OAEP 标签均按填写地址去首尾空白及末尾斜杠计算。先按既有绑定规则校验密文，不能因拼接时去掉版本而让密文跨地址使用。环境变量只沿用原默认 API易 Gemini 条件，代理地址、自定义服务和其他协议均不继承。
- 逐个检查每个已连接的列表项与批次。`[有效批次, 空批次]` 也必须拒绝。按端口数字、列表序、批内序展开，保留重复。先判形状、通道、总数和值域，再将必要数据转为可编码的 CPU float32。避免在转型或截断后掩盖坏值。保留现有 RGB 量化、灰度复制和 RGBA 取前三通道策略，不改其他节点共用规则。

## 3. B · 先准备整批，再并发创建

### 3.1 素材和提交边界

设 M 为展开后的参考图数，N 为请求张数。先形成只读的有序素材组，再给 N 个任务共享。每张图允许压缩过程中多次尝试编码，最终结果只准备一份。Gemini 保持 1.5 MiB 单图和 6 MiB 组内压缩字节预算。Images 使用新的请求体或独立流，通用文件字段为 `image`，GPT 为 `image[]`。Chat 使用一条含全部参考图的用户消息。

RunningHub 的上传移出单次生成函数。仅在准备阶段对每个位置上传一次，按位置保存 URL，允许顺序上传或受控并发。所有位置成功后才启动 N 次创建。失败时不重传，阻止新操作，已开始的上传不能触发创建。准备结束后无需为已持有远端 URL 的 RunningHub 图片再次编码。严禁跨节点执行缓存上传地址。

| 操作 | 基址后的路径 | 是否计入已发 |
|---|---|---|
| 上传 | `/openapi/v2/media/upload/binary` | 否 |
| Gemini | `/v1beta/models/{model}:generateContent` | 是 |
| Images | `/v1/images/generations` 或 `/v1/images/edits` | 是 |
| Chat | `/v1/chat/completions` | 是 |
| RunningHub 创建 | `/openapi/v2/{model}/text-to-image` 或 `image-to-image` | 是 |
| 查询、结果下载、公钥获取 | `/openapi/v2/query`、经验证的结果地址、本包公钥路由 | 否 |

### 3.2 取消和超时

建议由批次协调者统一检查宿主中断并保存第一次中断，向本批工作单元广播停止信号。发起操作前再次检查，等待完成和轮询间隔均可中断。不能依赖所有线程无期限 `join()` 完成后才检查。不要让 `except BaseException` 把宿主中断变成普通单图错误。固定 SDK 中 `execution.py` 处理 `comfy.model_management.InterruptProcessingException`，需覆盖该类型和仅触发一次的行为。

优先选用可取消的传输并显式释放连接。若保留同步阻塞调用，必须证明等待能退出、在途读取有上限、迟到结果无副作用、资源最终可回收。仅给线程设 daemon 无法证明这些条件。若改用异步入口，验证固定 SDK 的异步归一化执行路径和中断传播，保留可注入测试边界。

生成调用各自从实际发起计时。RunningHub 独立轮询预算从该任务创建成功后开始，按 2、3、4、5、6、6… 秒等待。休眠前、唤醒后和查询前均检查取消与剩余时间，查询超时取 30 秒与剩余预算的较小值。预算不足不得再强行发起最少 1 秒的请求。成功终态取图，FAILED 终止，无法识别的状态给出受控错误，禁止重建任务。取消、超时、断线均不推断远端已撤销。

### 3.3 编号、进度与错误

用原始 1…N 编号贯穿所有阶段。每项保存当前阶段、是否进入创建传输、终态、成图与正文或安全原因。只有通过最后取消检查并调用生成传输的编号才记为已发，一次编号最多一次。请求已交给传输但未收到可确认结果时提示“远端结果未知，可能已计费”。不要依赖 `ValueError` 推断请求尚未发出。

预检失败直接指出控件。准备失败汇总已发 0 和整批未提交原因。正常并发按完成顺序更新进度，按原始编号排序输出。尺寸对齐使用成功列表中最小原编号，调整位置映射回原编号。继续使用 CPU float32 RGB、等比缩放、居中黑边及现有正文输出格式。中断单独传播，不返回部分结果。

## 4. C · 解析和凭据边界

- **Gemini**　首个候选中跳过思考段，分离文本。按出现顺序标记图片候选，即使明确的图片段缺少 data 也仍占据终稿位置。先选最后一段再解码。已声明为非图像的媒体不能替代图片。无 MIME 的既有有效响应继续按内容验证。
- **Chat**　按顺序遍历字符串和数组项。支持 `image_url.url`、字符串 `image_url`、文本中的图片 data URI、Markdown 图片及独立 HTTPS 图片行。裸 URL 仅检查路径后缀 `png/jpg/jpeg/webp/gif`，忽略大小写，查询串供下载使用。不能让 Base64 匹配吞掉下一行英文正文。移除所有识别出的图像载荷，仅下载或解码第一项。正文中的普通链接不触发下载。
- **Images**　保留 `data[0]` 的现有选择顺序。缺少 Base64 时允许现有 URL 字段，首选数据损坏不改源重试。输入 JSON 类型错误、空候选、字段缺失和解码失败均输出受控原因。
- **下载和诊断**　维持 64 MiB 下载上限、1 亿像素上限、HTTPS 校验、禁止重定向与下载不带 Bearer。先检查尺寸再转换像素。错误只公开本地映射的阶段、编号和受控原因，HTTP 状态可按数字映射。不要直接拼接远端字段、异常原文、响应片段或签名地址。正常模型正文与诊断分开处理。
- **密钥**　保留既有浏览器遮罩、公钥加密、同输入密文复用、进程私钥及外部客户端直填路径。不记录凭据，不自动改写旧文件。仅验证本节点控制的输出与诊断，不能据此保证外部客户端或旧工作流已脱敏。
