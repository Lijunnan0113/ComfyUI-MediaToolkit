# Gemini 图像尺寸适配开发计划

已完成阶段 01～05C 离线开发、验证与归档（规格提交 `4482aa3`，实现提交 `2c35205`），已使用 `openspec archive add-gemini-image-resize --skip-specs -y` 归档至 `openspec/changes/archive/2026-12-28-add-gemini-image-resize/`（17/17 任务完成）。真实 ComfyUI 宿主、画布、GPU、实际工作流及 512 档四项暂定尺寸（`632×424`、`600×448`、`448×600`、`424×632`）的真实 Gemini 原始回包核验仍待用户手动验收。下文路径相对仓库根目录。[设计](design.md)记录来源和复现，[功能规格](specs/gemini-image-resize/spec.md)与[注册增量](specs/node-package/spec.md)定义通过条件。

## 0. 审查范围

- [x] 0.1 对照 1hewNodes 的子类、父类和共享补边函数，离线复现两个错位问题，并保留双输入软掩码对照。
- [x] 0.2 比对 56 项分辨率，记录证据、4 项暂定值及复核办法。列明节点边界和验收场景。
- [x] 0.3 评审 GR-01 的最少输入、GR-02 的 512 档暂定值，以及 GR-04、GR-06 的掩码与源尺度语义。若有原始回包，按[尺寸证据](design.md#尺寸证据)核实对应项。（GR-01 的最少输入、GR-02 的 512 档暂定值、GR-04 的图像与掩码配对及 GR-06 的源尺度语义均已经过独立技术审核；未调用付费 API，512 档 632×424、600×448、448×600、424×632 仍为暂定值，未取得真实 Gemini 原始回包核验；待核验事项保留在正式规格 `openspec/specs/gemini-image-resize/spec.md`、`docs/已知问题.md`、`docs/验证记录/Gemini图像尺寸适配.md` 和 `docs/手动验收清单.md`，未声明用户已确认实际输出尺寸，未完成真实 API、宿主或 GPU 实测。）

## 1. 选尺寸，不处理像素 · GR-02、GR-03

- [x] 1.1 在 `tests/unit/test_image_resize.py` 独立列出预期宽高，核对 56 个固定项和 7 个自动选项。覆盖 512 档待核实项、极端比例、横竖方向、两种双档、面积并列和 0.02 容差内外的样例。
- [x] 1.2 在 `core/image_resize.py` 建立有序预设和纯尺寸匹配函数。记录上游来源及改写范围。固定选项逐项命中，表中每个尺寸作为输入经 `auto` 仍返回自身。此步无需分配 4k 图像或加载宿主。

## 2. 主画布和掩码 · GR-01、GR-04

- [x] 2.1 先根据复现记录固定两项回归断言。仅图像裁切与显式全 1 掩码结果相同，只有掩码时每个图像输出的批量与掩码一致。测试不导入外部节点包。
- [x] 2.2 在同一核心模块实现共用几何变换、插值和缺失配对补全。验证中心裁剪、奇数余量、补边有效区、拉伸、黑白两帧与非对称软掩码、全零掩码。用非居中标记核对位置，避免仅检查张量形状。
- [x] 2.3 验证输入均为空和批量、宽高不匹配的错误。不额外模拟宿主连线，不改变现有公共张量函数。

## 3. 补边和源尺度 · GR-05、GR-06

- [x] 3.1 补齐常量颜色、均色、延拓、镜像、透明。用边缘不同的图、单像素反射轴、RGB 和半透明 RGBA 验证边界像素、通道和掩码。更换补边颜色时 MASK 保持相同。
- [x] 3.2 由原始尺寸计算参考面积，从主输出生成源尺度结果。核对 480×480、640×640、554×554 及 1935×1080 四个样例。补齐第 2 步两个回归在源尺度输出上的断言。
- [x] 3.3 运行 `.venv/bin/python -m pytest tests/unit/test_image_resize.py -q`。尺寸、批量、掩码和取景位置精确比较，同环境 float32 插值与独立参考的像素比较使用 `atol=1e-6, rtol=0`，同时核对 dtype 和设备。

## 4. 接入一个 V3 节点 · GR-01、节点包增量

- [x] 4.1 新增 `nodes/image/resize_image_for_gemini.py`，在 `extension.py` 注册一次。Schema 提供中文说明、各端口提示和默认值。复用现有参数校验。节点只把输入交给核心函数并封装四个结果。
- [x] 4.2 在 `tests/integration/test_native_schemas.py` 核对新增 ID 和端口，更新 `test_optional_resources.py`、`test_workflow_surface_baseline.py` 和 `tests/unit/test_psd_upload.py` 的总数预期。保持 58 条迁移映射、两份旧契约与原有 60 个节点行为不变。
- [x] 4.3 用固定 SDK 测两组单图调用和一个双帧张量批次。将裁切后的两对结果分别交给「遮罩质心裁剪」，核对可直接执行、帧数与实际像素。用 `.venv/bin/python tools/export_node_help.py` 生成帮助与清单，再次导出字节稳定，迁移映射无差异。

## 5. 交付与归档

- [x] 5.1 将两个增量合入正式规格，同步节点包 Purpose、`openspec/project.md`、架构索引和 AC-01。README 补一条连线示例。在手动验收清单、分项记录与验证报告中区分上游复现、离线结果、未实测尺寸和真实宿主待验项。
- [x] 5.2 运行全量 pytest、Ruff、OpenSpec 严格校验和 `git diff --check`，复核差异后重建并验证交付清单。确认没有改动生成请求、引入外部节点包依赖或修改旧 ID，再在规格提交之后单独提交实现。
- [x] 5.3 归档 `add-gemini-image-resize`，核对正式规格、相对链接和清单覆盖。重跑校验后提交归档。全程使用离线素材，不启动用户宿主或调用付费 API。（阶段 05C 已使用 `openspec archive add-gemini-image-resize --skip-specs -y` 归档至本目录，全部 8 份正式规格与归档前逐字节一致；归档后 `openspec validate --all --strict` 为 8 passed / 0 failed，`pytest`、`ruff check .`、`git diff --check`、冻结范围差异与交付清单 388 项均验证通过，准备创建归档提交。）
