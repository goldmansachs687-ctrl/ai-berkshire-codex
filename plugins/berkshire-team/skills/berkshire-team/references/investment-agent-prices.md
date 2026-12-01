# 价格观察

用户要求「用 Investment Agent 看价格路径」「给这份研报附价格观察」或同义请求时，可复用已启用的 Investment Agent 技术计算。纯价格观察直接做专项。有完整研报时，引用同证券类别的母稿和时点，将最新价格观察存为单独附件，不改定稿。合并请求中正常完成基本面研究；技术附页只说明价格走势和关注条件。未要求技术面时继续按原研究入口处理。

1. 用 `codex plugin list --marketplace investment-agent --json` 确认实际启用及版本，并定位该版本缓存中的 `bin/investment-agent`。先读实际 `technical-setup-review` 技能，再只调用下方适配脚本。入口、依赖或数据不足时记录原因，继续原伯克希尔任务。
2. 用已授权的 Longbridge `candlesticks` 为证券及宽基（如 SPY）取约 300 根前复权正常时段日线。行业基准有明确用途时加。检查响应未截断，核准相同交易日、已完成常规收盘和时区。此入口用抓取时最近一次已结束的 16:00 美东常规交易日，提前收盘日另作有限行情说明。可用 `map([.timestamp, .open, .high, .low, .close, .volume])` 缩小连接器输出。`retrieved-at` 记录抓取时点。前复权可因后续派息或拆股变化，抓取时间只证明这批行情于该时刻取得。历史研究仍用能证明可用时点的档案，当前数据不能截尾后用来复演。
3. 原始 JSON 顶层保留 `provider: "Longbridge"`、`method: "candlesticks"`、逐标的 `requests`（含 `symbol`、`period: "day"`、`trade_sessions: "intraday"`、`forward_adjust: true`）、`columns`（上述六列）及按真实符号索引的 `bars`。留足 Investment Agent 要求的历史区间，记录为什么选这些基准。

```bash
python3 <skill>/scripts/investment_agent_prices.py \
  --investment-agent <enabled-plugin>/bin/investment-agent \
  --candles <capture.json> --ticker GOOGL.US --benchmark SPY.US --sector XLC.US \
  --market-close <market-close-with-offset> --retrieved-at <capture-time-with-offset> \
  --out <new-observation-directory>
```

附页建议不超过五条。从 `price-observation.json` 引用收盘、趋势、相对宽基表现（21 个交易日超额收益百分点）和不同的支撑与技术失效位。原版 0.6.0 把距支撑标成距技术失效，并影响路径比率和评级；只采用适配脚本按明示失效位重算的距离。原评级、路径比率和行动字段留在原始结果。事件风险为 unknown 时注明下一事件日期未核。退出码 2 保留数据不足原因，其他失败记为不可用。附上本轮原始行情、适配输入和原生输出，报告香港研究日和美东行情时点。行情观察作为另页补充，核心财报核对和估值复算沿原范围执行，现有的经营争点照常用原观察规则。此接口只读公开证券行情，不给账户或交易工具传参，不把私人底稿交给外部插件。
