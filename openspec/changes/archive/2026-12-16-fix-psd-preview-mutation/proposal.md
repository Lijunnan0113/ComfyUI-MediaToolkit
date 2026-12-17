# PSD-D1 · 隔离保存预览对输入张量的写入

## Why

同一份 CPU RGBA 输入被默认路径的预览反复缩放，共用张量的另一分支也会读到改变后的透明度。

## What Changes

限制预览运算的写入范围，修改 NB-05 的共享视图断言。保留原始 alpha 与掩码在 PSD 编码和 PNG 预览中的不同处理方式，保留计数器、异常、残留和自定义目录行为。

## Impact

主要入口为 `core/psd_write.py` 和 `tests/unit/test_psd_save_baseline.py`。本项不修改来源解包、混合模式、效果注入或节点接口。

共用设计与交接提示词见仓库根目录下的 `docs/PSD与提示词队列缺陷修复设计.md` 第 1 节及文末。按[本项验收场景](specs/node-package/spec.md)与[任务](tasks.md)独立复核和归档。
