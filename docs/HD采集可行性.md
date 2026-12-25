# Home Depot 美国站采集方案

## 现有数据能回答什么

对 hd_catalog/history/latest.csv 按 Internet # 去重，Bathroom Vanities 共 6,891 个编号。标题、链接、主图各 6,891，型号 6,889，品牌 6,523，美元价 5,635，评分和评论数各 4,888。只统计非空，历史快照可能过期。缺评分不能当作零评论。未取得同期完整商品清单，无法估计全类目覆盖率。

## 取数路径

1. [官方联盟计划](https://www.homedepot.com/c/SF_MS_The_Home_Depot_Affiliate_Program)提供商品数据源。申请后先确认是否允许竞品分析、保存期限、变体范围与更新频率。取得授权直链并配置 HD_FEED_URL 后，按 [现有导入说明](hd_catalog.md)执行 .venv\Scripts\python backend/hd_catalog.py download --category "Bathroom Vanities"。尚未验证实际文件格式。
2. 第三方 [SerpApi 列表](https://serpapi.com/home-depot-search-api)按类目、筛选和分页收集编号，固定 delivery_zip 和 store_id。[详情](https://serpapi.com/home-depot-product)使用 engine=home_depot_product 和 product_id 补型号、UPC、描述等。先核查使用权限和计费。本次仅核对文档，未调用付费服务。
3. 公开网页在允许范围内抽查。用 https://www.homedepot.com/p/ 加九位编号定位。当前环境 curl 直连 203486567 完整链接和读取 robots.txt 均遭拒，遇到拒绝停止。网页读取工具能读出编号、型号及价格，不代表自建脚本可以持续批量访问。
4. 已有本地快照用于增量比对。列表和详情分别保留来源、时间、邮编、门店、价格类型。不要把开卡优惠当作商品价。本次公开页 203486567、203486570、320686810 分别显示 159、199、439 美元，与 hd_catalog/HD公开页核验_20261221.csv 中详情价一致。该文件五条中四条列表价高出十美元，原因未确定。

## 验证是否覆盖大部分商品

先选浴室柜，固定地区和时间窗口，按宽度、品牌、价位分组翻页，记录每页新增编号。按 Internet # 去重，保留不同颜色尺寸的独立编号。用同期授权清单与采集结果交集数除以清单唯一编号数。只有页面显示总数时报告粗估，注明变体合并、分页上限及缺货过滤。另按分组随机抽取共 100 款核验价格、图片、规格和可售状态，次日复测。记录成功率、字段非空率、价格一致率和每千个有效编号成本。

门店库存与配送按地点和时间单独记录。真实销量、转化率、广告花费及退货率无法从上述公开样本可靠推算。
