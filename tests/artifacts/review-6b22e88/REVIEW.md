# API 图像生成流水线复查 · 6b22e88

**建议退回修订。** 以 ff44415 的规格和 24 项验收矩阵为准。实现已在 7cd9d00 落盘、6b22e88 归档。提交顺序正确。以下观察基于固定 SDK、模拟传输、独立 Node.js 控件探针和源码审查。没有调用真实服务或操作 Windows 宿主。

## 复测方式

从 6b22e88 的仓库根目录执行 `.venv/bin/python /解压目录/review.py`。需 Node.js 与仓库测试环境。脚本调用现有 SDK harness 和合成图像，网络为模拟，所有标记均为假数据。对照 review.log 核验。脚本是观察探针，返回码 0 仅表示执行完毕，接手者应将修复后预期改为回归断言。

## P1 · 交付前优先修复

1. **B05/B06，宿主中断与后续操作。** `nodes/image/generate_image_by_api.py:117–132,565–595`，`tests/integration/test_api_pipeline_b.py:194,212`。固定版本的 [ComfyUI 源码](https://github.com/Comfy-Org/ComfyUI/blob/08ff3c11b3a85eb07c2c06f21cb378ac2e086840/comfy/model_management.py#L2025-L2048) 中中断直接继承 BaseException，检查后清除信号。测试造了 Exception 子类。用真实继承关系模拟后，工作线程收到一次中断，批次继续提交另一项并返回部分成功。协调线程收到中断时已向外抛出，但未置停止标志，放行迟到响应后实际多出一次模拟下载。RunningHub 上传在调用线程同步阻塞，取消 350 ms 后仍未退出，放行才退出。应显式识别宿主中断，在任一线程第一次捕获即广播，保留原异常，阻断迟到请求。上传阶段也要可停止本地等待。多线程循环逐线程 join(0.1) 不能证明全批 0.1 秒退出，现有测试仅等待 2 秒。
2. **A02/A03，前端测试接口与 SDK 不一致。** `web/api_linkage.js:16–25,42–54` 和 `tests/verify_api_linkage_js.js:12–33,64–69`。以 GET_NODE_INFO_V1 实际定义触发 nodeCreated，未绑定回调。元数据在 input.required.api_format[1].mediatoolkit。仅替换元数据路径后，按[官方 ComboWidget](https://github.com/Comfy-Org/ComfyUI_frontend/blob/main/src/lib/litegraph/src/widgets/ComboWidget.ts#L81-L89) 的 options.values 建模，当前实现清空选项，4:5 变成 undefined。完全沿用旧 stub 时，1:3 切回 Gemini 被改为 auto，且测试主动断言此错误行为。应保留待重选状态，未经用户选择不得提交。还要验证二层控件后创建或替换、加载已保存工作流及多实例隔离。实际宿主是否存在额外适配仍待验证。
3. **C06，原始异常仍能回显。** `core/api_protocols.py:728–731,815–818` 和 `nodes/image/generate_image_by_api.py:646–667`。模拟 Images 返回含假标记的无效主机地址，URL 解析器 ValueError 原文进入中文汇总。另将模拟 opener 设为抛出带标记的 ValueError，同样可见。仅允许明确构造的安全错误对外输出，禁止原样拼接通用异常，检查异常链、日志和部分成功状态。此项实测为假标记回显，未发现或读取真实密钥。
4. **B02/B08，计费提示和实际提交不一致。** `nodes/image/generate_image_by_api.py:136–145,568,620,660–672`、`core/api_protocols.py:182–189`、`core/api_http.py:218–230`。注入构造阶段失败，opener 为 0 次却报告已发 1。enter_slot 在构造前就记已发，汇总再靠中文前缀反推，且“未发出”和“请求未发出”不匹配。上传超时只发生了一次上传，却提示远端可能已计费，缺少已发 0。上传响应为 JSON 数组时裸抛 AttributeError。应只在生成传输前记录结构化编号和阶段，准备错误统一汇总，已发数由记录计算。

## P2 · 其他未满足项

5. **A07，混合空批次。** `core/api_protocols.py:291–312`。同一端口 [有效批次, 空批次] 在展开时丢弃空项并发出 1 次生成。现有测试把空项放在独立端口。应逐项校验后展开，预期为 0 次上传与生成。
6. **C05，像素限制顺序。** `core/api_protocols.py:629–639` 先 convert 后检查像素。使用仅报告 11000×10000 的假图片，记录到 convert → pixel rejection。未实际申请大图内存。应在读取头部尺寸后、转换和完整像素分配前拒绝。下载字节限制与像素限制分别验收。
7. **C03/C04，Chat 图片顺序与链接识别。** `core/api_protocols.py:739–771` 分多轮按类型扫描。先给独立 first.png 再给 Markdown second.png，第一候选变成 second.png。另有路径 /help、查询参数以 demo.png 结尾的普通链接也会被选中。应按文本偏移合并候选，仅检查 URL 路径扩展名。验证选中首图且其余图片标记不进入正文。
8. **B09，SDK 进度。** `nodes/image/generate_image_by_api.py:492–501` 引用固定 SDK 中不存在的 comfy_execution.progress_hook，ImportError 被静默忽略。两项成功时 SDK 进度观察器记录 0 次。测试在 `tests/integration/test_api_pipeline_b.py:413–423` 替换了整个 _progress。应验证真实进度入口和当前实例 ID，确保取消后无迟到更新。参考 `.agents/sdk-reference/comfy_api/latest/__init__.py:35–83`。

## 范围与证据核对

- 原有输入为 float32 0.5 时，`core/api_protocols.py:262` 从截断 127 改为四舍五入 128。另增单图 5000 万像素上限。设计约定保留原量化策略，应恢复或先记录并评审行为变化。
- 全量 565 通过、172 跳过。三个专项文件实际 A 52、B 42、C 40，共 134。Ruff、两个 JS 语法、OpenSpec 6 项、交付清单 225 文件、提交范围 diff 检查通过。在 git archive 副本导出帮助两次后均通过交付校验。原有成功路径覆盖五分支 4:5、RunningHub 三图四任务计数和常规上传拒绝、Gemini 终稿、密钥往返等。
- 证据补齐后再更新验收记录。复测重点为固定 SDK 原始数据形态、真实异常继承关系和实际传输边界。宿主界面、在线服务行为与计费仍须单独验收。
