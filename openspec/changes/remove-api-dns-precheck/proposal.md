# 去除 API 连接前 DNS 校验

## Why

节点 146 宿主实测显示连接前 DNS 校验会把本机 TUN/代理 fake-ip 解析结果当作内网目标拒绝，生成请求在发出前即失败。用户明确要求去除连接前 DNS 校验：域名解析与连接应交给系统网络栈与本机代理，节点只做本地字面地址与配置形态预检，不替用户的网络环境做判断。

## What Changes

- 移除默认传输的连接前 DNS 解析校验（`_GuardedHTTPSHandler`、`_ensure_connection_destination` 及 fake-ip 占位段豁免），并移除仅服务于该校验的传输层 `TransportError` 透传分支；`build_opener` 恢复为只含不跟随重定向处理。
- 保留本地字面地址预检：Base URL/结果图地址仍拒绝非 HTTPS、凭据、查询串、完整端点以及回环、私网、链路本地、CGNAT、保留地址、本地域、尾点/短写/进制 IPv4 等字面写法；不做 DNS 解析。
- 同步更新规格、回归测试与验证报告。
