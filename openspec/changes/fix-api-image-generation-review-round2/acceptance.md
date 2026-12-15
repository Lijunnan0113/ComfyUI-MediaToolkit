# 复查项与验收矩阵

来源：独立复查 `REVIEW.md`（基线 6b22e88）。"复现"列为 review.py 在修复前的实测输出；"通过标准"为修复后 review.py 的预期输出与对应回归断言。

| 项 | 级别 | 修复前（review.log） | 通过标准 |
|---|---|---|---|
| R1 工作线程一次性中断 | P1 | `已发 2，成功 1，失败 1 … InterruptProcessingException`，实际调用 1 | 中断向宿主传播；无第二项提交；不返回部分结果 |
| R1 协调线程中断与迟到下载 | P1 | 中断后放行 → `download after cancellation True`，调用 2 | 中断后放行 → 下载未发生，调用数不增加 |
| R1 上传阶段停止 | P1 | 取消 350 ms 后仍存活，放行才退出 | 取消后在检查点退出（≤0.5 s），outcome 为中断 |
| R1 全批退出时限 | P1 | 逐线程 join(0.1) 累加 | 任一线程捕获后 ≤0.5 s 完成退出 |
| R2 真实结构绑定 | P1 | `sdk+combo callback undefined ratio 4:5`；`stub-meta+combo ratio undefined` | 回调为函数；比例值保持 4:5 |
| R2 无效比例 | P1 | `invalid ratio after refresh auto` | 保留 `1:3`，标记待重选；服务端预检拒绝 |
| R3 传输异常原文 | P1 | 状态含 `MOCK-SENSITIVE-MARKER` | 状态/链/日志无标记，只含类型名或受控文本 |
| R3 URL 解析原文 | P1 | 含 `'MOCK-SENSITIVE-MARKER' does not appear to be an IPv4 or IPv6 address` | 固定受控原因 |
| R3 上传顶层 JSON 数组 | P1 | `AttributeError 'list' object has no attribute 'get'` | `ProtocolError` 受控原因，已发 0 |
| R4 构造阶段失败 | P1 | opener 0 次却 `已发 1` | `已发 0`，无计费提示 |
| R4 上传超时计费提示 | P1 | `TransportError … 远端结果未知，可能已计费` | 上传失败、未创建任务、已发 0、无计费提示 |
| R5 混合空批次 | P2 | `已发 1，成功 1`，调用 1 | 整批拒绝，调用 0 |
| R6 像素检查顺序 | P2 | `['convert', 'pixel rejection']` | `['pixel rejection']` |
| R7 Chat 顺序 | P2 | 候选 `[second, first]` | `[first, second]`，首图为 first |
| R7 路径扩展名 | P2 | `/help?example=demo.png` 被选中 | 不选中 |
| R8 SDK 进度 | P2 | `SDK progress events 0` | 2 次更新，节点 ID 为执行上下文 |
| R9 量化 | 范围 | 0.5 → 128 | 0.5 → 127 |
| R9 像素上限 | 范围 | 新增 5000 万单图上限 | 已移除；仅保留既有预算与张数上限 |

测试入口：`tests/integration/test_api_review_round2.py`（R1–R9）、`tests/verify_api_linkage_js.js`（R2）、`tests/integration/test_api_pipeline_{a,b,c}.py`（既有场景回归）。
