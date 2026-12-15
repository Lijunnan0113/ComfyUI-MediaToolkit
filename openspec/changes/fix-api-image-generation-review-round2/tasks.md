# 实施任务 · fix-api-image-generation-review-round2

每项先复现（`.venv/bin/python <复查目录>/review.py` 对照 review.log），再写失败回归，再修复，最后复跑脚本比对。证据记录于文末。

## 1. 基线

- [ ] 1.1 确认基线 `6b22e88`、规格提交 `ff44415` 已在分支；`openspec validate fix-api-image-generation-review-round2 --strict` 通过；复跑 review.py 输出与 review.log 一致（10 项观察全部复现）。

## 2. P1

- [ ] 2.1 R1 中断：回归用 BaseException 继承的中断类；工作线程首次捕获即广播，不再提交第二项；协调线程捕获后置停止标志，放行后迟到下载被阻断；上传阶段取消在检查点退出；全批退出 ≤0.5 s（假时钟/事件断言，不用 2 s 等待）。
- [ ] 2.2 R2 前端：JS stub 以 `GET_NODE_INFO_V1` 真实结构 + ComboWidget `options.values` 触发 nodeCreated；验证回调绑定、4:5 保持、1:3 切回 Gemini 保留原值且标记待重选（不改为 auto）、子控件延迟创建、重载、多实例隔离、零服务调用；`node --check`。
- [ ] 2.3 R3 诊断：Images 响应含假标记的无效主机地址、opener 抛 ValueError、上传顶层 JSON 数组——异常链/日志/状态无标记；只有受控文本。
- [ ] 2.4 R4 已发：构造阶段失败 → 已发 0；上传超时 → 已发 0 且无计费提示；已发数由结构化记录计算（opener 调用次数与记录一致）。

## 3. P2

- [ ] 3.1 R5 混合空批次：`[有效, 空批次]` 同端口 → 整批拒绝，零上传零生成。
- [ ] 3.2 R6 像素顺序：假图片 size 11000×10000 → 先拒绝像素，未调用 convert。
- [ ] 3.3 R7 Chat：独立 first.png + Markdown second.png → 选中 first；`/help?example=demo.png` 不选中；正文无图片标记。
- [ ] 3.4 R8 进度：patch `comfy_execution.progress.get_progress_state` 观察更新次数与节点 ID；不替换 `_progress`；中断后无更新。

## 4. 范围回归

- [ ] 4.1 R9 恢复截断量化（0.5 → 127），删除 `REFERENCE_MAX_PIXELS` 及其测试断言；移除 `aspect_ratio` 重复元数据 `ratios_by_branch`。

## 5. 交付

- [ ] 5.1 更新受影响的既有测试（中断类继承、进度替换、静默 auto 断言、ratios_by_branch）。
- [ ] 5.2 全量 pytest、Ruff、`node --check`、帮助文档两次生成、`verify_delivery --create`、`openspec validate --all --strict`、`git diff --check`。
- [ ] 5.3 复跑 review.py，记录修复后输出；逐项写入文末证据表。
- [ ] 5.4 合并规格增量到正式规格、归档变更、更新验证报告；实现提交与归档提交分开。
