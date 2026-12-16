# 采用 relayapi 式 API Key 遮罩与本机保存

## Why

用户宿主经 HTTP 访问 127.0.0.1 时，重载工作流排队收到「API Key 含遮罩，请在节点中重新填写完整密钥」的校验失败。当前实现依赖浏览器 Web Crypto（安全上下文才可用）加密直填密钥，并把密文绑定到首次提交的地址；重载工作流、重启宿主或切换地址后必须重填，非 HTTPS/localhost 访问时无法加密。用户要求参照 ComfyUI-relayapi@aa5173f 的遮罩与本机保存实现。

## What Changes

- 前端扩展改用 relayapi 式输入与显示分离：界面与普通工作流只保存遮罩，排队时由 serializeValue 返回完整密钥，不依赖 Web Crypto、HTTPS 或 localhost；保留既有整栏粘贴替换与清空行为。
- 宿主在本机记录中按节点 ID 与 Base URL 保存直填密钥；仅剩遮罩时从记录恢复。无匹配记录、地址不符或旧版密文占位仍阻止生成，不回退到环境密钥。清空会删除记录，环境变量回退规则不变。
- 删除 RSA 公钥路由、加解密代码与 `cryptography` 依赖；节点 Schema 增加 hidden `unique_id`，同步更新说明、帮助、验证记录与回归测试。图像计算、协议分支与计费策略不变。
