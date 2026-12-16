## MODIFIED Requirements

### Requirement: IMG-05 Stable results and failures

系统 SHALL 返回槽 0 `images` IMAGE 列表（`is_output_list=True`）、槽 1 `response` STRING、槽 2 `status` STRING。成功图按原请求编号升序逐张组成 CPU float32 RGB 张量列表，每项形状 [1,H,W,3]，值域 0–1，项数等于成功数。禁止自动写图或使用占位图。

#### Scenario: Out-of-order partial success

- **WHEN** 4、2、3、1 依次完成，3 超时，其他图中有尺寸差异
- **THEN** 输出列表顺序 1、2、4，每项为单项张量 [1,H,W,3]。以 1 的尺寸为准，等比缩放并居中补黑边。状态列明目标 4、已发 4、成功 3、失败 1、失败编号与原因、尺寸变化和费用风险
- **AND** 有正文时与成功图片编号对应。纯图或无正文返回空串。进度按完成数更新，失败也计入完成数

#### Scenario: Downstream list selection

- **WHEN** 成功 3 张后把 `images` 接入按索引取项的列表节点，或接入普通非列表节点
- **THEN** 列表第 N 项只含第 N 张成功图（每项 [1,H,W,3]）；按索引 0 取项只得到第一张成功图，而非全部成图。普通非列表节点按项逐次执行

#### Scenario: No usable result

- **WHEN** 所有请求均失败，包括 HTTP 200 但无图、限流、损坏图片和超时
- **THEN** 抛出中文汇总错误，不返回空图或伪成功，错误与日志中不得含原始响应、密钥、提示词、参考图、带签名的下载链接
