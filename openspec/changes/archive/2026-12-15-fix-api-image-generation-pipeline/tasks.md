# 实施任务 · fix-api-image-generation-pipeline

以下均由接手实现者执行。当前仅交付 SDD，全部任务保留未完成状态。先检查 [交接说明](proposal.md)，再按 [验收矩阵](acceptance.md) 对照 [设计](design.md) 和 [规格增量](specs/api-image-generation/spec.md)。每项记录修复前后证据，再勾选。

## 1. 基线与测试入口

- [x] 1.1 确认本分支已有单独的规格提交并包含代码基线 `0965545` 或等价改动。运行 `git status --short --branch`、`openspec validate fix-api-image-generation-pipeline --strict` 及下方基线检查，记录差异。
- [x] 1.2 阅读仓库治理规则与现行 IMG-01 至 IMG-07。按仓库要求使用 comfy 技能和 CLI，核对固定 SDK 中的列表、动态字段、控件元数据与中断类型。用一个多行提示词和一个 GPT 嵌套字段探针证明进入真实 SDK 归一化入口。
- [x] 1.3 在现有离线测试中补足消息记录、事件屏障、可控时钟及响应模拟。用 A01、B01、C02 各跑出一个可解释的旧失败，记录请求数和原始编号，确认没有真实联网。

## 2. A 参数联动与预检

- [x] 2.1 先写 A01–A04，统一协议能力来源，保留顶层 ID 与动态字典。通过分支全量选项、非法组合、多行 STRING、GPT 尺寸和旧原生契约回归。
- [x] 2.2 实现本节点的参数联动和重载处理。用 JS stub 连续切换两实例，验证比例子集、无效旧值、隐藏字段、密钥遮罩和零服务调用。对修改的 JS 执行 `node --check`。
- [x] 2.3 先写 A05–A07，修复代理路径、版本拼接和参考图类型检查。通过所有端点与输入边界用例，并重跑现有密钥地址绑定测试。
- [x] 2.4 仅在 Schema 更新必要提示。执行 `.venv/bin/python tools/export_node_help.py` 两次并比对结果，核对无其他节点漂移，将画布切换和重载加入手动验收清单。

## 3. B 请求编排与取消

- [x] 3.1 先用 B01–B03 验证上传次数与失败阻断，然后将素材准备移至并发之前。记录 M=3、N=4 的四类请求计数与每份素材次序，验证上传失败时零创建。
- [x] 3.2 先写 B04–B07 的屏障、一次性中断与假时钟用例，再实现并发、停止和轮询边界。证明 N=1…16 无额外提交，释放响应前可观察到中断，迟到结果不触发新操作。
- [x] 3.3 按 B08–B09 实现发送阶段、失败统计、进度和原编号对齐。验证预提交失败、已发后坏图、首张失败、全部失败与部分成功，记录请求计数及像素断言。
- [x] 3.4 在验证报告中登记 B 组复现、修复前后数值差异与模拟边界。确认没有把本地取消写成远端撤销，也没有把本地已发写成确认扣费。

## 4. C 终稿、正文及密钥保护

- [x] 4.1 先写 C01–C02 再调整 Gemini 选择顺序。以有颜色标记的草稿和终稿验证损坏草稿不阻断有效终稿，空终稿不回退。
- [x] 4.2 先写 C03–C05 再调整 Chat 和 Images 解析。核对纯图正文为空、图文分离、普通链接不下载、真实字节解码和资源边界。
- [x] 4.3 先写 C06 再收口错误转译。检查异常链、日志、状态无任何假敏感标记。按 C07–C08 重跑 JS 和 Python 端到端密钥往返、环境隔离、下载无鉴权与缓存稳定性。
- [x] 4.4 在验证报告记录 C 组证据及无法由离线覆盖的边界。手动清单覆盖旧工作流、密钥控件、模型回复显示与图片元数据检查，使用假凭据。

## 5. 跨模块验收与代码交付

- [x] 5.1 跑完整 A/B/C 矩阵及下方命令。核对 24 个用例均有对应测试与结果，记录跳过项、CLI 降级、未验证项和真实宿主待验收范围。对比现有 59 个节点与 58 项迁移映射，确认普通缓存及输出契约未变化。
- [x] 5.2 核对改动只涉及本节点及必要共享代码和证据。按项目要求重建并复验交付清单，按文件名提交，使用 `git log --oneline` 确认同分支规格提交早于实现提交。

### 离线命令

在仓库根目录执行。以下为既有入口，新建测试若不在列出的文件中须另行运行并纳入全量。

```bash
openspec validate fix-api-image-generation-pipeline --strict
openspec validate --all --strict
.venv/bin/python -m pytest -q tests/integration/test_api_generation_concurrency.py tests/integration/test_api_key_widget.py tests/integration/test_native_schemas.py tests/unit/test_api_image.py
.venv/bin/python -m pytest -q -rs
.venv/bin/ruff check .
node --check web/api_key.js
.venv/bin/python tools/verify_delivery.py
git diff --check
```

代码基线离线结果为 431 通过、172 跳过（缺旧源码基线或 colour），另有固定 SDK 弃用警告。该结果不覆盖本增量要求。基线先验证原清单。实现阶段所有交付文件定稿后运行 `.venv/bin/python tools/verify_delivery.py --create` 再核验，审查清单差异。`tests/verify_api_key_js.js` 由 Python 测试提供公钥与标准输入，不能把单独的语法检查当作往返验证。

## Workflow follow-up

- 实现与验收记录完成后，按仓库流程归档活动变更。通过 OpenSpec 合并新增要求到正式能力规格，核对 IMG-01 至 IMG-15 各出现一次。若先手工合并，归档时避免重复应用增量。
- 归档后检查相对链接、重建交付清单、重新执行全量校验并记录归档提交。实际宿主验收由用户负责，不要求付费调用作为代码交付前提。


## 实施证据(2026-12-15,基线 0965545 → 实现)

离线固定 SDK(`.agents/sdk-reference` 08ff3c11)+ 模拟传输;无真实联网、无付费调用、未操作宿主。

| 组 | 复现(修复前) | 修复后 | 回归文件 |
|---|---|---|---|
| A01/A02 | 五分支选 4:5:仅 Gemini 可发请求,其余预检拒绝;Schema 比例固定为 Gemini 表 | Schema 公布并集 `ALL_RATIOS`,`ratios_for` 按分支限制;N=1/4 × 五分支均产生 N 个请求;GPT 4:5 → 896x1120 / 1824x2288 / 2576x3216(16 倍数、≤3840、≤档预算、比例误差<5%) | `test_api_pipeline_a.py`、`test_native_schemas.py` |
| A03 | Images 带旧 `google_search=true` 仍提示搜索费用 | 搜索仅在 Gemini 分支读取;Schema `extra_dict.mediatoolkit.branches` 由 `frontend_branches()` 生成;`web/api_linkage.js` 按元数据子集化比例、隐藏非活动字段、重置无效旧值;JS stub 验证两实例隔离、切换与重载零服务调用 | `test_a03_*`、`tests/verify_api_linkage_js.js` |
| A04–A07 | 多行提示词被 trim;GPT 嵌套字段类型错误无控件名;代理前缀下版本段重复;参考图 4 通道/非有限值在 Pillow 内报错 | 内部换行保留、类型错误点名控件;`validate_base_url` 保留代理前缀并只拼一次版本段;`frame_uint8_rgb` 在编码前拒绝通道数、dtype、非有限、越界 | `test_api_pipeline_a.py` |
| B01–B03 | M=3、N=4 实测上传 12 次;一次上传失败后仍创建 3 个任务 | 上传 3 次(每位置一次)、创建 4、查询 4、下载 4;上传失败 → 创建 0,状态「已发 0」 | `test_api_pipeline_b.py` |
| B04–B06 | 取消测试未让请求阻塞;无一次性中断 | `BatchControl` 记录首个宿主中断、广播停止;协调者在 join 轮询中检查中断,响应被 gate 阻塞时 ≤0.1 s 退出;中断后迟到结果不触发新请求 | `test_b05_*`、`test_b06_*` |
| B07 | 轮询预算边界未验证 | 假时钟:休眠 2,3,4,5…,总预算 600 s,末次查询超时 = min(30, 剩余);FAILED 终止且不回显 errorMessage,不重建任务 | `test_b07_*` |
| B08–B09 | 失败统计不区分阶段 | 预提交失败「已发 0」;已发后坏图/超时「远端结果未知,可能已计费」;成功编号与尺寸基准按原始编号(首张失败 → 基准为编号 2);进度每个编号一次 | `test_b08_*`、`test_b09_*` |
| C01–C02 | 草稿损坏阻断有效终稿 | Gemini 跳过思考段,取最后一个图片段;草稿损坏不影响终稿;终稿缺 data/非 Base64/非图片 → 受控错误不回退草稿;声明为非图片的媒体不替代图片 | `test_api_pipeline_c.py`、`test_api_image.py` |
| C03–C05 | Markdown 图片地址含签名串进入正文;裸 URL 后缀匹配不区分大小写 | 有序扫描 data URI / Markdown / `image_url` / 独立 HTTPS 图片行(后缀 png/jpg/jpeg/webp/gif 忽略大小写),只下载第一项;正文移除全部图像载荷;Base64 匹配不跨行;普通链接不下载;下载 64 MiB / 1 亿像素上限在像素分配前检查 | `test_c03_*`–`test_c05_*` |
| C06–C08 | 服务端 errorMessage、异常原文可能进入状态 | `TransportError` 只公开阶段与异常类型;状态/日志/异常链无假敏感标记(C06 五阶段);`test_api_key_widget` 真实 Web Crypto ↔ Python 往返通过 | `test_c06_*`、`test_api_key_widget.py` |

验证命令与结果:

```
openspec validate fix-api-image-generation-pipeline --strict   → valid
.venv/bin/python -m pytest -q -p no:cacheprovider tests/integration/test_api_pipeline_{a,b,c}.py  → 133 passed
.venv/bin/python -m pytest -q -rs                                → 565 passed, 172 skipped(缺旧源码基线或 colour)
.venv/bin/ruff check .                                           → clean
node --check web/api_key.js && node --check web/api_linkage.js   → ok
.venv/bin/python tools/export_node_help.py(两次)                 → 幂等,仅 GenerateImageByAPI.md 比例提示变化
.venv/bin/python tools/verify_delivery.py --create / 复验          → 225 个文件通过
git diff --check                                                 → clean
```

基线复现脚本保留于 `tests/artifacts/probe_fix_pipeline_baseline.py`。真实宿主待验收:画布切换协议后的控件显隐与比例子集、重载旧工作流、Windows 画布密钥遮罩、模型正文与图片显示、真实服务商计费与效果。
