# Mac 节点联调

仅供单台受信任的 Mac 和模拟数据使用。不要将服务暴露到公网。首次配对信任已指定的 Tailscale 对端设备，该设备上的其他进程也可能先配对，因此限单用户可信主机。服务器启动后的首次登记窗口为 24 小时。配对完成后凭证持续有效，停止服务可立即阻断访问。

Windows 在 .team/bridge-host.txt 写入本机 Tailscale IPv4，在 .team/nodes.json 中登记 mac-mini 的 ip 字段。防火墙只允许该来源访问 TCP 8743。运行 python -m backend.node_bridge，核实输出的 SHA-256 证书指纹并通过可信渠道交给 Mac。服务不自动随系统启动。

Mac 在项目根目录运行 python3 mac/bridge_check.py 主机IP 证书指纹。无需第三方库。首次 POST /v1/pair 自动领用 POJO_NODE_TOKEN，保存到 ~/.config/pojo-node/POJO_NODE_TOKEN，权限 0600。后续优先使用同名环境变量，其次读取该文件。禁止回显、提交或发送凭证。配对冲突或证书指纹不匹配时停止并联系管理员。

其余接口均用 POST 和 Authorization Bearer 鉴权。/v1/heartbeat 登记一次心跳，/v1/claim/mock 返回固定模拟任务和回执编号，/v1/result 幂等写入独立的 .team/bridge.db，/v1/status 返回配对、心跳和完成时间。/v1/claim/disabled 与 /v1/claim/cooldown 是模拟拒绝分支，不能证明实际平台冷却已联动。真实节点停用由账号库 node_state 控制。此服务无正式任务、网页采集、生产提示词读取和商品入库功能。
