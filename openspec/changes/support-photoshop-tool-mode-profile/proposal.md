# Photoshop 对象选择使用本机工具模式校准

## Why

Photoshop 26.5.0（26.5 (20250318.r.16 0a154be)）已校准出矩形 0、套索 1。现场请求的 toolModeProfile 为空，原库在 selecting-object-tool 报 TOOL_MODE_UNCONFIRMED。用原库 JSX 和模拟的同一安装信息离线复现，传入本机校准后通过，改变 build 后仍被拒绝。

## What Changes

单张 RGB 原图和 BOX 仍经一次临时 PNG 交接与 Photoshop 框选返回原尺寸 MASK，执行时可将节点包根目录的 tool-mode.json 路径交给原库。缺少文件保留默认行为，失败给出中文定位提示。保持节点接口和默认缓存，不改原库、不内置专机数据、不自动校准或重试。

## Impact

影响 PS-03、核心调用、回归测试与 Windows 使用说明。校准文件仅保存在本机，不随仓库交付。
