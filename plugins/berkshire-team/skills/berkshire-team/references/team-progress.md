# 团队调度与研究进度

完整研究由主代理用真实子代理完成商业、财务、行业、风险四份底稿。按并发席位分批安排。主代理登记运行，收到成果后注明实际角色 ID 和产物，子代理各自写分配的文件。每位先独立交稿，再分享结论和反证。

在初始化后的研究目录启动进度面板，给用户本地入口。有具体取证、模型变化或阻塞时更新，便于恢复。

```bash
python3 <skill>/scripts/research_run.py progress-start --run <目录> --question '本轮问题' --next '下一步' --timezone Asia/Hong_Kong
python3 <skill>/scripts/research_run.py checkpoint --run <目录> --role <角色ID> --status running --agent-id <真实ID> --note '具体任务'
python3 <skill>/scripts/research_run.py checkpoint --run <目录> --role <角色ID> --status complete --agent-id <真实ID> --file <底稿> --note '结果或未决项'
python3 <skill>/scripts/research_run.py progress-event --run <目录> --note '已有发现' --next '下一步'
python3 <skill>/scripts/research_run.py progress-stage --run <目录> --stage delivered --note '正文、数值核对与披露缺口已登记' --next '下次披露需追踪的改判信号'
```

四份有效底稿齐全后，使用 [LangGraph 现场辩论](langgraph-debate.md)推进到估值。保留开篇、质询、答复、补证和裁决。随后复算模型，核对核心证据，以正文落盘、更新公司索引并切入 `delivered`（已交付）作为结束状态，在进度记录中留存正文链接、最终数值核对结果和披露缺口。

恢复时先读现有运行目录和产物，按需用 `resume --run <目录> --status` 检查交付状态、角色检查点和下次改判信号。旧面板的完成、有限及受阻状态仍服务原协议记录。中断的辩论用 `graph-debate --resume` 恢复。
