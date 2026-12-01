# 季报重估与调仓核对

财报夜先锁定实际财期、公告前预测及首次披露时点，按[财报快评](earnings-flash.md)核对经营变化和证据。战略定锚继续沿用伯克希尔四角色、AIVA 与 LangGraph 多空证据、主原型三情景和长期安全边际。实际交易与仓位由投资者决定。

1. 读回原研报或 [IC Memo](ic-memo.md) 的重估线、证伪红线和连续升级条件。注明冻结版本及位置。红线成立须有结构性受损的证据，并写清被推翻的长期前提。单季波动先复查模型输入。 [观察、重估与证伪](buy-side-research.md#从观察到重估或证伪)
2. 用最新的同口径公告、监管原文或可核验经营数据，对照原规定的财期、指标和阈值。分别记录红线、重估线、连续兑现季数以及现金流或护城河底线。披露不全时标为待核，并写出缺哪项证据。 [预期差与阶梯](buy-side-data.md)
3. 锁定最新报价、估值快照与组合标记，注明来源和带时区的报价时点。检查拟议权重计入后的赛道暴露、现金和单票上限。已持有的标的按保守值和一档线情景复算调仓前后组合回撤。旧估值用于压力对照时，保留其来源及原时点。
4. 交付重估与调仓备忘录，注明新旧研究阶梯、拟议权重、障碍和压力回撤变化。按证据选择一项行动结论。备忘录与压力预演均为研究产物，正式模拟记账另由人工核准。

| 结论 | 证据和行动 |
| --- | --- |
| 证伪清仓 | 已核红线触发，撤回依赖该前提的持有判断，有持仓时预演目标权重为零。 |
| 触发重估 | 已核的重估线触发，列需复算的变量和期限，再复核估值及安全边际。 |
| 触发加仓 | 红线与重估线均已核验未触发。候选阶梯高于原阶，所需季度信号已兑现，拟议比例落在新阶梯区间，赛道和适用的组合风控均通过。 |
| 维持观察 | 证据未齐、仍在原阶、未达到拟议区间或组合风控拦截时，写清下一项待核指标。 |

## 离线输入

- `symbol`、`old_tier`、`quote` 和 `valuation` 为必填。 `quote` 含 `price`、`currency`、带 UTC 偏移的 ISO 8601 `as_of` 及来源说明 `source`。 `valuation` 接受 Risk X-Ray 的三情景对象或 `run_dir`／`valuation_file`，相对路径从输入 JSON 所在目录起算。报价币种须一致。
- `evidence` 含 `period`、`redline_status`、`reestimate_status`、`core_facts_verified`、`confirmed_quarters`、`required_confirmed_quarters`、`cashflow_floor_verified` 和 `references`。两种状态均用 `clear`（已核未触发）、`triggered`（已核触发）、`unknown`（待核，缺省）。已核状态须在 `references` 提供 `redline` 或 `reestimate` 出处，已核事实须提供对应的 `core_facts`、`cashflow_floor`，连续兑现季数为正须提供 `upgrade`。升级门槛须预先选定为 1 或 2 季，缺省 1 季。
- 可选 `proposed_target_pct` 填调仓后的总持仓百分比，例如 `15` 表示 15%。没有组合快照时可以显式补充 `sector`，包含 `current_pct`、`current_position_pct`、`cap_pct` 与可选 `group`，此时只评估两道仓位上限。提供组合时采用账本和章程中的暴露。沙盒输入设 `sandbox: true`，并在证据说明中区分真实披露与假设。
- 提供 `--portfolio-dir` 可读取链式账本。标的报价与账本最近标记不一致时，显式提供完整的 `--quotes` 和所需 `--fx-rates`。如需压力测试其他标的，以 `--valuations` 提供同口径估值快照。

```sh
skill='04 开发与工具/插件与技能/插件安装包/berkshire-local/berkshire-team/current/skills/berkshire-team'
python3 -B "$skill/scripts/reunderwrite.py" --input review-input.json --output reunderwrite-note.md \
  --portfolio-dir 'reports/model-portfolio/sandbox' --quotes quotes.json \
  --fx-rates fx-rates.json --valuations valuations.json
```

计算入口为 [`reunderwrite.py`](../scripts/reunderwrite.py)。评估不写入账本。
