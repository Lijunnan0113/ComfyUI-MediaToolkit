# 维护规则

先阅读本目录的 `重构方案.md`；它维护范围、例外和验收分工。

实现、修复和文档编辑遵守 `.agents/skills/pristine/SKILL.md`。ComfyUI 开发依据 `.agents/skills/comfyui-node-*/SKILL.md` 中九份技能，并以固定官方 SDK 源码和真实证据校正技能示例。

节点参数帮助只维护于 Schema，使用 `tools/export_node_help.py` 重新生成，不手动维护第二份参数规则。验证结论必须区分离线执行、mock 与用户实际宿主验收。
