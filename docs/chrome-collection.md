# 普通 Chrome 分层采集

## 首次部署

1. 在运行采集后端的 Windows 主机使用普通 Chrome。推荐为采集单独创建一个浏览器个人资料，避免读取工作账号的地区设置。在一个个人资料中加载一次即可。
2. 打开 `chrome://extensions`，启用“开发者模式”，选择“加载已解压的扩展程序”，指定项目的 `chrome_collector` 目录。请保留此目录。扩展只需要两个零售网站与本机的访问权限，另使用 alarms、webRequest 和 scripting。扩展 ID 应为 `pkfehpcjfojhoicokjhhcndimopaadlp`。
3. 重启现有 Home Depot 和 Lowe’s 后端，团队版使用原启动脚本重新构建。旧计划保留时间、目标和启用状态，启动前检查已启用的计划。升级不会删除商品库或历史记录。无需额外 API Key。
4. 在项目根目录执行 `.venv\Scripts\python.exe -m backend.check_listings --site hd`。Lowe’s 使用 `--site lowes`。不要与正在运行的采集同时执行。检查只读一页，不写商品。扩展约每 30 秒检查任务，点击扩展图标也可以立即检查。
5. 检查返回 ready 后，在平台“采集任务”先手动采 5 件，再检查跨页采集和暂停续采。核实 Chrome 当前门店、邮编和网页价格。验收后再设置每日时间、数量和单次时长。电脑需保持唤醒，Chrome 和后端都需运行。

## 数据范围

- 列表层读取网站展示的商品、价格、评价和链接。按平台和类目分开存储，只有有效评分和至少一条评论的商品计入目标。每日新品按本地历史首次出现统计，无法保证每天有足够新品。
- 详情层只对重点监测名单中当天缺测的商品逐件检查价格、评分和评论。浴室柜先用热门榜更新，再按每日上限补查详情。详情不占列表配额。按需在平台里启用重点监测的独立时间。
- 访问受限、验证、错误分页或扩展离线时检查任务记录。遇到 403 或验证时任务停止，该网站 1 小时内不再打开页面，请核实访问许可。不会切换到收费接口。原有已入库商品保持不变，旧接口的部分分页位置与网页不兼容，如旧任务无法续采，请从新增模式建立新任务。

## 维护

后端按页临时监听 127.0.0.1:18765，只接收指定扩展来源，传递页面地址和结构化结果。两个后端共享单页通道。请勿将该端口转发至外网。扩展读取商品页并关闭自己创建的标签。正常任务不调用语言模型。

修改解析规则后，在项目根目录运行 `.venv\Scripts\python.exe -m backend.build_chrome_parsers`，然后在 Chrome 扩展管理页重新加载。测试使用隔离 Chromium 配置和本地样例，不访问真实商品站点。

```powershell
.venv\Scripts\python.exe -m playwright install chromium --no-shell
$env:TEST_EXTENSION='1'
.venv\Scripts\python.exe -m unittest backend.test_chrome_extension backend.test_listing_volume
```
