# Change: 目录结构整理与 E-08 画布品牌化

## Why

用户要求参考成熟项目整理目录（根目录散落中文规则文档、生成文档与手写文档混放、测试证据混入测试源码目录）；用户批准 AusBoss 风格画布品牌化（E-08），需要自包前端扩展。

## What Changes

- 生成式节点帮助 `docs/MediaToolkit_*.md` → `docs/nodes/`
- 测试证据（results.xml、环境/打包/语法/素材记录）→ `tests/artifacts/`
- H3 提示词技能 `tools/MiniMax-H3/` → `.agents/skills/MiniMax-H3/`
- `重构方案.md` → `docs/`；根目录只保留 README.md、AGENTS.md 与包运行必需文件
- 新增 `web/media_toolkit_branding.js`（七分类画布配色）+ `WEB_DIRECTORY` + `[tool.comfy] web`（E-08）
- 测试宿主目录改为每进程独立（`tempfile.mkdtemp`），杜绝跨进程残留
- 维护文本统一 LF；`verify_delivery.py` 扫描范围加入 `web/`

## Impact

- 受影响 specs：`canvas-branding`（ADDED）、`node-package`（MODIFIED：帮助路径与宿主隔离）
- 节点 Schema、ID、输入输出与数值语义不变；E-08 不改实例颜色与工作流 JSON
- 前端实际渲染与搜索面板徽标待用户宿主验证（徽标来自 Registry 发布元数据）
