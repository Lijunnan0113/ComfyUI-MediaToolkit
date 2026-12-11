# Tasks

## 1. 规格

- [x] 1.1 proposal.md + tasks.md + specs 增量（canvas-branding / node-package / delivery-verification MODIFIED）
- [ ] 1.2 规格提交（openspec validate --strict 通过后提交）

## 2. core/ 共享层（M0/M1/M2/M4/M5/M6/M8/M9/M12/M18/L1/L6）

- [ ] 2.1 rgb_tensor 转发 uint8_rgb_to_image；calibration_rgb_u8 未知通道 raise；_divider_bounds 去重
- [ ] 2.2 SVD 秩检查；validate_parameters 必填媒体 None 检查；first_image_float32 rgb_only 通道校验
- [ ] 2.3 poll 重试元组补全；reverse_rows 显式解析；freeze 工具异常区分 + warning
- [ ] 2.4 load_birefnet digest 缓存；logger 惰性参数；workflow 轮询常量
- [ ] 2.5 各项回归测试

## 3. 视频/H3（M7/M22/L2/L10）

- [ ] 3.1 video_api_item trim/crop 拒绝；fetch 编排测试；_download_locks 清理；URL https 收紧记录
- [ ] 3.2 回归测试

## 4. 图像/掩码节点（M10/M11/M13/M14/M15/M16/M17/M23/L3/L5/L11）

- [ ] 4.1 image_max_dimension 形状校验；BiRefNet 复用 first_image_uint8_rgb；folder 加载 OSError 契约
- [ ] 4.2 mask_contour/mask_edge_sharpen 空输入校验；mask_comparison 非有限拒绝；draw_bboxes 字段校验
- [ ] 4.3 六节点自包含黄金基线（M23）
- [ ] 4.4 魔法数字常量化；黑色标记收敛 core.tensors；crc32 颜色；回归测试

## 5. 色彩节点（M21/L0/L4/L8）

- [ ] 5.1 detect_gray_patches 成功路径用例；compute_white_balance 死形参移除；sample_corner 常量；apply 节点补校验
- [ ] 5.2 回归测试

## 6. 工具/前端/交付（M19/M3/L7/L13/L14/L15/L16/L17）

- [ ] 6.1 品牌化 JS 收窄 + canvas-branding spec 同步 + verify_branding_js 断言更新
- [ ] 6.2 core/color.py 按职责拆分（color_chart/color_transfer/matrix_protocol/color.py），六方一致性复核
- [ ] 6.3 convert_workflow 协议加载一次；缺陷 fixture 消费测试；SC24/Datacolor24 出包登记
- [ ] 6.4 验证报告计数修正；verify_delivery 纳入 examples

## 7. 验证与归档

- [ ] 7.1 全量 pytest + Ruff + verify_delivery + node --check + openspec --strict
- [ ] 7.2 验证报告与审查报告处置状态更新；L9 保留决策登记
- [ ] 7.3 归档 change
- [ ] 7.4 用户宿主复核（待用户手动验证）
