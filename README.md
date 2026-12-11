# ComfyUI-MediaToolkit

49 个原生 V3 节点，按色彩、图像、掩码、流程、输入输出、分割、视频分组。节点中文显示名不加 CHW 前缀；运行入口仅使用 ComfyExtension，不注册旧 ID 或依赖 workflow-encrypt。画布上节点按功能分组着色（自包前端扩展，可用 `comfy extension` 关闭）。

本次交付是本地源码与离线验证结果。实际 ComfyUI 加载、界面（含 E-08 画布配色渲染）、工作流保存重载、GPU/模型和线上服务效果均为**待用户手动验证**。BiRefNet 配套架构尚未取得；H3 组合节点及 task_id 持久任务文件已整理为重设计稿，尚未实施。搜索结果面板中的包徽标（logo）来自 ComfyUI Registry 发布元数据，需发布后生效；本仓库 `resources/` 不含图标资源。

## 安装

1. 由用户将本目录放入自己的 `ComfyUI/custom_nodes/ComfyUI-MediaToolkit`。请先在仅宿主内置节点与本包的环境手动验收，并将旧 CHW 包移出该验收环境；不需要 workflow-encrypt 提供注册或控件。
2. 使用该 ComfyUI 的 Python 安装 `requirements.txt` 中核心依赖。宿主负责提供 torch、ComfyUI V3 SDK 和 folder_paths，本包 requirements 不重装 torch。
3. 色卡 colour-science 路径需要可选 `colour-science`，有/无此库的求解路径并非透明等价。若需要相同基线，请按验证报告记录的版本及路径使用。
4. 视频编码需要宿主 PyAV 与相应编解码器。BiRefNet 请先阅读 [模型安装说明](docs/BiRefNet模型安装.md)，仅有权重不能推理，不会自动下载架构或模型。
5. 拷贝后可先运行 `python tools/verify_delivery.py` 校验交付源、资源与说明与本地一致。
6. 由用户启动自己的 ComfyUI 并完成 [手动验收清单](docs/手动验收清单.md)。本次开发未安装、启动、连接或操作用户的 ComfyUI，也未部署。

固定离线 SDK 源码为 [ComfyUI 08ff3c11](https://github.com/Comfy-Org/ComfyUI/tree/08ff3c11b3a85eb07c2c06f21cb378ac2e086840)，并非用户宿主版本证明；使用其他版本须手动确认兼容。原生接口依据 [官方 V3 迁移文档](https://docs.comfy.org/custom-nodes/v3_migration)。

## 工作流迁移

旧 ID 不会在运行时识别。参见 [完整节点映射](docs/节点迁移映射.md)。用户主动运行以下离线工具，它只写新副本：

```powershell
python tools/convert_workflow.py 旧工作流.json 新工作流.json
```

支持固定布局的平面 UI workflow 0.4/1.0 和 API prompt；子图、无法识别的控件布局、矛盾的控件元数据会明确拒绝。非本包/未知节点保留并报告。旧校正矩阵缺乏可证明协议时需重新计算，工具不会补猜测字段。转换副本的实际执行、保存和重载仍待用户验证。工具所需 NumPy/OpenCV/torch 应使用已安装本包依赖的 Python。

E-01 更换全部 ID；E-02 删除无效白平衡 linearize_gamma 控件；E-03 生产/消费使用版本化矩阵协议；E-04 透明图像按实际位深统一归一化；E-05 延迟可取消且不再重置显存峰值统计，保留默认缓存规则；E-06 图像与掩码生成 RGBA 保留半透明 alpha；E-08 增加自包前端画布分类配色（`web/` + `WEB_DIRECTORY`，不改 Schema 与缓存语义）。转换 E-05/E-06 节点会报告语义变化。Cyclist 系列暂缓纳入。未连接、None、标记图、eager 求值、首帧/整批差异及输出槽位按旧有效行为保留。

## 帮助与验证

- 每个节点的输入、输出和参数选项说明维护在原生 Schema；`docs/nodes/MediaToolkit_*.md` 是生成结果。
- [验证报告](docs/验证报告.md)区分数值执行、官方 SDK 离线检查、模拟 API 与实际宿主待验证项。
- [视频验证说明](docs/视频验证说明.md)记录确认、缓存、下载、媒体身份及支持限制。
- [H3 视频节点重设计](docs/H3视频节点重设计.md)定义拟议的 Ctrl+B 操作、提交查询组合、任务 JSON、恢复与迁移规则；当前节点仍按原接口运行。

## 重新验证

创建独立开发环境，按 `tests/requirements.lock.txt` 安装已记录的测试依赖，再在本目录执行：

```powershell
python -m pytest tests -q
python -m ruff check .
```

`tests/sdk_harness.py` 使用 `.agents/sdk-reference` 中固定官方 SDK，并只模拟宿主目录、进度、取消边界。HTTP 和模型推理使用 mock；测试禁止真实网络连接，不产生付费请求。开发技能、SDK 参考和测试不进入运行注册；模型权重不进入 Python 发布包。部分新旧对照测试需要仓库外的旧 CHW 源码；未提供时相关测试会跳过，不能将历史测试总数视为公开环境中的运行结果。
