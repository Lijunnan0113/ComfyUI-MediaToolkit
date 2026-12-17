# MediaToolkit 维护入口

先读[架构与开发规范](docs/架构与开发规范.md)。范围、架构、例外与验收分工只在规范中维护，冲突以规范为准。按 pristine 原则原地修正根因，清理被替代的实现和说明。

## 先判断画布上需要什么

**一个节点聚焦一个用户能独立使用和验证的操作。** 动手前用一句话说清输入、结果和副作用，再对照现有节点和[行为规格](openspec/specs/)。同一操作可以有多个输出，内部实现也可以跨多个模块。

| 判断 | 做法 | 本仓库的例子 |
|---|---|---|
| 已有节点能组合完成吗？ | 先核对端口类型、批量和空值语义。能连线就把顺序和可选步骤留给工作流。 | 「构建PSD图层数据」接「保存PSD文件」，无需在构建节点加写盘开关。 |
| 用户需要单独取得、替换或复用中间结果吗？ | 查找已有的输入输出。缺少独立操作时才考虑新增节点。 | 「计算白平衡矩阵」的结果可以接到多个「应用白平衡校正」。 |
| 新选项只改变同一操作的结果吗？ | 在现有节点表达选择，说明默认行为，验证旧工作流。 | 「定向扩展掩码」用四个方向的距离控制同一次扩展。 |
| 变化只影响内部实现吗？ | 在代码内分工，保持画布接口稳定。 | 「API 图像生成」返回图像、正文和状态。请求编码和批次调度无需各占一个节点。 |

**多图连线要区分列表和张量批次。** 例如「API 图像生成」输出 `IMAGE` 列表，「保存PSD文件」会按来源展开列表中的每张图并与遮罩列表配对；单张量批次仍按批切片或回退。扁平图层与批次哨兵混合时，扁平图层作为公共层广播到每个输出批次，且只在单个文件内去重。用两张不同的图检查下游实际收到什么，端口类型相同也可能改变图层数或文件数。

**检查重复执行的后果。** 哪一步会写文件或发起付费请求？缓存失效、取消或失败后再次排队会发生什么？例如已有 H3 任务可按 `task_id` 续查，确认中继无法保证提交去重，见[视频验证说明](docs/视频验证说明.md)。

## 代码放在哪里

- **`nodes/` 对接宿主。** 用 `io.ComfyNode` 的类方法 `define_schema` 和 `execute` 声明接口、解包并校验输入、调用实现、按槽位返回 `io.NodeOutput` 和必要的 UI 信息。连线和 API 输入也要校验。参考[应用白平衡校正](nodes/color/apply_white_balance.py)。
- **`core/` 承担可复用的算法、协议、媒体服务与缓存。** 例如[生成节点](nodes/image/generate_image_by_api.py)将调度交给 [api_batch.py](core/api_batch.py)，请求映射交给 [api_protocols.py](core/api_protocols.py)。简单操作如[取较大整数](nodes/workflow/max_int.py)可直接表达，不为分层增加转发。
- **注册与迁移分开。** [根入口](__init__.py) 暴露 `comfy_entrypoint` 与 `WEB_DIRECTORY`，[extension.py](extension.py) 显式注册 V3 类和宿主路由。旧 ID 迁移交给[离线工具](tools/convert_workflow.py)。
- **`web/` 负责画布交互。** 优先用原生 Schema 表达控件。业务校验仍在 Python 执行，不能依赖前端过滤非法值。

## 按改动核对契约

按[项目约定](openspec/project.md)使用 OpenSpec。先在 `openspec/changes/<change-id>/` 写 `proposal.md`、`tasks.md` 和 `specs/` 增量。**同一分支先提交规格，再提交实现，至少两个提交。** 行为变化同步更新 `openspec/specs/<capability>/spec.md`，完成后归档至 `openspec/changes/archive/YYYY-MM-DD-<change-id>/`。

- **结构整理**前核对[CHW 契约](tests/fixtures/legacy_contracts.json)、[HAIGC 契约](tests/fixtures/haigc_contracts.json)、[迁移清单](resources/node_manifest.json)和[交付清单](resources/delivery_manifest.json)的引用。保持端口顺序、首帧或整批、list 包装、空值、缓存和副作用。接口清理按规范 §12 单独审核。
- **缺陷修复**按规范 §13 先复现，记录输入、旧结果、正确规则与差异，再修复并补回归测试。
- **节点开发**使用 `comfy-custom-nodes` 等相关技能，按需运行 `comfy --json knowledge authoring <class> --api-generation v3` 和 `comfy code-search`。对照 `.agents/sdk-reference/` 的固定 SDK 与官方文档校正示例。
- **参数帮助**只改 Schema。运行 `python tools/export_node_help.py` 生成[逐节点帮助](docs/nodes/)、[Schema 清单](resources/schema_manifest.json)和[迁移映射](docs/节点迁移映射.md)。README 只引导使用和查找帮助。

## 验证与交付

- 分别验证计算结果和宿主接口。用[契约测试](tests/integration/test_native_schemas.py)核对注册与端口，涉及写入、重试或计费时用临时目录或模拟请求核对实际次数和失败路径。
- 改前端时用 `node --check` 和最小 stub 验证。E-08 配色取自 Schema 清单的 `category`，在 `beforeRegisterNodeDef` 只设类默认 `color` / `bgcolor`，不改实例或工作流 JSON。运行[配色一致性测试](tests/unit/test_web_branding.py)。
- 提交前运行 `python -m pytest tests -q`、`python -m ruff check .` 和 `openspec validate --all --strict`。核对改动范围后用 `python tools/verify_delivery.py --create` 更新交付清单，再用 `python tools/verify_delivery.py` 验证。
- 分开报告离线执行、mock、跳过项和[待用户手动验证项](docs/手动验收清单.md)。不操作用户宿主、不部署、不调用付费 API、不自动下载模型。实际渲染、搜索徽标、Registry 发布元数据、GPU 和线上效果留给用户验收。
