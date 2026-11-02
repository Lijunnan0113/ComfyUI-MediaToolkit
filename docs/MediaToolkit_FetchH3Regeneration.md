# 查询并下载 H3 视频

`MediaToolkit_FetchH3Regeneration` · MediaToolkit/视频

按已有 task_id 查询 H3 视频，成功后下载到宿主 output。返回真实 SDK VIDEO、原 task_id、状态 JSON；不创建新任务。查询网络故障最多连续重试 10 次，总时限 1800 秒；本地中断不代表远端取消。下载经长度、解码与校验记录检查后原子发布，同任务在本进程串行下载；无有效完成记录的已有文件重新获取。缓存不保证跨进程去重或供应商素材完全性。真实 API/宿主输出目录效果待用户手动验证。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| api_key | STRING |  | MiniMax API Key；节点非空值优先，留空回退环境变量 MINIMAX_API_KEY；请勿分享含密钥的工作流。 |
| task_id | STRING |  | 非空 task_id；可用于重启后主动续查，仍受供应商查询窗口约束。 |
| poll_interval | INT | 5 | 正常状态查询间隔，单位秒，1～60；网络故障重试间隔最多 3 秒，总时限 1800 秒。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | video | VIDEO | 下载文件包装为 SDK InputImpl.VideoFromFile，保留 VIDEO 类型，可接宿主保存视频节点。 |
| 1 | task_id | STRING | 去除首尾空白后的原 task_id；用于保存与继续查询。 |
| 2 | status_json | STRING | 成功任务的原始 task 状态 JSON；只作为状态输出，不写入日志。 |
