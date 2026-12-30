# Mac mini 自动接单

在已有项目根目录解压，覆盖 mac/bridge_check.py 和 mac/plan_worker.py。保留原来的配对文件。先启动 Mac 的项目后端和采集浏览器，再从项目根目录运行一次以下命令，保持进程在线。

```bash
.venv/bin/python -m mac.plan_worker 100.103.88.50 634782e994b81a30dac57895e03a834bc4b3d6dbf7659ffd4a5b84b205ebcee6
```

Windows 在 Home Depot → 采集任务设置 Mac 计划。Windows 和 Mac 可同时启用计划，Mac 领取不查询 Windows 采集服务。桥接服务须保持在线。按 Windows 日期每天限领一次，领单响应丢失也不自动重发，避免重复采集。断网后保留 pending-hd.json，收到匹配的回执才删除。不要删除冷却文件或绕过风控。

## HTTPS 协议

仅允许配对的 Mac 通过 Tailscale 连接 Windows 8743，校验证书指纹。均使用 POST、Authorization Bearer 已配对令牌、Content-Type application/json。不要向聊天或日志发送令牌。

- /v1/tasks/claim 每 60 秒提交 {}。无单返回 task=null 和 note。有单返回 task=hd-list、ref、plan、platform=hd、category=bathroom-vanities。list_allowance 是本单列表数量上限，detail_budget 是独立的详情额度，本单禁止请求详情。cooldown_seconds 为剩余冷却秒数，冷却期间不派单，详情额度 blocked 不单独阻止列表任务。执行期间每 15 秒 POST /v1/mac/beat，stop=true 时暂停。
- /v1/tasks/result 发送原始 JSON，最大 2 MiB。Idempotency-Key 等于 ref，X-Content-SHA256 为原始字节 SHA-256 十六进制。示例见下。重试必须保持字节一致。相同回传返回 duplicate=true，冲突或超额返回 409。status=pending_review 表示已写入 Windows 桥接库 hd_trials 和 trial_items，未合并正式商品主库。
- /v1/blocks 发送 {"ref":"mac-hd-20261228-list","platform":"hd","reason":"429"}，reason 可为 403、429、captcha、verification、cooldown、restricted。先停止访问再上报。仅接受已领取的任务，同一任务重复报告只生效一次。同步 Windows HD 冷却及当日封锁。
- 无商品和普通失败沿用 /v1/mac/outcome。未授权返回 401，来源不符或节点禁用返回 403。

```json
{"schema":"pojo-hd-trial-v1","ref":"mac-hd-20261228-list","node_id":"mac-mini","platform":"hd","category":"bathroom-vanities","mode":"scheduled","records":[{"id":"示例编号","title":"示例标题"}]}
```

## SKU 定向与尺寸轮换

Mac 每日列表和尺寸轮换在 Home Depot → 采集任务的 Mac 卡片，定向采集在 Home Depot → 重点监测。Windows 本机采集不受 Mac 设置影响。

- 尺寸轮换可设开关、尺寸、每小时页数（最多 3）和翻页深度（最多 12）。
- 定向采集可设时间、频率（每 1、2、3、7 天）和每次件数（最多 60）。对象为重点监测列表、全部已采商品或只采指定编号，标准为评分、评论、价格和宽度。指定编号优先且不受标准限制，其余按久未定向采集、评论多排序。
- 定时由 Mac 同步时触发，按 Windows 时间到点后当天可补采，因此实际领取最多晚约 15 分钟。筛选失败时下次同步重试。
- 定向结果进入采集记录和商品库，不写入重点监测的每日趋势，后者仍由 Windows 每日监测更新。
- Mac 每 15 分钟 POST /v1/mac/sync 一次，上报 SKU 结果和进度，取回设置与新 SKU。请求体不超过 4 KB，每次最多 20 条结果。回执丢失时会重复下发，Mac 按 ticket 去重。
- 未保存过轮换设置时 settings 返回 null，Mac 按本机默认运行。待领取的 SKU 可撤回，Mac 领取后不能撤回。
- Mac 上所有 HD 采集共用 mac/hd_budget.py 的锁和页数账，合计每小时最多打开 6 页。顺序为先 SKU，后轮换；每日计划等到空闲且至少剩 3 页时开始，等满 90 分钟回报「未启动」。
- 结果走 /v1/hd-trials，批次以 hd-sku- 或 hd-plugin- 开头，状态为 pending_review。
- 出现人机验证时 Mac 停止并在卡片上提示，须在 Mac 上人工处理后解除，网页不提供解除入口。
