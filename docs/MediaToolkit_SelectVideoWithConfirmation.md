# 视频选择与确认

`MediaToolkit_SelectVideoWithConfirmation` · MediaToolkit/视频

从三路 VIDEO 按 selected 选择原对象。首次 Queue 中断，后续不同 Queue 的同选择/同媒体版本确认后放行；第三次及后续可复用确认，改选、换媒体或重启重新确认。每次执行检查输入存在，无文件持久化状态；连接的上游仍 eager 求值。只支持带稳定 extra_pnginfo.workflow.id 的上下文，URL 无可信版本不支持确认。媒体内容身份包含解码后帧、音频、帧率及 alpha，开销待实际视频验收。真实宿主队列/工作流隔离待用户手动验证。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| selected | COMBO | video_1 | video_1 选第 1 路；video_2 选第 2 路；video_3 选第 3 路。选择必须对应已提供的 VIDEO，改选需下一次 Queue 确认。 |
| video_1 | VIDEO | — | 可选第 1 路原生 VIDEO，透传其对象及音频；未连接时不能选择该路放行。 |
| video_2 | VIDEO | — | 可选第 2 路原生 VIDEO，透传其对象及音频；未连接时不能选择该路放行。 |
| video_3 | VIDEO | — | 可选第 3 路原生 VIDEO，透传其对象及音频；未连接时不能选择该路放行。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | video | VIDEO | 确认后的原 VIDEO 对象，不转换媒体、不改变帧或音频。 |
| 1 | selected_index | INT | 所选输入编号：video_1→1、video_2→2、video_3→3，保留原输出槽顺序。 |
