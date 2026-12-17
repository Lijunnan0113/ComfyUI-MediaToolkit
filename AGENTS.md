# MediaToolkit 维护入口

先读[架构与开发规范](docs/架构与开发规范.md)。范围、架构、例外与验收分工只在规范中维护，冲突以规范为准。按 pristine 原则原地修正根因，清理被替代的实现和说明。

## 开始改动

1. 用一句话写清输入、用户要取得的结果和副作用。按[节点设计原则](docs/架构与开发规范.md#4-节点设计原则)检查现有连线、节点选项或内部调整能否满足需求。
2. 对照[已知问题](docs/已知问题.md)、[正式规格](openspec/specs/)和[模块分工](docs/架构与开发规范.md#从改动定位实现)找实现与测试。节点入口参考[应用白平衡校正](nodes/color/apply_white_balance.py)，批次调度参考[API 图像生成](nodes/image/generate_image_by_api.py)和[批次服务](core/api_batch.py)。
3. 多图连线用两张不同的图分别测试列表和张量批次，核对下游收到的像素、图层数和文件数。写盘或请求服务时，检查缓存失效、取消和失败后重排队的执行次数，参考[视频验证说明](docs/视频验证说明.md)。

## 按改动核对契约

按[项目约定](openspec/project.md)使用 OpenSpec。先在 `openspec/changes/<change-id>/` 写 `proposal.md`、`tasks.md` 和 `specs/` 增量。**同一分支先提交规格，再提交实现，至少两个提交。** 行为变化同步更新 `openspec/specs/<capability>/spec.md`，完成后归档至 `openspec/changes/archive/YYYY-MM-DD-<change-id>/`。

- **结构整理**前核对[CHW 契约](tests/fixtures/legacy_contracts.json)、[HAIGC 契约](tests/fixtures/haigc_contracts.json)、[迁移清单](resources/node_manifest.json)和[交付清单](resources/delivery_manifest.json)的引用。保持端口顺序、首帧或整批、list 包装、空值、缓存和副作用。接口清理按规范 §12 单独审核。
- **缺陷修复**按规范 §13 先复现，记录输入、旧结果、正确规则与差异，再修复并补回归测试。
- **节点开发**使用 `comfy-custom-nodes` 等相关技能，按需运行 `comfy --json knowledge authoring <class> --api-generation v3` 和 `comfy code-search`。对照 `.agents/sdk-reference/` 的固定 SDK 与官方文档校正示例。
- **参数帮助**只改 Schema。运行 `python tools/export_node_help.py` 生成[逐节点帮助](docs/nodes/)、[Schema 清单](resources/schema_manifest.json)和[迁移映射](docs/节点迁移映射.md)。README 只引导使用和查找帮助。

## 文档更新位置

| 要更新的内容 | 维护位置 |
|---|---|
| 安装、首次运行、场景连线 | [README](README.md)，模型资源单列在[模型安装说明](docs/BiRefNet模型安装.md) |
| 行为与接口 | [正式规格](openspec/specs/)和 Schema，长期约束与例外按[规范 §12](docs/架构与开发规范.md#12-兼容性与接口变更)处理 |
| 未解决风险、冻结行为、验证限制 | [已知问题](docs/已知问题.md)，解决后移除已失效的条目 |
| 本轮结论、跳过项、历史证据 | [验证报告](docs/验证报告.md)更新摘要并链接[分项记录](docs/验证记录/)，原始数据按当时版本保留 |
| 真实宿主操作步骤和预期结果 | [手动验收清单](docs/手动验收清单.md)，沿用规范的 AC 和例外编号 |

## 验证与交付

- 分别验证计算结果和宿主接口。用[契约测试](tests/integration/test_native_schemas.py)核对注册与端口，涉及写入、重试或计费时用临时目录或模拟请求核对实际次数和失败路径。
- 改前端时用 `node --check` 和最小 stub 验证。E-08 配色取自 Schema 清单的 `category`，在 `beforeRegisterNodeDef` 只设类默认 `color` / `bgcolor`，不改实例或工作流 JSON。运行[配色一致性测试](tests/unit/test_web_branding.py)。
- 提交前运行 `python -m pytest tests -q`、`python -m ruff check .` 和 `openspec validate --all --strict`。核对改动范围后用 `python tools/verify_delivery.py --create` 更新交付清单，再用 `python tools/verify_delivery.py` 验证。
- 分开报告离线执行、mock、跳过项和[待用户手动验证项](docs/手动验收清单.md)。不操作用户宿主、不部署、不调用付费 API、不自动下载模型。实际渲染、搜索徽标、Registry 发布元数据、GPU 和线上效果留给用户验收。
