# Mac 节点联调

仅供单台受信任的 Mac 和模拟数据使用。不要将服务暴露到公网。首次配对信任已指定的 Tailscale 对端设备，该设备上的其他进程也可能先配对，因此限单用户可信主机。服务器启动后的首次登记窗口为 24 小时。配对完成后凭证持续有效，停止服务可立即阻断访问。

Windows 在 .team/bridge-host.txt 写入本机 Tailscale IPv4，在 .team/nodes.json 中登记 mac-mini 的 ip 字段。防火墙只允许该来源访问 TCP 8743。运行 python -m backend.node_bridge，核实输出的 SHA-256 证书指纹并通过可信渠道交给 Mac。双击 install-node-bridge.bat 可注册计划任务：登录后在后台运行，每分钟检查一次，退出后自动重开，日志在 .team/bridge.log。更新代码后再运行一次即可换成新版本。

Mac 在项目根目录运行 python3 mac/bridge_check.py 主机IP 证书指纹。无需第三方库。首次 POST /v1/pair 自动领用 POJO_NODE_TOKEN，保存到 ~/.config/pojo-node/POJO_NODE_TOKEN，权限 0600。后续优先使用同名环境变量，其次读取该文件。禁止回显、提交或发送凭证。配对冲突或证书指纹不匹配时停止并联系管理员。

其余接口均用 POST 和 Authorization Bearer 鉴权。/v1/heartbeat 登记一次心跳，/v1/claim/mock 返回固定模拟任务和回执编号，/v1/result 幂等写入独立的 .team/bridge.db，/v1/status 返回配对、心跳和完成时间。/v1/claim/disabled 与 /v1/claim/cooldown 是模拟拒绝分支，不能证明实际平台冷却已联动。真实节点停用由账号库 node_state 控制。此服务无正式任务、网页采集、生产提示词读取和商品入库功能。

## HD 试采包补传

配对后运行 python3 mac/bridge_check.py HOST PIN --bundle FILE --key KEY --sha256 SHA256。客户端不修改离线队列。只在核对回执后标记已送达，保留源文件供复核。

POST /v1/hd-trials 使用 Bearer 凭证、Content-Type application/json、Idempotency-Key（16 到 128 位字母、数字、下划线或连字符）、X-Content-SHA256（原始文件摘要）和 X-Pojo-Schema（pojo-hd-trial-v1）。原样发送 UTF-8 JSON 对象，records 为 1 到 5000 个非空对象的数组。包上限 2 MiB，需 Content-Length。原始字节保存到 .team/bridge.db 的 hd_trials 表供复核。可用本机 .team/expected-trials.json 按键指定 [摘要,字节数,记录数]。响应 pending_review 表示暂存成功，不代表正式商品入库。相同键及内容重试返回 duplicate=true，键与内容冲突返回 409，格式或摘要错误返回 422。

## Mac 每日列表采集

仅限 Home Depot 的 Bathroom Vanities。先启动 Mac 项目后端与采集 Chrome，完成配对后，在仓库根目录执行：

    .venv/bin/python -m mac.plan_worker HOST PIN

HOST 是中央服务的 Tailscale IPv4，PIN 是已核实的 SHA-256 证书指纹。保持进程运行，每 5 秒检查一次计划。使用已有采集后端，不执行任意命令。计划默认为关闭，Windows 时间达到执行时刻后，允许当日补领一次。两台机器都应停用同类本机列表计划。中央冷却、同日拦截、平台忙碌或无法确认中央状态时不下发。采集中停用计划仅影响后续任务。中断进程后当天不会自动重采。上传失败后本地 pending-hd.json 在下次轮询时重试，原始采集记录保留在 Mac 后端。结果存入独立复核表。采集提示词不作为脚本执行。

Mac 每天最多读 6 个列表页（mac/plan_worker.py 的 MAX_PAGES），读满即暂停并回传。遇到 403 时先上报“受限停止”，停止本次任务并由中央登记，再把已采到的商品以 partial- 开头的编号传入复核表。不要靠缩短间隔或换机器补量，数量不够时用多天累积。
