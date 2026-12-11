# Tasks

## 1. 规格

- [x] 1.1 proposal.md + tasks.md + specs 增量（canvas-branding / node-package / delivery-verification MODIFIED）
- [x] 1.2 规格提交（openspec validate --strict 通过后提交，2f12c19）

## 2. core/ 共享层（M0/M1/M2/M4/M5/M6/M8/M9/M12/M18/L1/L6）

- [x] 2.1 rgb_tensor 转发 uint8_rgb_to_image；calibration_rgb_u8 未知通道 raise；_divider_bounds 去重
- [x] 2.2 SVD 秩检查；validate_parameters 必填媒体 None 检查（widget 校验先行 + AnyType 豁免）；first_image_float32 rgb_only 通道校验
- [x] 2.3 poll 重试元组补全（IncompleteRead/JSONDecodeError）；reverse_rows 显式解析；freeze 工具异常区分 + warning
- [x] 2.4 load_birefnet digest 缓存（stat 键）；logger 惰性参数 ×7；workflow 轮询常量 POLL_SLICE_SECONDS
- [x] 2.5 各项回归测试

## 3. 视频/H3（M7/M22/L2/L10）

- [x] 3.1 video_api_item trim/crop 拒绝；fetch 编排测试（成功/缺 URL）；_download_locks 清理；URL 校验保持现状并登记（最小行为变化）
- [x] 3.2 回归测试 ×3

## 4. 图像/掩码节点（M10/M11/M13/M14/M15/M16/M17/M23/L3/L5/L11）

- [x] 4.1 image_max_dimension 形状校验；BiRefNet 复用 first_image_uint8_rgb；folder 加载 OSError 契约（folder_images + read_bytes 双路径）
- [x] 4.2 mask_contour/mask_edge_sharpen 空输入校验；mask_comparison 非有限拒绝；draw_bboxes + mask_from_bbox 字段校验
- [x] 4.3 六节点自包含黄金基线（image_mask_golden.npz，seed 20261009）
- [x] 4.4 EDGE_GAIN/DEPTH_TRANSITION_SHARPNESS/CORNER_SAMPLE_SIZE 常量；black_rgb_marker 收敛；crc32 颜色
- [x] 4.5 回归测试（golden 8 用例含守卫汇总 + M13 OSError 契约）

## 5. 色彩节点（M21/L0/L4/L8）

- [x] 5.1 detect_gray_patches 成功路径 + 不足拒绝用例；compute_white_balance use_preset 形参文档化保留（节点位置传参，删除破坏契约调用）；sample_corner 常量；apply 节点补校验
- [x] 5.2 回归测试 ×3

## 6. 工具/前端/交付（M19/M3/L7/L13/L14/L15/L16/L17）

- [x] 6.1 品牌化 JS 收窄（MediaToolkit/ 前缀守卫）+ canvas-branding spec 同步 + verify_branding_js 断言更新（node --check 通过）
- [x] 6.2 core/color.py 拆分为 color_chart(312)/color_transfer(110)/matrix_protocol(205) + color.py(441) 编排层；全公共名重导出（导入面/路径加载/六方一致性不变）
- [x] 6.3 convert_workflow 协议加载一次（_load_matrix_protocol）；缺陷 fixture 消费测试（L13，登记 id 注释关联）；SC24/Datacolor24 出包（pyproject 注释）
- [x] 6.4 验证报告 89→90 份 + torchvision 差异登记；verify_delivery 纳入 examples

## 7. 验证与归档

- [x] 7.1 全量 pytest 297 通过/172 跳过（283→297）；Ruff E4/E7/E9/F 全绿；verify_delivery 161 文件；node --check；openspec --strict
- [x] 7.2 验证报告处置段更新；审查报告状态标注；L9 保留决策登记（任意路径为 §2 设计）
- [x] 7.3 归档 change
- [ ] 7.4 用户宿主复核（待用户手动验证）

## 保留决策（登记于验证报告）

- L9：folder_* 任意文件系统路径按 docs/重构方案.md §2 设计保留（用户指定的任意文件夹输入是既定用途），不加根目录约束。
- L10：H3 下载 URL 保持 http/https 前缀校验（供应商 CDN 形状未确认，主机白名单暂缓；已登记 docs/视频验证说明.md 同类暂缓项）。
- L0：use_preset 形参文档化保留（节点以位置参数传入，删除破坏契约调用签名）。
