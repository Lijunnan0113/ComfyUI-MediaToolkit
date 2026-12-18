# 补齐缓存测试加载固定 SDK 时的类型依赖

## Why

[CI 运行 50237330963](https://github.com/Lijunnan0113/ComfyUI-MediaToolkit/actions/runs/50237330963) 中，Python 3.11～3.13 各有 15 项测试因 `Dict` 未定义失败。测试提取了模块级缓存声明，却未提供原文件导入的类型。Python 3.15 下显式读取该声明的类型注解也可复现。

## What Changes

仅修正测试加载环境，保持 NB-02 既有缓存签名契约、节点行为、固定 SDK 和 CI 矩阵不变。
