# HD 批量商品目录

在项目根目录运行。生产库只读。history 和 feed 各自保留快照，latest.csv 包含库中所有曾见商品，按最近记录日判断新旧。价差为同类目同编号最近两个有记录日期的价格差，未统一门店、邮编或促销，不能直接认定调价。同日重复以最后输入为准。缺失不判下架。

    .venv\Scripts\python backend/hd_catalog.py history
    .venv\Scripts\python backend/hd_catalog.py HD商品样本.csv --category 浴室柜 --day 2026-12-17 --out hd_catalog/test
    .venv\Scripts\python backend/hd_catalog.py download --category "Bathroom Vanities"

download 从环境变量 HD_FEED_URL 读取已获许可的 HTTPS 直链。确认用途、文件日期和字段后才安排每日运行。默认日期为本机当天，补录请传 --day。按类目文本包含筛选，去掉 --category 可导入所有类目。不同范围请用不同 --out 以隔离历史。导入失败会回滚，导出文件被占用时请关闭后重跑。

接受 UTF-8 CSV、TSV、竖线分隔文件，可 gzip 压缩。建议表头 Category,Internet#,Title,Price,Brand,Model,Rating,Reviews,ProductUrl,ImageUrl 。前三列必填，编号也可从商品链接解析。仅限美元，需确认 ID 是美国站九位 Internet #。尚未验证官方文件格式或完整性。
