# Proposal

## Why

独立复查（REVIEW.md，基线 6b22e88）在已归档的 `fix-api-image-generation-pipeline` 实现上确认 4 项 P1、4 项 P2 缺陷，以及两处未经授权的行为变化（参考图量化由截断改为四舍五入、新增单图 5000 万像素上限）。现有 565 项测试全部通过却未捕获这些问题，原因包括：中断用 Exception 子类而非宿主真实的 BaseException 继承模拟、前端 stub 自造控件结构、进度测试整体替换被测实现、已发计数靠中文前缀反推。本轮按复查脚本逐条复现后修复，并把复查场景固化为回归测试。

## What Changes

- 中断：按 `comfy.model_management.InterruptProcessingException(BaseException)` 的真实继承关系识别宿主中断；任一线程首次捕获即置停止标志并保留原异常；协调者在响应被阻塞时也能退出；迟到的下载/查询/创建一律被阻断；上传阶段的本地等待可被停止。
- 已发计数：只在请求真正进入生成传输（opener 被调用）时登记结构化的编号与阶段记录，汇总由记录计算；准备阶段失败统一为"已发 0"，上传超时不再附带"可能已计费"。
- 诊断：只允许协议层/传输层明确构造的受控错误文本进入状态；通用 `ValueError`、opener 抛出的任意异常、URL 解析器原文一律不拼接；上传响应顶层为非对象 JSON 时给出受控原因。
- 解析：像素上限在读取头部尺寸后、`convert` 与像素分配之前拒绝；Chat 文本按文本偏移合并 data URI / Markdown / 裸 URL 候选，只取最早者；裸 URL 仅检查 URL 路径的扩展名，忽略查询串。
- 参考图：同一端口内 `[有效批次, 空批次]` 逐项校验后展开，整批零上传零生成；恢复基线量化（`clip(0,1)*255` 截断）并移除新增的单图像素上限。
- 进度：通过固定 SDK 的 `comfy_execution.progress.get_progress_state()` 与执行上下文的当前节点 ID 更新，不再引用不存在的模块；每个编号完成一次；中断后不再更新。
- 前端：元数据从 `nodeData.input.required.api_format[1].mediatoolkit` 读取；比例控件按官方 ComboWidget 的 `options.values` 结构写入；切换到不适用分支时保留用户原值并标记待重选，禁止静默改为 auto 或其他比例；子控件延迟创建与工作流重载时重新应用；多实例互不影响。
- 移除 `aspect_ratio` 控件上重复的 `ratios_by_branch` 元数据，只保留 `api_format` 上的一份能力表。

## Capabilities

### Modified Capabilities

- `api-image-generation`：IMG-08（前端接口与待重选语义）、IMG-09（逐项空批次、量化与上限守护）、IMG-11（中断继承与停止广播）、IMG-12（结构化已发记录与 SDK 进度）、IMG-14（像素检查顺序、Chat 顺序与路径扩展名）、IMG-15（通用异常原文不拼接）。

## Impact

- 代码：`nodes/image/generate_image_by_api.py`、`core/api_protocols.py`、`core/api_http.py`、`web/api_linkage.js`。
- 测试：`tests/integration/test_api_pipeline_{a,b,c}.py`、`tests/integration/test_api_generation_concurrency.py`、`tests/verify_api_linkage_js.js`，新增 `tests/integration/test_api_review_round2.py`（复查脚本场景的回归化）。
- 不改变节点注册集合、四协议、五条请求分支、参考图上限 14、生成张数 1-16、三个输出与普通缓存。
- 不操作用户宿主，不调用付费服务。真实画布控件显隐、工作流重载与 Windows 宿主行为仍由用户验收。
