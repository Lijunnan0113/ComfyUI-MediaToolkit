## 1. 按 relayapi 恢复本机记录并取消遮罩校验

- [x] 1.1 规格更新：IMG-06/IMG-15 改为本机记录与不校验遮罩。
- [ ] 1.2 `core/api_credentials.py` 恢复节点目录 `api_key_store.json` 读写（0600、原子写入），遮罩按节点 ID 恢复。
- [ ] 1.3 删除节点 `validate_inputs` 遮罩拒绝与未使用的辅助函数。
- [ ] 1.4 更新 Schema 说明、帮助文档、`.gitignore`、验证文档与回归测试。
- [ ] 1.5 全量测试、Ruff、JS 检查、OpenSpec 与交付校验，归档规格。
