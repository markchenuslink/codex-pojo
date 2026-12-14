# 电商自动化选品上架系统

## 启动
1. 双击 `start-backend.bat`，后端 API 地址为 http://localhost:8000，接口文档为 http://localhost:8000/docs。
2. 在 `frontend` 目录执行 `npm run dev`，打开终端显示的前端地址。
3. 在总览点击“导入 GIGA 库存”导入工作区内的 CSV 样本。

## 技术栈
- Vue 3 + TypeScript + Element Plus + Vite
- Python FastAPI + SQLAlchemy + SQLite（根目录 `data.db`）
- XLSX/CSV 导出基础依赖 openpyxl

## 当前能力
- 总览数据卡片、低库存计数和任务/数据接入状态
- 导入 GIGA 收藏夹库存 CSV、搜索和浏览产品
- 建立 Listing 草稿、生成规则草稿、编辑、审核通过/退回、导出通过数据 CSV
- 展示选品、供应商、采集和 Windows 调度模块的待接入状态

## 真实接入待补
文档明确指出仍需 GIGA 库存 API 字段明细、监控类目清单、正式模板/业务规则及紫鸟连接配置。当前 Listing 生成是本地规则草稿，不调用大模型；导出为通用 CSV，未冒充 HD/Lowes 官方模板文件。Windows 任务计划程序注册尚未执行。
