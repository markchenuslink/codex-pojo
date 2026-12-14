# 电商自动化选品上架系统

## 启动

1. 双击 `start-backend.bat` 启动 FastAPI（`http://localhost:8000`，接口文档 `http://localhost:8000/docs`）。
2. 在 `frontend` 目录执行 `npm run dev`，打开 Vite 显示的地址（默认 `http://localhost:5173`）。
3. 在页面点击“同步全量库存”可从当前 `.env` 配置的 GIGA 环境同步收藏夹、库存和价格。

## 技术栈

- Vue 3 + TypeScript + Element Plus + Vite
- Python FastAPI + SQLAlchemy + SQLite（根目录 `data.db`）
- GIGA OpenAPI（凭据在本地 `.env`，不要提交）
- Windows 任务计划程序（调度模块待接入）

## 当前数据与页面

- 总览展示收藏夹商品数、低库存 SKU 数、快照时间和独立类目分区；“全部产品”导航下可展开类目分支，按类目单独浏览。
- 商品表展示 GIGA 首页图（可点击预览）、Buyer 可用量、Buyer 预估量、供应商可用量、供货价及完整类目路径。首页图地址写入 SQLite，库存口径分开保存。
- 本地 SQLite 已完成生产账号全量同步：8,347 条有效 SKU，101 个末级类目分区；库存同步覆盖 8,347 条，价格覆盖 8,344 条。
- 其中 200 条商品详情在同步期间未能取得类目详情，暂列“待分类”；可再次同步补齐。GIGA 商品列表接口返回 8,350 条，其中 3 条无有效 SKU 编码，无法作为商品记录导入。
- 旧有 179 条沙盒库存已从当前工作库清理；清理前的本地数据库备份为 `data-before-cleanup.db`（忽略、不纳入 Git）。

## 其他模块

Listing 草稿、审核、导出等后端能力保留。AI 选品、Windows 计划任务等页面目前作为后续扩展入口。

## Git 版本保护

每次调整前端页面或后端数据库设计前，先提交当前版本作为恢复点。`.env`、SQLite 数据库、导出数据和本地备份均由 `.gitignore` 排除。
