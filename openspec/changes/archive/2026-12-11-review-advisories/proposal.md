# Change: 处置 ECC 全量审查的建议项（40 条可执行项）

## Why

用户指示修复审查报告（`docs/代码审查报告-2026-12-11.md`）剩余 42 条建议项，使用 SDD 流程，授权全权推进。M3/M20、L7/L12 已在报告中合并，实际可执行 40 条。其中 M19（前端配色收窄）与 L9（任意路径保留）涉及已批准行为或设计决策，按治理规则处理；其余为显式错误处理、去重、魔法数字、测试覆盖与文档一致性修复。

## What Changes

按模块分组的处置（全部带回归测试，除纯文档/资源项）：

**core/ 共享层**
- M0：`rgb_tensor` 转发 `core.tensors.uint8_rgb_to_image`（防漂移注释，与 rgb_u8 同法）
- M1：`calibration_rgb_u8` 未知通道布局改 `raise ValueError`（原静默 np.stack 出 4 维数组）
- M2：`detect_gray_patches` 抽取 `_divider_bounds` 局部函数消除两段逐行重复（行为不变）
- M4：NumPy SVD 路径秩检查：有效秩 < features 列数时 raise（要求补色块或降阶）
- M5：`validate_parameters` 对必填非 widget 媒体输入补 None 检查（裸 AttributeError → 中文 ValueError）
- M6：`poll` 重试元组补 `http.client.IncompleteRead` 与 `json.JSONDecodeError`（与 submit 对齐）
- M8：`load_birefnet` 按 (路径, size, st_mtime_ns) 缓存 SHA-256，stat 未变时复用（同路径替换仍失效）
- M9：`first_image_float32` 增加 `rgb_only` 通道校验（C≥3；image_stack/alpha_blend 受益）
- M12：`reverse_rows` 解析非法项显式报错（原静默丢弃 + Unicode 数字崩溃）
- M18：`freeze_legacy_contracts` 仅宿主名称缺失跳过并 warning，其余 NameError/AttributeError 上抛
- L1：`core/color.py` logger f-string → 惰性 %s 参数
- L6：`core/workflow.py` 轮询间隔 0.1 → 常量 `POLL_SLICE_SECONDS`

**视频/H3**
- M7：`video_api_item` 对带 trim/crop 窗口的 VideoFromFile 输入明确拒绝（避免确认门身份与上传内容不一致）
- M22：新增 `H3Client.fetch` 编排测试（假 opener，成功/缺 URL 两路径）
- L2：`_download_locks` 下载完成后清理条目
- L10：H3 下载 URL 校验收紧为 https（警告不阻断已登记的 http 兼容——保持最小行为变化，仅记录）

**图像/掩码节点守卫**
- M10：`GetImageMaxDimension` 形状校验（`image.ndim != 4 or shape[0] < 1` → ValueError）
- M11：BiRefNet 节点内联转换删除，复用 `first_image_uint8_rgb`
- M13：`folder_images`/加载器对 OSError 显式处理：目录不可访问按空结果 + warning，文件读取失败保留数量与文件名
- M14：`mask_contour._mask_to_np` 校验张量类型/维度/非空（复用 first_mask_float32 语义）
- M15：`mask_edge_sharpen` 空掩码/非法维度显式拒绝
- M16：`mask_comparison` 非有限掩码在二值化前拒绝（NaN/Inf 不再映射为满分）
- M17：`draw_bboxes_mask._normalize_bboxes` 集中校验字段（dict、有限实数、非布尔；mask_from_bbox 拒绝 NaN/Inf）
- M23：六个图像/掩码节点的自包含黄金输出基线（不依赖 MEDIATOOLKIT_LEGACY_SOURCE，消除覆盖空窗）
- L3：edge_sharpen `*30`/focus_stack `*5` 具名常量
- L5：四节点黑色标记张量收敛 `core.tensors.black_rgb_marker()` 常量
- L11：框颜色 `hash(str(label))` → `zlib.crc32`（跨进程确定）

**色彩节点**
- M21：`detect_gray_patches` 梯度成功路径用例（构造灰阶条带图）
- L0：`compute_white_balance` 死参数 `use_preset` 删除（节点 Schema 保留该控件并继续传参说明其回退语义——仅移除 core 层死形参）
- L4：sample_corner 采样尺寸 30 → 常量
- L8：`apply_color_correction`/`apply_white_balance` execute 补 `validate_parameters` 调用

**工具/前端/交付**
- M19：`beforeRegisterNodeDef` 收窄到 `category.startsWith('MediaToolkit/')`，其他分类不写颜色（配套 spec 修改：删除"未知分类回退默认色"，改为"仅本包分类着色"；tests/verify_branding_js.js 断言同步更新）
- M3：`core/color.py`（现约 950 行）拆分为 `color_chart.py`（几何检测采样）、`color_transfer.py`（统计迁移）、`matrix_protocol.py`（基函数与序列化协议）、`color.py`（编排）；先核对 legacy_contracts/manifests 引用面
- L7：`convert_workflow._matrix_check` 协议模块启动时加载一次复用
- L13：`color_defects.json`/`image_mask_defects.json` 增加消费测试（登记↔测试一致性锁定）
- L14：SC24/Datacolor24 色卡资源从 wheel package-data 排除（保留磁盘与交付清单，登记原因：预置给用户后续自定义色卡用）
- L15/L16：`docs/验证报告.md` 编译计数与 torchvision 差异修正
- L17：`tools/verify_delivery.py` 纳入 `examples/*.json` SHA256

**保留不动（设计决策，登记于验证报告）**
- L9：folder_* 任意路径访问按 §2 设计保留（用户指定的任意文件夹输入是既定用途）

## Impact

- 受影响 specs：`canvas-branding`（MODIFIED：配色作用域收窄为本包分类）、`node-package`（MODIFIED：必填媒体输入 None 检查、通道/形状/有限值校验场景扩展）、`delivery-verification`（MODIFIED：examples/ 纳入清单校验）
- 行为变化均为"非法/退化输入明确报错"与"作用域收窄"，正常输入路径数值不变；基线 npz 无需重生成（M1/M12/M14-M16 的行为变化输入不在基线内）
- M3 拆分属结构整理：冻结契约语义不变，六方 ID 一致性复核纳入验收
- 测试总数预计 283 → 310+
