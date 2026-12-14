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
- 全部产品支持按类目、库存状态和当前可用数量筛选；表格展示当前可用量、24 小时/3 天/一周/一月库存变化、折扣后价格和近一周价格变化百分比。
- 库存和价格变化按真实同步快照计算。只有同步历史达到对应比较周期时才显示变化值；缺少历史基线时显示“—”，不会用当前数据伪造历史。
- 本地 SQLite 已完成生产账号全量同步：8,347 条有效 SKU，101 个末级类目分区；库存同步覆盖 8,347 条，价格覆盖 8,344 条。
- 其中 200 条商品详情在同步期间未能取得类目详情，暂列“待分类”；可再次同步补齐。GIGA 商品列表接口返回 8,350 条，其中 3 条无有效 SKU 编码，无法作为商品记录导入。
- 旧有 179 条沙盒库存已从当前工作库清理；清理前的本地数据库备份为 `data-before-cleanup.db`（忽略、不纳入 Git）。

## 其他模块

Home Depot 单页试采：在紫鸟创建 CLI 任务会话（`ziniao-cli session start --agent codex --model other --summary "Home Depot 竞品试采"`），打开已授权店铺的浴室柜搜索页，用 `ziniao-cli page list --session <会话ID> --store-id <店铺ID>` 查看标签 ID；在“采集任务”输入会话、店铺和标签 ID 后点击采集并刷新状态。试采仅保存当前页可识别的商品链接和卡片文本，非完整快照；需在实际页面验证解析效果。会话结束后按 CLI 规范结束任务会话。请勿将账号密码填入页面。

Listing 草稿、审核、导出等后端能力保留。AI 选品、Windows 计划任务等页面目前作为后续扩展入口。

## Git 版本保护

每次调整前端页面或后端数据库设计前，先提交当前版本作为恢复点。`.env`、SQLite 数据库、导出数据和本地备份均由 `.gitignore` 排除。
