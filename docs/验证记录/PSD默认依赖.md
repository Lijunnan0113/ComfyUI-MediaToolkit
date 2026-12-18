# PSD 默认依赖验证

2026-12-18 · Linux · Python 3.15.3 · 固定 SDK 08ff3c11 · [安装契约](../../openspec/specs/node-package/spec.md#requirement-optional-dependencies-degrade-explicitly)

## 复现与修正

旧版仅在可选组中声明三个库。对比默认安装清单和该组，两个入口均缺三项。增强[依赖一致性测试](../../tests/integration/test_native_schemas.py)和[缺库隔离测试](../../tests/integration/test_optional_resources.py)后，旧代码两项均失败，分别定位到缺少默认声明、错误提示仍要求另装可选组。

将原版本范围移到默认依赖后，CI 同步移除额外分组。升级已有副本需按 [README](../../README.md#安装) 重装依赖并重启。

## 验证结果

- 在临时输出目录执行 `python -m build --no-isolation --wheel`，解析 wheel 的 METADATA。六项无条件依赖与 requirements.txt 一致，包含 psd-tools、pytoshop 和 six。可选组仅剩 color、model、video、dev。
- 现有环境离线运行 pip 的 `--dry-run --no-index`，默认清单与 wheel 依赖均满足。使用 psd-tools 1.28.0、pytoshop 1.2.1、six 1.17.0。
- 接口、隔离导入和[混合模式回读](../../tests/unit/test_psd_blend_modes.py)专项共 41 项通过。实际保存并回读临时 PSD，核对图层像素、透明度和混合模式。屏蔽读写库时仍注册 60 个节点，读写错误均提示安装 requirements.txt，保存失败无 PSD 或 PNG 残留。
- 全量离线测试 1194 项通过，172 项跳过（缺旧源码 136 项、缺 colour-science 36 项），固定 SDK 弃用警告 520 条。未在 Windows 整合包中全新安装，真实宿主读写见[手动验收](../手动验收清单.md#psd)。
