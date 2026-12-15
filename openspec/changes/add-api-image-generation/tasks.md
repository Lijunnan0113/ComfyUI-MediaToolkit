# Tasks: API 图像生成

以下任务由接手开发的模型执行。每个任务完成后记录实际命令、结果和跳过原因，再勾选。不得以规格通过替代运行验收。

## 1. 先确认基线

- [ ] 1.1 核实本分支已有独立规格提交。阅读 proposal、design、两个 delta 与治理规则，对照相邻只读仓库 `ComfyUI-relayapi@aa5173f`。检查已有工作区改动，不覆盖用户文件。
- [ ] 1.2 查询 Comfy CLI 的 V3 invocation、api-schema、execution-caching、validation，核对固定 SDK。若 CLI 降级，记录证据来源。跑下方基线命令。
- [ ] 1.3 核实两个旧 fixture、迁移映射、注册类、Schema 与交付清单的引用面。确认新 ID 不存在，保留旧基线。D1 未决时执行普通缓存用例，其他工作照常进行。

## 2. 先写失败用例

- [ ] 2.1 IMG-01、06、07。校验 V3 Schema、动态参数、直填与密钥隔离、无依赖时零请求、日志脱敏。独立验证不依赖 Relay 注册和配置。
- [ ] 2.2 IMG-02。以三图换装、反序接线、非方图、红绿双帧、宿主列表复现漏图及重复提交风险。覆盖设计 §4 素材边界。
- [ ] 2.3 IMG-03。四种协议各准备文生图和编辑的模拟请求及响应，检查地址、鉴权、全部素材、字段隔离、终稿解析和上传失败。
- [ ] 2.4 IMG-04、05。用模拟传输屏障覆盖 1–16 并发，加入乱序、尺寸不同、部分与全部失败、取消、限流以及异步查询超时。记录 RED 证据。

## 3. 实现与集成

- [ ] 3.1 新增 V3 节点与公共预检。先跑通 Gemini 的单张及三图换装，再实现公共并发、排序、状态和取消。核对缓存分支，不引入新 UI 按钮。
- [ ] 3.2 复用并适配 Images 两种格式、Chat、RunningHub。隔离下载鉴权，校验目标与资源上限。不得在导入或测试时访问网络。
- [ ] 3.3 注册并运行全量契约。检查 `tests/integration/test_native_schemas.py`、`tests/integration/test_optional_resources.py`、`tests/unit/test_psd_upload.py` 的总数及集合。保留 58 条旧映射和冻结数据，验证新增节点的独立契约、共 59 个注册和 8 类配色。
- [ ] 3.4 完成 D1 的用户决策记录，先同步规格再落实所选缓存测试。无答复时保留普通缓存并明确记录待决项，不能把强制重跑作为默认结论。
- [ ] 3.5 从 Schema 重生成帮助与清单，两次结果应一致。同步治理范围、README、OpenSpec 项目上下文、用户验收清单和验证报告。只更新当前计数，保留历史记录。若引入依赖，校验两处声明与缺依赖行为。

## 4. 交付与归档

- [ ] 4.1 落实两项 delta 到正式规格并确认旧约束仍成立。运行下方完整检查，检查文件差异，记录测试通过、跳过和未覆盖范围。实现提交须晚于规格提交，不混入无关改动。
- [ ] 4.2 核对设计 §4 全部用例，区分离线实跑、模拟服务和待用户宿主验证。实际付费、UI 动态端口、缓存与大图内存留给用户。不得要求用户的付费验收作为代码交付前提。
- [ ] 4.3 代码级交付完成后按仓库规则归档活动变更。避免手动合并增量后再次自动应用。校正相对链接，重建交付清单并再次验证。仅交付规格时保持变更活动状态。

## 核验命令

从仓库根目录运行。基线运行第一组。实现后先运行第二组，再运行第一组并检查已暂存差异。归档后移除针对活动变更 ID 的单项命令。

```bash
openspec validate add-api-image-generation --strict --no-interactive
openspec validate --all --strict --no-interactive
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/python tools/verify_delivery.py
git diff --check
```

```bash
.venv/bin/python tools/export_node_help.py
for file in web/*.js; do node --check "$file" || exit 1; done
node tests/verify_branding_js.js
.venv/bin/python tools/verify_delivery.py --create
.venv/bin/python tools/verify_delivery.py
```
