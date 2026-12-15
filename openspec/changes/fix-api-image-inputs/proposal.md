# 修复 API 图像生成输入与直填密钥保护

## Why

固定 SDK 通过 get_finalized_class_inputs、build_nested_inputs 和 EXECUTE_NORMALIZED 执行多行提示词及默认 Gemini 时，提示词为单元素文本列表，接口协议为含 api_format、thinking_level、response_modalities 的字典，原节点报「接口协议必须是文本」。GPT Image 2 还多一层 request_format 字典。原模拟测试绕过了 SDK 的动态输入整理。relayapi 使用多行 STRING，密钥仅遮罩，serializeValue 仍返回原文。

## What Changes

- 按 SDK 结构读取协议及子控件，保持提示词、参考图分组、计费次数与节点端口不变。
- 仅为此节点提供直填遮罩与浏览器加密。新增只读公钥路由，进程内私钥不落盘。地址变更、刷新后仅剩遮罩或重启导致密文失效时须重填。
- 保留原 API 客户端直填与默认环境变量规则。已有文件、上游连线和外部 API 客户端提交的明文不受浏览器控件保护。
