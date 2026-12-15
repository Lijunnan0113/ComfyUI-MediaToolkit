# Tasks: API 图像生成

以下任务由接手开发的模型执行。每个任务完成后记录实际命令、结果和跳过原因，再勾选。不得以规格通过替代运行验收。

## 1. 先确认基线

- [x] 1.1 核实本分支已有独立规格提交。阅读 proposal、design、两个 delta 与治理规则，对照相邻只读仓库 `ComfyUI-relayapi@aa5173f`。检查已有工作区改动，不覆盖用户文件。
  证据：规格提交 0a2cc82 在 main；git -C ComfyUI-relayapi log 确认 aa5173f 且工作区干净；工作区仅有用户未跟踪文件 `API图像生成节点设计.md`，未触碰。
- [x] 1.2 查询 Comfy CLI 的 V3 invocation、api-schema、execution-caching、validation，核对固定 SDK。若 CLI 降级，记录证据来源。跑下方基线命令。
  证据：comfy CLI 1.30.0 `--json knowledge authoring` 四主题均返回 envelope ok（packaged fallback 内容）；固定 SDK `.agents/sdk-reference/`（08ff3c11）以探针实测 Autogrow/DynamicCombo/build_nested_inputs/execution 语义。基线：pytest 354 通过 / 172 跳过；openspec validate add-api-image-generation --strict 通过。
- [x] 1.3 核实两个旧 fixture、迁移映射、注册类、Schema 与交付清单的引用面。确认新 ID 不存在，保留旧基线。D1 未决时执行普通缓存用例，其他工作照常进行。
  证据：legacy_contracts.json（49）/haigc_contracts.json（9）/node_manifest.json（58 行）/schema_manifest.json/delivery_manifest.json 引用面核对；`MediaToolkit_GenerateImageByAPI` 先前不存在（grep 零命中）；D1 未决 → 普通缓存用例 test_d1_ordinary_cache_no_fingerprint_or_not_idempotent。

## 2. 先写失败用例

- [x] 2.1 IMG-01、06、07。校验 V3 Schema、动态参数、直填与密钥隔离、无依赖时零请求、日志脱敏。独立验证不依赖 Relay 注册和配置。
  证据：test_api_image_generation_native_contract（Schema/动态分支/别名/张数边界/无 V1 结构）；test_invalid_configuration_fails_before_any_request（9 组非法参数 POST=0）；test_multi_value_scalar_rejected_not_silently_first；test_api_image.py 密钥/地址/下载校验矩阵。全部独立于 Relay 注册与配置。
- [x] 2.2 IMG-02。以三图换装、反序接线、非方图、红绿双帧、宿主列表复现漏图及重复提交风险。覆盖设计 §4 素材边界。
  证据：test_collect_references_orders_by_port_number_not_arrival（image_10/image_2 逆序）；test_collect_references_expands_batch_frames_red_and_green（红绿双帧，旧 tensor2pil[0] 缺陷不复现）；test_gemini_request_carries_all_references_in_order（2:3/1:1/3:4 三图换装）；test_collect_references_keeps_duplicates_and_rejects_empty_or_extra（15 张/空批次/坏端口）；test_host_list_image_input_single_batch_not_per_item（宿主列表 4 请求各含 3 图）。
- [x] 2.3 IMG-03。四种协议各准备文生图和编辑的模拟请求及响应，检查地址、鉴权、全部素材、字段隔离、终稿解析和上传失败。
  证据：test_api_image.py 四协议请求（generations/edits 字段拆分、GPT Image 2 尺寸换算、Chat 单消息图文、RunningHub imageUrls 完整数组）；响应解析（Gemini 终稿/思考段跳过/损坏不回退、Images b64→url、Chat data URI/Markdown/纯文本拒绝、429 转译不回显正文）；test_runninghub_upload_extracts_download_url_and_failure_blocks（上传失败不创建）。
- [x] 2.4 IMG-04、05。用模拟传输屏障覆盖 1–16 并发，加入乱序、尺寸不同、部分与全部失败、取消、限流以及异步查询超时。记录 RED 证据。
  证据：test_concurrency_equals_image_count_for_1_to_16（BarrierTransport 放行前观察 N 个提交，参数化 1–16）；test_out_of_order_completion_aligns_by_number（4/2/3/1 完成序，3 超时）；test_size_alignment_pixel_check_identity_markers（等比缩放居中补黑边像素断言）；test_all_failed_raises_chinese_summary_without_placeholders；test_rate_limit_keeps_other_results（16 发 15 成、无第 17 请求）；test_cancel_during_generation_stops_local_wait；test_runninghub_poll_budget_and_failed_terminal（轮询预算沿用源实现）。RED：先写测试后实现，期间 13 failed/11 passed → 修复至全绿。

## 3. 实现与集成

- [x] 3.1 新增 V3 节点与公共预检。先跑通 Gemini 的单张及三图换装，再实现公共并发、排序、状态和取消。核对缓存分支，不引入新 UI 按钮。
  证据：nodes/image/generate_image_by_api.py + core/api_protocols.py + core/api_http.py；Gemini 单张（test_text_to_image_zero_references）与三图换装先行通过；无 fingerprint_inputs、not_idempotent=false、无新 UI 按钮。
- [x] 3.2 复用并适配 Images 两种格式、Chat、RunningHub。隔离下载鉴权，校验目标与资源上限。不得在导入或测试时访问网络。
  证据：全部经 FakeTransport/BarrierTransport 模拟；download_image_bytes 独立请求不带鉴权头；_NoRedirect 不跟随重定向；内网/凭据/非 HTTPS 拒绝；64 MB 下载与 1 亿像素解码上限；conftest 禁真实网络下全绿。
- [x] 3.3 注册并运行全量契约。检查 `tests/integration/test_native_schemas.py`、`tests/integration/test_optional_resources.py`、`tests/unit/test_psd_upload.py` 的总数及集合。保留 58 条旧映射和冻结数据，验证新增节点的独立契约、共 59 个注册和 8 类配色。
  证据：test_native_schemas.py（EXPECTED_TOTAL=59、差集恰为新 ID）；test_optional_resources.py（59）；test_psd_upload.py::test_get_node_list_has_59_nodes；node_manifest.json 保持 58 行（test_api_image_generation_not_in_migration_manifest）；node --check + verify_branding_js.js 通过（8 类配色不变）。
- [x] 3.4 完成 D1 的用户决策记录，先同步规格再落实所选缓存测试。无答复时保留普通缓存并明确记录待决项，不能把强制重跑作为默认结论。
  证据：D1 未获用户答复：保留普通缓存（无 fingerprint_inputs、not_idempotent=false），测试仅覆盖复用分支；待决项登记于验证报告与设计 §2.2。
- [x] 3.5 从 Schema 重生成帮助与清单，两次结果应一致。同步治理范围、README、OpenSpec 项目上下文、用户验收清单和验证报告。只更新当前计数，保留历史记录。若引入依赖，校验两处声明与缺依赖行为。
  证据：export_node_help.py 连跑两次第二次零 diff；schema_manifest.json 增至 59 项；docs/nodes/MediaToolkit_GenerateImageByAPI.md 生成；README/project.md/重构方案/手动验收清单/验证报告计数同步（历史轮次保留）；未引入新依赖（HTTP 用标准库 urllib，requirements.txt 不变）。

## 4. 交付与归档

- [x] 4.1 落实两项 delta 到正式规格并确认旧约束仍成立。运行下方完整检查，检查文件差异，记录测试通过、跳过和未覆盖范围。实现提交须晚于规格提交，不混入无关改动。
  证据：node-package delta 已落正式规格（59 计数、差集断言、is_input_list 解包场景、新节点契约 Requirement）；api-image-generation 能力规格随归档落盘；openspec validate --all --strict 6 passed；pytest 416/172、ruff、verify_delivery 213 文件、git diff --check 全绿；实现提交晚于 0a2cc82。
- [x] 4.2 核对设计 §4 全部用例，区分离线实跑、模拟服务和待用户宿主验证。实际付费、UI 动态端口、缓存与大图内存留给用户。不得要求用户的付费验收作为代码交付前提。
  证据：离线实跑 = Schema/预检/校验矩阵/解析/组批/对齐；模拟服务 = 并发屏障/乱序/限流/取消/RunningHub 轮询；待用户宿主验证 = 真实付费调用、UI 动态端口渲染、宿主缓存与大图内存、API易/RunningHub 联机行为（验证报告登记）。
- [x] 4.3 代码级交付完成后按仓库规则归档活动变更。避免手动合并增量后再次自动应用。校正相对链接，重建交付清单并再次验证。仅交付规格时保持变更活动状态。
  证据：变更移入 openspec/changes/archive/2026-12-15-add-api-image-generation；ADDED 能力落为 openspec/specs/api-image-generation/spec.md（node-package 对其引用有效）；node-package delta 已先行回写正式规格（实现提交 85aaa35，无二次自动应用）；openspec validate --all --strict 通过后重建交付清单并复验。
