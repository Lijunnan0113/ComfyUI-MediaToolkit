# 提交 H3 多模态参考视频再生成

`MediaToolkit_SubmitH3ReferenceRegeneration` · MediaToolkit/视频

提交 MiniMax-H3 2K 视频再生成任务，立即输出 task_id，不等待生成完成。POST 属于付费服务；本地开发只做模拟 API 测试。只有提交与全部祖先缓存签名仍有效时才复用任务；清缓存、重启或祖先改变可能新建任务。POST 网络结果未知时不自动重发。供应商素材规格及真实服务效果待用户手动验证。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| api_key | STRING |  | MiniMax API Key；节点非空值优先，留空回退环境变量 MINIMAX_API_KEY；请勿分享含密钥的工作流。 |
| prompt | STRING |  | 必填；使用生成 768P 源视频时的最终提示词，去除首尾空白后提交。 |
| aigc_watermark | BOOLEAN | False | True 向 API 请求添加 AIGC 水印；False 请求不添加。 |
| base_video | VIDEO | — | 符合供应商 H3 再生成要求的 768P VIDEO；本地文件与内存流按原字节 base64 上传，URL 原样提交。保留旧实现本地单媒体 64 MiB 限制，未将它宣称为供应商限制。 |
| audio | AUDIO | — | 可选 AUDIO；取第一批 waveform，按 sample_rate 重编码 MP3 192 kb/s，素材角色 reference_audio；需要 PyAV。 |
| image_1 | IMAGE | — | 可选第 1 路 IMAGE；只取该批第一张，编码 PNG；图像依输入 1～4 的顺序追加，角色 reference_image，未连接则跳过。 |
| image_2 | IMAGE | — | 可选第 2 路 IMAGE；只取该批第一张，编码 PNG；图像依输入 1～4 的顺序追加，角色 reference_image，未连接则跳过。 |
| image_3 | IMAGE | — | 可选第 3 路 IMAGE；只取该批第一张，编码 PNG；图像依输入 1～4 的顺序追加，角色 reference_image，未连接则跳过。 |
| image_4 | IMAGE | — | 可选第 4 路 IMAGE；只取该批第一张，编码 PNG；图像依输入 1～4 的顺序追加，角色 reference_image，未连接则跳过。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | task_id | STRING | API 返回的 task_id，可保存后接查询节点续查；输出顺序与原节点一致。 |
