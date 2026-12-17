# PromptBatchQueue · 补全指纹并隔离洗牌

## Why

十个输入只有三个进入节点摘要。固定 SDK 还将常量与祖先签名计入缓存键，须分别验证。当前洗牌会改变进程级随机状态。

## What Changes

修改 NB-02 的三字段约束，保留六个钩子及其他缓存行为。为十个输入定义稳定指纹，使用局部种子洗牌，保留所有输出与空结果语义。

## Impact

限 `nodes/workflow/prompt_batch_queue.py`、缓存与队列测试及对应帮助说明。不得调整付费节点、视频缓存、空结果哨兵或 SDK。

共用设计与交接提示词见仓库根目录下的 `docs/PSD与提示词队列缺陷修复设计.md` 第 4 节及文末。按[本项验收场景](specs/node-package/spec.md)与[任务](tasks.md)独立复核和归档。
