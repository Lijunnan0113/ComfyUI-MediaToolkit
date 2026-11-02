# 提交 H3 首帧视频再生成

`MediaToolkit_SubmitH3FirstFrameRegeneration` · MediaToolkit/视频

提交 MiniMax-H3 2K 视频再生成任务，立即输出 task_id，不等待生成完成。POST 属于付费服务；本地开发只做模拟 API 测试。只有提交与全部祖先缓存签名仍有效时才复用任务；清缓存、重启或祖先改变可能新建任务。POST 网络结果未知时不自动重发。供应商素材规格及真实服务效果待用户手动验证。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| api_key | STRING |  | MiniMax API Key；节点非空值优先，留空回退环境变量 MINIMAX_API_KEY；请勿分享含密钥的工作流。 |
| prompt | STRING |  | 必填；使用生成 768P 源视频时的最终提示词，去除首尾空白后提交。 |
| aigc_watermark | BOOLEAN | False | True 向 API 请求添加 AIGC 水印；False 请求不添加。 |
| first_frame | IMAGE | — | 原始首帧 IMAGE；批次仅取第一张，内部量化 uint8、RGBA 丢弃 alpha 后编码 PNG，素材角色为 first_frame。 |
| base_video | VIDEO | — | 符合供应商 H3 再生成要求的 768P VIDEO；本地文件与内存流按原字节 base64 上传，URL 原样提交。保留旧实现本地单媒体 64 MiB 限制，未将它宣称为供应商限制。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | task_id | STRING | API 返回的 task_id，可保存后接查询节点续查；输出顺序与原节点一致。 |
