# Tasks

## 1. 规格

- [x] 1.1 在 `docs/重构方案.md` 登记 E-08 例外、批准记录与目录树
- [x] 1.2 在 `AGENTS.md` 登记 comfy CLI/skills 与 SDD 流程规则

## 2. 实现

- [x] 2.1 移动生成帮助、测试证据、H3 技能与规则文档并同步全部引用
- [x] 2.2 `export_node_help.py` 输出 `docs/nodes/`；`verify_delivery.py` 扫描 `web/`
- [x] 2.3 `pyproject.toml` package-data 与 `[tool.comfy] web`
- [x] 2.4 创建 `web/media_toolkit_branding.js` 与 `WEB_DIRECTORY`
- [x] 2.5 `sdk_harness.py` 宿主目录 mkdtemp 隔离
- [x] 2.6 行尾统一 LF

## 3. 验证

- [x] 3.1 `tests/unit/test_web_branding.py`（4 项）与 `tests/verify_branding_js.js` 通过
- [x] 3.2 全量 pytest（264 通过 / 172 跳过）、Ruff、交付校验 135 文件
- [x] 3.3 `docs/验证报告.md` 更新本机环境记录；`docs/手动验收清单.md` 增加 E-08 行
- [ ] 3.4 用户宿主：配色渲染效果、Registry 徽标（发布后）——待用户手动验证
