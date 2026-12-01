# Investment Agent 原稿归档对照

明确需要对照两份已完成原稿时，使用同证券、适用日期和同币种，分别核对两边的独立复核和原模型。完整伯克希尔研究直接执行[投资判断与改判条件](investment-judgment.md)。只用 Investment Agent 的新研究交其原生入口。

```sh
python3 -B <skill>/scripts/investment_agent_second_opinion.py \
  --berkshire-run <reviewed-berkshire-dir> --investment-agent-run <native-full-study-dir>

python3 -B <skill>/scripts/investment_agent_second_opinion.py \
  --berkshire-run <reviewed-berkshire-before> --berkshire-against <reviewed-berkshire-after>
```

伯克希尔侧接受通过原门禁的完整研究，以及 `valuation.required: true` 的正式专项。原先用 `--review-scope valuation` 完成独立复核且没有交付契约的专项，按原检查点和证据重新验证。专项必须有已复核的行情快照和可复算的 USD FCFF DCF，可只提供基准情景。纯财报简报的数值变化用 `compare_research_evidence.py` 核对。Investment Agent 侧使用已通过原生验证的 14 角色完整研究。

脚本只读。两边的常规收盘时点和价格都一致时，输出第二份减第一份的基准 DCF 每股差额。对接 Investment Agent 时还须验证其冻结长桥报价。收盘不一致或任一专项为 `LIMITED` 时，仅并列显示。保留专项的已复核限制。即使收盘相同，仍应回到模型核对预测、资本桥和估值假设的区别。
