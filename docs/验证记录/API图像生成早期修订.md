# API图像生成早期修订

历史记录 · [返回验证报告](../验证报告.md)。以下数据和限制对应当时的版本。同一功能的多次修订按时间倒序排列，当前凭据与请求规则见[正式规格](../../openspec/specs/api-image-generation/spec.md)。

**2026-12-15 Gemini 参考图原尺寸传输**（`preserve-api-reference-resolution`，规格 `fe85b1d`）

- 基线 `da5bec2` 在内存模拟中将 2304×300 的单图缩小为 1152×150，5 张 680×680 图触发本地 6 MiB 限制，整批未提交。修改前 3 项新增或改写的目标用例均失败。
- 已移除 Gemini 单图及整组上传字节预算和降采样，复用原尺寸 RGB PNG 编码。固定 SDK 与模拟传输下重新解码请求，单张 PNG 2,076,841 字节，5 张 PNG 合计 6,949,267 字节，均保留原始宽高及量化后的 RGB 像素。另验多次生成的图片顺序和完整性、自定义地址返回 HTTP 413 时明确提示且未重发、编码异常时零提交与脱敏。
- 全量离线 655 通过、172 跳过，Ruff、Python 编译、OpenSpec 严格校验及交付校验通过。未连接用户宿主或调用付费 API，未验证真实服务端限制及高并发时的峰值内存。

**2026-12-15 API 图像生成并发上限、SSL 诊断与原尺寸输出**（`limit-api-image-concurrency`，规格 `43b41a8`）

- 基线 `d45ae04` 用 6×8、4×4 的模拟 PNG 得到两个 6×8 输出，第二张经插值与补边。用户要求保留每张解码后的原分辨率。现按编号直接交付各自的 RGB 张量，输出仍为 IMAGE 列表。生成前的参考图编码预算不变。
- 固定 SDK 离线回归覆盖控件末尾追加、旧输入缺省、非法参数预检、首项阻塞时成功与失败均释放名额、1～16 路并发、RunningHub 查询与下载占用名额、中断后停止补位、乱序输出及原图像素。传输模拟覆盖直接与 URLError 包装的 SSL 异常、证书与 EOF 分类、未知字段脱敏、上传及下载、网络计时和单次提交。模拟串行等待 80 秒后第二项发起，独立记录其 3 秒网络等待。
- 另用内存 PNG 模拟 5 张小参考图、auto 4K、目标 3、默认并发 2、超时 600 秒。阻塞第 1 项直至第 3 项启动，第 2 项先完成，第 3 项注入 SSL 提前结束异常。仅发起 3 次，输出依序为 3896×4416、3840×4364，逐像素核对两张 RGB 数据与原图一致。此模拟不代表用户真实异常的原因。
- 全量离线 653 通过、172 跳过。Ruff、Python 编译、OpenSpec 严格校验及交付校验通过。未访问付费 API，未操作用户宿主。实际控件及旧工作流重载、真实网络诊断和服务端并发行为待用户验证。

**2026-12-15 API 图像生成控制台日志**（`redesign-api-image-logs`，规格 `c1179cb`）

- 基线 `512c614` 在内存模拟 HTTP 200、声明 100 字节但只提供 3 字节时只显示 IncompleteRead 和费用风险。旧实现等整批完成才按编号打印，日志无法反映完成顺序。
- 现按批次短编号关联，协调线程收到完成事件就记录对应原编号。等响应头从进入传输开始计时，包含连接、发送和服务端等待。读取耗时与字节数针对 HTTP 响应体，不能直接当作模型推理耗时或解码后图片大小。诊断只显示通过检查的请求 ID。输出、并发、已发计数、取消和重试策略保持原行为。
- `tests/integration/test_api_diagnostics.py` 的 15 项离线回归使用固定 SDK 和模拟传输。将其他两张阻塞至第 3 张失败日志出现，确认第 3 张报告已收 3 字节、缺 97 字节，状态与图片保留 1、2。分块中断只报下界。另验等待与读取时间、限流、查询、下载、取消及脱敏。全量 635 通过、172 跳过，Ruff、OpenSpec 严格校验及交付校验通过。
- 用户宿主实际日志呈现、API易是否返回可用请求 ID、实际断点和计费状态均未验证。本次未访问付费服务。

**2026-12-15 API 去除连接前 DNS 校验**（`remove-api-dns-precheck`，规格提交在前）

- 变更。按用户决定移除 `1013e6f` 引入的连接前 DNS 解析校验（`_GuardedHTTPSHandler`、`_ensure_connection_destination` 及 fake-ip 占位段豁免）与仅服务于它的传输层 `TransportError` 透传分支；节点不再在连接前解析域名，域名解析与连接完全交给系统网络栈与本机代理。保留本地字面地址预检（非 HTTPS、凭据、查询串、完整端点、回环/私网/链路本地/CGNAT/保留地址/本地域/尾点/短写/进制 IPv4 仍拒绝）。
- 验证。删除旧的连接前校验测试并新增 2 项回归（字面私有/保留地址在零 DNS 解析下拒绝；`default_transport` 在调用 HTTPS 处理前不调用 `getaddrinfo`），全量 620 通过 / 172 跳过；Ruff、`openspec validate --all --strict` 与交付校验通过。宿主真实连接与付费生成待用户手动验证。

**2026-12-15 API 连接前 DNS 校验放行本机代理 fake-ip 并透出受控拒绝原因**（`fix-api-dns-guard-fakeip`，规格提交在前）

- 复现。用户宿主实测节点 146 在 Gemini 生成请求发出前约 70 ms 全部失败，诊断仅为 `生成请求传输失败（ValueError）；远端结果未知，可能已计费`。根因是 `1013e6f` 新增的连接前 DNS 校验将本机 TUN/代理 fake-ip 解析结果（如 `198.18.0.0/15` 与 Mihomo 默认 IPv6 段 `fc00::/18`）按内网目标拒绝，且 `_post` 的通用异常分支把校验抛出的受控 `ValueError` 改写成仅含类型名的笼统失败。离线以模拟 `getaddrinfo` 复现同一文案（`tests/integration/test_api_transport_guard.py` 修复前 18 失败 / 1 通过）。
- 修复。`_ensure_connection_destination` 仅对解析结果放行 `198.18.0.0/15` 与 `fc00::/18` 占位地址（字面 IP、回环、私网、链路本地、CGNAT、真实 ULA `fd00::/8` 等仍拒绝，任一解析地址不被允许即拒绝）；拒绝原因改为受控 `TransportError` 并被 `_post`/`download_image_bytes` 原样透出到单项失败原因、状态与错误汇总，同时给出 TUN/fake-ip 提示。主机校验、重定向与凭据规则未改。
- 验证。新增 19 项离线回归，全量 637 通过 / 172 跳过；Ruff、`openspec validate --all --strict` 与交付校验通过。宿主真实连接、fake-ip 环境路由与付费生成结果待用户手动验证。

**2026-12-15 API 图像生成输出改为逐张列表**（`fix-api-image-output-list`，规格 `77fba44`）

- 复现。用户宿主实测：生成 3 张后接「选择第 N 项（任意列表）」，索引 0 预览得到全部 3 张。原因是槽 0 `images` 为单个 `[B,H,W,3]` 批量张量，列表节点将其视为一个列表项；ComfyUI-relayapi 图像生成节点每次输出单张 `[1,H,W,3]`，列表取项成立。
- 修复。槽 0 `images` 声明 `is_output_list=True`（显示名「图像列表」），成功图按原请求编号升序逐张组成 `[1,H,W,3]` CPU float32 列表输出，项数等于成功数；尺寸对齐与居中补黑边规则不变（`align_images_to_base` 返回逐张列表）。下游列表节点按索引取单张，普通非列表节点按项逐次执行；`response`、`status` 保持单值。
- 验证。新增 `tests/integration/test_api_generation_concurrency.py::test_images_output_is_per_image_list_selectable_by_index`（逐张形状、像素、`is_output_list` Schema 与 `GET_NODE_INFO_V1` 标志）；既有输出断言改为列表形态，其余行为断言不变。全量离线 618 通过 / 172 跳过；Ruff、OpenSpec、帮助导出与交付校验通过。宿主画布中「选择第 N 项」取单张的实际效果待用户手动验收。

**2026-12-15 API 节点审查 Critical/High 修复**（`fix-api-node-review-critical-high`，规格 `d1998eb`）

- 五维审查（协议传输、凭据前端、仓库集成、测试规格、relayapi 对照）经对抗核验确认 1 Critical、4 High。修复：Vue 编辑期间明文不再写入 `widget.value`（工作流序列化与队列内嵌工作流只含遮罩，编辑期明文仅存于输入元素与内存态 `_realKey`，真实前端 1.61.21 复测通过）；`_check_public_host` 规范化并拒绝尾点、短写/十进制/十六进制/八进制 IPv4、CGNAT 与本地域，默认传输在连接前解析域名并拒绝任一非全局解析地址（SSRF 防护）；本机密钥恢复要求节点 ID 与 Base URL 精确匹配且遮罩逐位一致（全圆点旧遮罩兼容），记录读取失败不再被空库覆盖、写入失败不再误报成功；模型名仅对 URL 路径段协议（Gemini、RunningHub）拒绝 `/`，JSON 协议允许厂商前缀；RunningHub 查询遇瞬时传输失败或无法解析响应时在 600 秒预算内继续轮询。
- 验证。全量离线测试 617 通过/172 跳过；Ruff、`node --check`、OpenSpec 与交付校验通过。

**2026-12-15 参考图端口支持空批次输入**（`support-empty-reference-batches`，规格提交在前）

- 复现。用户日志 `参考图端口 5 第 1 张收到空批次：请检查上游输出`：上游输出 0 帧 IMAGE 批次时整批被拒，无法走「有图用图、无图文生图」的工作流。
- 修复。`core/api_protocols.py` 的 `collect_reference_images` 将空端口值、空列表与 0 帧批次张量视为该端口无参考图并跳过；同端口有效帧与空项混合时保留有效帧按序展开。坏图（通道、维度、非有限、越界、非浮点、超上限）仍整批拒绝。Schema 提示与回归测试同步更新。
- 验证。全量离线测试 617 通过/172 跳过；Ruff、OpenSpec 与交付校验通过。

**2026-12-15 API Key 改为 relayapi 式本机记录且不校验遮罩**（`fix-api-key-relayapi-parity`，规格提交在前）

- 复现。宿主重启后仅含遮罩的工作流在排队校验被拒：“Custom validation failed for node: api_key - API Key 仅剩遮罩，请重新填写完整密钥”。根因是上一版仅把密钥暂存在进程内存，拉取新代码重启宿主后记录清空，而普通工作流只保存不可逆遮罩。
- 修复。按 ComfyUI-relayapi 的 `relay_config.json` 节点设置持久化：`core/api_credentials.py` 恢复节点目录 `api_key_store.json` 读写（按节点 ID，权限 0600，原子写入，已加入 `.gitignore`）。提交遮罩或重启宿主后从该节点记录恢复同一密钥，更换服务地址仍沿用节点记录；删除节点 `validate_inputs` 遮罩拒绝及 `masked_key_error`/`has_saved_key`，排队校验不再拦截遮罩。执行阶段遮罩无节点记录、旧版密文占位或无效字符仍抛受控错误且不回退环境密钥。`tests/conftest.py` 将记录路径隔离到每个测试的临时目录，避免写入仓库根目录。
- 前端对齐。`web/api_key.js` 按 ComfyUI-relayapi 的 `_realKey`/`callback`/`serializeValue` 遮罩模型重写：控件编辑直接写真实值、失焦显示遮罩，Vue 画布编辑期间不回写遮罩避免逐字输入拼入圆点；Vue 粘贴整栏替换，经典画布弹窗粘贴时全选替换。真实前端包 1.61.21 的 Vue 与经典画布实测逐字输入、粘贴、重载遮罩与清空提交值正确。
- 验证。全量离线测试 616 通过/172 跳过；Ruff、`node --check`、OpenSpec 与交付校验通过。未连接真实宿主；旧工作流在密钥已无任何本机记录时仍需重填一次，此后重启宿主不再丢失。

**2026-12-15 API 节点实现审查（真实前端与 SDK 执行路径）**

- 修复真实前端问题。Vue 画布直接逐字输入 API Key 时，每次按键经响应式表单回写会把旧圆点遮罩拼入新值（真实前端复现最终序列化值含 `•`，排队会再次报遮罩错误）。`web/api_key.js` 现将 Vue 控件设为只读并在点击时打开与经典画布相同的遮罩弹窗；弹窗内可键入或粘贴完整密钥后回车，保留原生 paste 兜底。`tests/verify_api_key_js.js` 增加弹窗键入/粘贴回归；以真实前端包 1.61.21 的经典与 Vue 两种模式复测粘贴、重载、键入、取消、覆盖、清空，页面无异常。
- 宿主路径核对。用固定 SDK `execution.py` 实际 `validate_inputs`、`get_input_data` 与 `_async_map_node_over_list` 验证：仅遮罩且无内存记录在排队校验拒绝；明文执行后写入进程内存；重载遮罩从内存恢复；连线 `prompt`/`api_key`/参考图与真实 `GET_NODE_INFO_V1` 入参正确；前端 `serializeValue` 与工作流仅保存遮罩，协议联动在两种画布实测通过。未连接真实 ComfyUI 宿主或付费 API；重启宿主后仅遮罩工作流须重新填写一次。
- 验证。全量离线测试 616 通过/172 跳过；Ruff、`node --check`、OpenSpec 与交付校验通过。

**2026-12-15 API Key 改为仅进程内存暂存**（`fix-api-key-memory-only`，基线 `2f6fc0c`，规格 `6372b48`）

- 变更。用户要求直填密钥不落盘。`core/api_credentials.py` 删除 `api_key_store.json` 读写与 `.gitignore` 条目，改为当前 ComfyUI 进程内存 `_saved_keys`（按节点 ID 与 Base URL）；同进程重载工作流仍可从遮罩恢复，重启宿主或更换进程后需重填。排队请求提交完整密钥、工作流只存遮罩、粘贴替换与环境变量规则不变。
- 测试隔离。核查发现 `test_api_review_round2` 的 `CurrentNodeContext(node_id="42")` 会经执行上下文触发保存，测试曾在仓库根目录生成 `api_key_store.json`（已删除）。`tests/conftest.py` 现于每项测试前后清空内存记录，定向回归未再生成文件。
- 验证。`tests/integration/test_api_key_widget.py` 6 项覆盖无 WebCrypto 加载、遮罩、粘贴、内存恢复、重启清空重填、校验与执行；全量离线 616 通过、172 跳过；Ruff、JS 检查、帮助导出、OpenSpec 与交付校验通过。未操作用户宿主；真实宿主 HTTP 127.0.0.1 行为待手动验收。若上一版本曾在本机生成 `api_key_store.json`，请手动删除，新版本不再读取。

**2026-12-15 API Key 遮罩改为 relayapi 式本机保存**（`fix-api-key-local-storage`，基线 `47e1e60`，规格 `d0cb11d`）

- 复现。用户经 HTTP 访问 127.0.0.1 的宿主日志在排队校验阶段拒绝 `api_key` 遮罩字面量。旧实现依赖浏览器 `crypto.subtle` 在安全上下文做 RSA-OAEP 加密，并把密文绑定首次提交的 Base URL；重载工作流、重启宿主或切换地址后只能重填，非 HTTPS/localhost 访问无法加密。新测试删除 `globalThis.crypto` 加载前端即暴露旧路径依赖；直接以遮罩调用旧校验得到同一错误。
- 修复。参照 ComfyUI-relayapi@aa5173f 的输入与显示分离：`web/api_key.js` 只在控件与普通工作流显示遮罩，`serializeValue` 返回完整密钥，不依赖 Web Crypto、HTTPS 或 localhost；宿主按节点 ID 与 Base URL 将直填密钥记录到节点目录 `api_key_store.json`（权限 0600，已加入 `.gitignore`）。重载仅剩遮罩时，排队校验与执行从本机记录恢复同一密钥；无匹配记录、地址不符或旧版密文占位仍阻止生成且不回退环境变量；显式清空删除记录；保留经典/Vue 整栏粘贴替换。删除 RSA 公钥路由、加解密代码与 `cryptography` 依赖；Schema 增加 hidden `unique_id`，同步说明与帮助。图像计算、协议分支与计费策略未改。
- 验证。`tests/integration/test_api_key_widget.py` 6 项与 `tests/verify_api_key_js.js` 覆盖无 WebCrypto 加载、遮罩、粘贴替换、清空、重载恢复及节点执行。全量离线 616 通过、172 跳过（旧来源缺失 136，colour 缺失 36）；Ruff、`node --check`、帮助导出、OpenSpec 与交付校验通过。未连接用户宿主或调用付费服务；HTTP 127.0.0.1 的真实加载与界面行为待用户手动验收。旧版仅存遮罩的工作流首次运行需重填一次并写入本机记录；本机记录含明文密钥，请勿分享。

**2026-12-15 API 图像生成死代码清理**（基线 `9828e30`，规格 `b710722`）

- 清理未读取的协议字段、备料后的原始像素引用、重复校验及无效重选标记。与基线对照，固定 SDK 导出和 39 组 GPT Image 2 尺寸一致。五条分支按有无参考图、合法比例和分辨率组合，共 366 组，每版 597 次模拟请求。地址、请求体摘要、超时、成图像素、正文与状态一致。
- 离线测试 612 通过、172 跳过（旧来源缺失 136，缺 colour 36）。新增 4 项尺寸和类型检查，移除 2 项重复执行。修正中断测试中对响应字节的二次调用。隔离 Chrome 运行前端 1.61.21，经典和 Vue 画布比例提示、重选恢复及 17 份密钥排队数据复验通过。未操作用户宿主或调用付费服务。

**2026-12-15 API 图像生成密钥粘贴修复**（`fix-api-key-paste`，基线 `fd90ec5`，规格 `69fd8cd`）

- 节点 136 的用户日志显示，工作流运行 142.59 秒后在解密前拒绝遮罩。未附工作流，实际前端版本未知。用 [ComfyUI 0.49.1 默认依赖](https://github.com/Comfy-Org/ComfyUI/blob/v0.49.1/requirements.txt)中的前端 1.61.21 复现。重载后点击圆点中间并粘贴，旧控件把含圆点的整段输入替换为八个圆点，模拟队列收到遮罩。先全选再粘贴可正常加密。旧测试直接赋值，未覆盖输入框的光标位置和粘贴事件。
- 修复了经典弹窗与 Vue 输入框的整栏替换。显式粘贴八个圆点也会清除旧密钥的可用状态。只剩遮罩时显示重填提示，V3 排队校验拒绝含遮罩的字面量，连线值仍在执行时检查。重复粘贴相同值且地址和进程公钥未变时，复用原密文以维持缓存签名。清空后不复用。未改变图像计算和输出数值规则。
- 浏览器验证使用隔离 Chrome 加载官方前端静态包，节点定义来自固定 SDK，浏览器请求、WebSocket 和生成服务均为模拟。经典与 Vue 画布均实际点击输入框、Ctrl+V、点击运行。检查重载、换 Key、重复粘贴、清空、仅剩遮罩及弹窗取消。1.61.21 产生的 17 份队列请求分别经固定版与 [0.49.1 执行器](https://github.com/Comfy-Org/ComfyUI/blob/v0.49.1/execution.py)的校验及输入调度函数离线回放，均配固定 SDK。每轮 13 份通过，鉴权头匹配预期测试值，模拟成图成功。4 份遮罩在校验阶段拒绝。工作流不含测试密钥或执行密文。另在前端 1.55.14 两种画布核对了粘贴与队列内容。
- 回归测试见 `tests/integration/test_api_key_widget.py` 与 `tests/verify_api_key_js.js`。全量离线 610 通过、172 跳过（旧源码缺失 136，colour 缺失 36）。Ruff、Python 编译、JS 语法、帮助重复导出、OpenSpec 和交付清单检查通过。Comfy CLI 使用内置备用知识。未连接用户宿主，Windows 整合包、其他扩展组合和真实付费服务待用户手动验证。

**2026-12-15 API 图像生成运行边界复查与修复**（`fix-api-image-runtime-boundaries`，基线 `fb5f807`，规格 `7f66135`）

| 复现输入 | 修复前 | 修复后及回归证据 |
|---|---|---|
| 宿主重建 Images 请求格式控件，不触发自造的添加事件 | GPT Image 2 仍无 1:3，恢复合法比例后待重选标记仍在 | SDK 导出的节点定义交给 Node.js stub，重建、重载、重新选择及双实例均通过。非法值保留，标签提示重选，合法后恢复。五条分支逐一验证所有允许比例的模拟请求体 |
| 一个端口混合有效批次与空列表，或 Chat 留有旧分辨率 | 空列表被跳过而生成 1 次，旧值会阻止 Chat 执行 | 空项整批拒绝，生成 0 次。非活动值不参与业务校验与服务请求 |
| 传输前触发停止，或返回时中断 | 已取得的 opener 仍可调用 1 次，迟到响应仍被解析，工作线程独立更新进度 | 停止后新增请求和登记数均为 0，迟到响应不进入成图解析。协调线程按完成顺序更新。同批部分构造失败按实际传输记录提示费用 |
| Gemini 空终稿对象、Chat 内联图与英文正文、损坏的首选图片 | 会选草稿、留下空标记、吞正文或下载下一张 | 禁止回退，保留正文，坏数据只报本项失败，额外下载 0 次 |
| 地址、编码、构造、下载响应头和非对象 JSON | 模拟敏感标记进入异常或日志，部分分支仅显示 AttributeError | 本地阶段提示，不回显原文。编码或构造失败均为已发 0 |

- 新增 `tests/integration/test_api_runtime_boundaries.py` 23 项。第一批 20 项在基线为 17 失败、3 通过，后续 3 项损坏首图用例在修复前全部失败。前端另有 JS 复现测试。既有 API 回归及新增项合计 253 通过，19 项中断、并发、进度相关测试连续三轮通过。
- 全量离线 609 通过、172 跳过（旧来源缺失 136，缺 colour 36）。固定 SDK 在 Python 3.15 下产生 289 条 asyncio 弃用警告。Ruff、Python 编译、JS 语法、OpenSpec 严格校验和交付清单检查通过。Schema 导出两次一致，变化仅为移除 Chat 的无效请求格式元数据。
- Comfy CLI 使用内置备用知识。动态控件参照[官方动态组件实现](https://github.com/Comfy-Org/ComfyUI_frontend/blob/main/src/core/graph/widgets/dynamicWidgets.ts)及[控件变更事件](https://github.com/Comfy-Org/ComfyUI_frontend/blob/main/src/lib/litegraph/src/widgets/BaseWidget.ts)。离线控件模拟不代表实际宿主渲染。未操作用户 ComfyUI、未调用付费接口。已交给网络栈的请求可能继续运行，无法保证远端取消或免计费。

**2026-12-15 API 图像生成第二轮修订**（`fix-api-image-generation-review-round2`，规格 d30a5e9，基线 6b22e88，实现提交见 git log）

- 复现（独立复查 `tests/artifacts/review-6b22e88/{REVIEW.md,review.py,review.log}`，固定 SDK + 模拟传输 + Node 探针；18 项观察在 6b22e88 全部复现）。P1：工作线程一次性中断被计为单图失败（已发 2、成功 1）；协调线程捕获中断后放行迟到响应仍触发下载；上传阶段取消后 350 ms 仍存活；前端用自造控件结构，真实 SDK 结构下回调未绑定，无效比例被静默改为 auto；opener 抛出的 ValueError 与 URL 解析器原文进入状态；上传顶层 JSON 数组泄漏 AttributeError；构造阶段失败 opener 0 次却报已发 1；上传超时附带"可能已计费"。P2：`[有效批次, 空批次]` 混合输入静默丢空批次；像素上限在 convert 之后检查；Chat 裸 URL 与 Markdown 图片排序颠倒；`/help?example=demo.png` 被当作图片；进度引用不存在的 `comfy_execution.progress_hook`，SDK 进度事件 0。范围：参考图量化由截断改为四舍五入（0.5→128），新增未登记的单图 5000 万像素上限。
- 修复。中断：按官方 `comfy.model_management.InterruptProcessingException(BaseException)`（08ff3c11 第 2184 行，已核对上游源码）识别，`BatchControl.check_cancel` 捕获 BaseException，任一线程首次捕获即保存原异常并置停止信号；协调者按 50 ms 轮询，中断后立即退出等待；迟到响应在解析/下载前再次检查停止；RunningHub 上传在工作线程执行并由协调者轮询停止（系统网络栈内请求按超时结束，文档化边界）。已发：`BatchControl.opener` 包装器在生成创建请求进入传输时登记 `{编号: "generation"}`，上传/查询/下载不登记，汇总由记录计算。诊断：`_post` 按 kind（generation/upload/query）给阶段与费用提示，任意 opener 异常只公开类型名且 `from None`；URL 解析器原文替换为固定受控原因；上传响应顶层非对象按受控原因拒绝；`PreparationError` 转译切断异常链。参考图：空批次张量保留为 None 占位逐项拒绝；量化恢复基线截断（0.5→127）；删除 `REFERENCE_MAX_PIXELS`。解析：`Image.open` 后先读尺寸拒绝再 convert；Chat 三类标记与裸 URL 按文本偏移合并，裸 URL 只检查 `urlsplit().path` 扩展名。进度：`comfy_execution.progress.get_progress_state().update_progress(node_id, done, total)`，节点 ID 在协调线程从 `get_executing_context()` 取得后传入（工作线程不继承 contextvars）。前端：元数据读 `nodeData.input.required.api_format[1].mediatoolkit`（`GET_NODE_INFO_V1` 实际形态），比例写 `options.values`，无效比例保留原值并标记待重选（`__mtkPendingReselect` + 序列化守卫 + 控制台提示），`onWidgetAdded` 绑定延迟子控件回调，`onConfigure` 重载后重新应用；移除 `aspect_ratio` 上重复的 `ratios_by_branch`。
- 验证。新增 `tests/integration/test_api_review_round2.py` 21 项（R1 中断 4、R4 已发 3、R3 诊断 4、R5 1、R6 1、R7 3、R8 2、R9 2）；JS stub 改为真实 SDK 结构 + 官方 ComboWidget；既有测试更新：中断桩改 BaseException 继承、进度测试改为 patch SDK 注册表（不替换 `_progress`）、限流用 HTTP 429 而非传输异常、dtype 一致性改为锁定基线截断值、`ratios_by_branch` 断言改为单一来源。全量 586 通过、172 跳过（原因同上轮）；Ruff、`node --check`（api_key.js、api_linkage.js）、帮助文档两次生成幂等、交付校验 230 文件、`openspec validate --all --strict`、`git diff --check` 通过。修复后对照探针 `tests/artifacts/review-round2-fixed/probe.{py,log}`：18 项全部为修复后输出（中断传播、无第二项提交、迟到下载 False、上传 350 ms 内退出、已发 0/0、无标记泄漏、像素拒绝先于 convert、候选顺序 first→second、查询串链接不选中、SDK 进度 2、量化 127）。未调用付费服务，未操作宿主。
- 待用户手动验证。真实画布切换协议后的比例下拉与待重选提示、工作流重载、Windows 宿主中断按钮行为（BaseException 传播至 execution.py 的处理路径）、进度条显示。

**2026-12-15 API 图像生成流水线修复**（`fix-api-image-generation-pipeline`，规格 ff44415，实现提交见 git log）

- 复现（基线 0965545，固定 SDK + 模拟传输，脚本 `tests/artifacts/probe_fix_pipeline_baseline.py`）。五分支选 4:5 仅 Gemini 可发请求，Schema 比例固定为 Gemini 表；RunningHub M=3、N=4 实测上传 12 次，一次上传失败后仍创建 3 个任务；取消测试未让请求阻塞；Markdown 图片签名串进入正文；Images 缺 b64 时无受控原因。
- 修复。A：`PROTOCOL_CAPABILITIES` 单一来源，Schema 公布比例并集、`ratios_for` 按分支预检，`extra_dict.mediatoolkit.branches` 驱动 `web/api_linkage.js`（比例子集、非活动字段隐藏、无效旧值重置、实例隔离）；代理前缀下版本段只拼一次；参考图通道/dtype/非有限/越界在编码前拒绝。B：`prepare_batch_media` 在并发前完成编码与上传（每位置一次），任一上传失败即「已发 0、整批未提交」；`BatchControl` 记录首个宿主中断、广播停止，协调者轮询中断并在响应阻塞时退出；轮询预算 2/3/4/5…共 600 s，假时钟验证；进度按原编号，尺寸基准与调整编号映射回原编号。C：Gemini 跳过思考段取最后一个图片段，终稿无效不回退草稿；Chat 有序扫描 data URI/Markdown/image_url/独立图片行，只下载第一项并从正文移除图像载荷，Base64 不跨行；Images 类型错误受控；`TransportError` 只公开阶段与异常类型，状态/日志/异常链无服务端正文。
- 验证。新增 A/B/C 回归 133 项（`test_api_pipeline_{a,b,c}.py`）+ JS 联动 stub；全量 565 通过，172 跳过（旧来源目录缺失 136、colour 缺失 36）；Ruff、`node --check`（api_key.js、api_linkage.js）、帮助文档两次生成幂等（仅本节点比例提示变化）、交付校验 225 文件、`openspec validate --all --strict`、`git diff --check` 全部通过。未调用付费服务，未操作宿主。
- 待用户手动验证。画布切换协议后的控件显隐与比例子集、重载含无效比例的旧工作流、Windows 画布密钥遮罩、模型正文与图片显示、真实服务商计费与生成效果。

**2026-12-15 API 图像生成输入修复**（`fix-api-image-inputs`，规格 0888e32）

- 复现。固定 SDK 以多行 STRING 和默认 Gemini 选项组装输入，提示词为单元素列表，`api_format` 为含同名键及子选项的字典。原实现在生成前报「接口协议必须是文本」，四协议五条分支均复现。
- 修复。按 Schema 逐层解析所选分支，保留提示词内部换行。测试经固定 SDK 的动态输入组装、锁定类和 EXECUTE_NORMALIZED 进入节点。选择 1 张时由 0 次生成恢复到 1 次模拟生成，非法标量仍为 0 次。参考图、并发数与像素计算规则未变。
- 凭据。Node.js Web Crypto 与 Python cryptography 真实加解密，模拟前端与 PromptServer 路由。检查普通控件值遮罩、并发取公钥、密文复用、清空、过长输入、换地址及进程密钥失效。未连接实际宿主或付费服务，旧工作流和元数据未改写。
- 验证。431 通过，172 跳过（旧来源目录缺失 136、colour 缺失 36）。49 条警告来自固定 SDK 使用已弃用的 asyncio.iscoroutinefunction。实际 Windows 宿主的输入框、工作流保存与重载、队列和线上生成待用户手动验证。

**2026-12-15 API 图像生成节点**（OpenSpec change `add-api-image-generation`，规格提交 0a2cc82）：新增 `MediaToolkit_GenerateImageByAPI`（`MediaToolkit/图像`，is_input_list，非输出根，无 fingerprint_inputs / not_idempotent——D1 未决保留普通缓存）。协议逻辑复用 ComfyUI-relayapi@aa5173f（MIT）按设计 §2.5/§3 改写：Gemini 原生（默认 API易路径）、OpenAI Images（通用/GPT Image 2 尺寸换算）、Chat Completions、RunningHub（上传→提交→轮询，预算沿用源实现）。传输接缝 `core/api_http.Transport` 注入 opener/时钟/取消，全部测试离线模拟；重定向不跟随、下载不带鉴权头、内网/凭据/非 HTTPS 拒绝。新增 84 项测试（协议层 24 + 节点层 36 + 契约与计数调整 24 含 IMG-01 预检矩阵、IMG-02 端口排序/红绿双帧/上限 14、IMG-03 四协议构造与终稿解析、IMG-04 并发屏障 1–16 全量与取消、IMG-05 乱序对齐与等比缩放居中补黑边像素断言、IMG-06 密钥优先级与下载隔离、IMG-07 宿主列表单批次防逐项计费）。迁移映射 58 行与冻结契约未动；`test_native_schemas.py` 断言差集恰为新 ID。416 通过 / 172 跳过（本机无 colour、无旧 CHW 源码），Ruff、交付校验（213 文件）、openspec --strict 通过。协议联机行为、真实 API易/RunningHub 效果、UI 动态端口渲染与大图内存待用户宿主验证；D1（每次运行都生成 vs 普通缓存）待用户定案，定案后先更新规格再实现对应分支。
