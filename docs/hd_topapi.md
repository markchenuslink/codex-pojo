# Home Depot 采集方式

新任务默认使用 TopAPI。项目根目录的 .env 由后端加载，修改后重启后端。不要把密钥放进前端、聊天、Git 或截图。配置前先检查现有定时任务，已启用的任务也会使用新的默认方式。

    HD_CAPTURE_PROVIDER=topapi
    APIFY_TOKEN=在本地填写
    HD_TOPAPI_MAX_USD=0.10
    HD_TOPAPI_ZIP=95131

也可以使用 APIFY_API_TOKEN。Apify MCP 的 OAuth 会话不会传递给本地 Python 服务。

手动采集可单独选择紫鸟。批量切回紫鸟时设置 HD_CAPTURE_PROVIDER=ziniao。已有断点沿用原方式。仅影响 Home Depot 类目采集、每日计划和重点监测，保留旧的指定浏览器标签页采集入口。接口失败不自动启动浏览器。

首次建议设置 48 款，若需要重复观察已存在的商品，取消“仅入库历史未见商品”。只有含有效评分及评论的列表商品才进入目标计数。未配置 Token 时可选择紫鸟。

每次 Actor 调用传入 maxTotalChargeUsd，并按列表每条 0.0004 美元估算最大返回量。默认单次 250 条，每个类目链接最多 3000 条，实际入库可能更少。上限按每次运行计算，多个类目及定时任务分别计费。已启动的远端任务在暂停或网络异常时仍可能产生费用。提交结果未知时先核对 Apify 控制台。已保存运行编号的列表任务续采读取同一数据集。重点监测以商品编号请求基础数据，不购买评论、详情或附近门店附加项。

测试命令

    .venv\Scripts\python -m unittest backend.test_hd_topapi backend.test_market_scope backend.test_hd_selection backend.test_focus backend.test_lowes backend.test_lowes_listing
