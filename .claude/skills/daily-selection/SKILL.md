---
name: daily-selection
description: 督导并执行选品系统的每日计划。用户说“跑今天的选品”“检查采集”“看看哪些值得投入”“帮我找货源”时使用。
---

先读 `docs/agent-playbook.md`，然后：

1. 运行 `python -m backend.agentctl status`。后端没启动就按提示启动。
2. 有步骤没完成，且没有受限冷却：`python -m backend.agentctl run`。每隔几分钟看一次 `status`，直到显示“空闲”。
3. 逐条处理“问题”，处理办法见 playbook 的“问题怎么处理”。
4. 看 `advice`，抽查 2 到 3 条：理由里的数字和事实是否一致，图片判断是否合理。
5. 向用户汇报：今天是否正常、值得投入的款和理由、需要用户决定的事。

采纳建议、确认费用和上架只能由用户做。
