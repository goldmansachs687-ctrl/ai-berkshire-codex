# 赔率与预期差数据

在研究目录内保存估值输入及原始证据，运行 [`recompute_all.py`](../scripts/recompute_all.py) 刷新估值输出与离线图表。复看历史研报时在临时副本上复算。

## 非对称赔率

有同一只证券、同一报价币种的现价与保守、基准、顺利三种每股价值，且本轮生成 `valuation-methods.json` 时，其中的 `risk_reward` 随复算更新。三种价值取自本轮原型情景，沿用原型的每股报价币种。跨币种按 `fx = 财报币种 / 报价币种` 换算。缺少可辨认的三种情景时，保留已有估值输出。

| 字段 | 计算 |
| --- | --- |
| `upside_to_bull_pct` | （顺利值 − 现价）÷ 现价 |
| `upside_to_base_pct` | （基准值 − 现价）÷ 现价 |
| `downside_to_bear_pct` | （现价 − 保守值）÷ 现价 |
| `reward_risk_ratio` | 见下表 |
| `status` | 见下表 |

三个幅度用带符号的小数表示，例如 `0.10` 对应 10%。赔率使用完整精度的幅度，再按中点取偶数的规则舍入到小数点后两位。

| 条件 | `status` | `reward_risk_ratio` |
| --- | --- | --- |
| 现价在保守值与顺利值之间 | `normal` | 上涨至顺利值的幅度 ÷ 下跌至保守值的幅度 |
| 现价等于或低于保守值 | `floor_protected` | `null` |
| 现价等于或高于顺利值 | `no_upside` | `0.0` |

保守值、顺利值和现价相等时，采用 `floor_protected`。保守值随模型假设变化，清仓红线仍需对应经营证据。

## 可选的预期差快照

在同目录保存 `consensus_gap.json`。文件存在时，脚本校验并把对照表写入 `charts.html`。文件缺省时可照常复算。可手填有来源的数据，或在公告前用 [`freeze-consensus`](us-earnings.md#财报前冻结一致预期)从 Yahoo Finance 写入当前营收与 EPS 快照。图表始终读取已保存的数据。

```json
{
  "symbol": "<证券代码>",
  "as_of_date": "2026-01-01",
  "currency": "CNY",
  "consensus_source": null,
  "metrics": [
    {
      "period": "<实际财期>",
      "metric_name": "<可比较的经营指标>",
      "unit": "<共同单位>",
      "basis": "<会计口径或业务范围>",
      "consensus": null,
      "our_base": null,
      "implied_by_price": null,
      "gap_summary": "暂缺可核验的预期快照和同口径模型值。"
    }
  ]
}
```

示例展示缺数写法。日期用 `YYYY-MM-DD`，币种用三个大写字母，表中金额统一按该币种。指标按同一财期、单位、业务范围和会计口径比较。`unit` 和 `basis` 可随指标填写。三个数值字段接受有限数值、十进制字符串或 `null`，缺数原因写入 `gap_summary`。

- 自动抓取时，顶层 `consensus_source` 包含 Yahoo Finance 来源 URL 与 UTC 抓取时点，行级 `snapshot_as_of` 记录该行对应的香港擷取日，行级 `consensus_source` 保留该行来源。首次填入的 `our_base` 与 `implied_by_price` 为 `null`。
- 同日同相对期间、指标及口径重新抓取时，仅更新对应共识和来源时点。手填的 `our_base`、`implied_by_price` 与 `gap_summary` 均保留。Yahoo 本次缺值时保留已有同日共识及其原行来源。自动营收单位为 `units`，EPS 为 `per share`。
- 跨日的相对期间各自保留，图表按行标明擷取日。已改成实际财期、不同单位或已核对其他会计口径的手填行随原值保留。使用同一只证券与币种的研究目录。比较跨日快照前，先把 Yahoo 滚动标签对齐到实际财期。

引用一致预期时，在 `consensus_source` 写明数据源及可定位的快照。只有全部一致预期字段为空时，来源可填 `null`。底稿保留原值、可得时点、换算依据及现价反推入口。历史回看使用在研究截止时点已可获得的资料。 详见[买方研究规则](buy-side-research.md)和[证据表](evidence-ledger.md)。

`metrics[].implied_by_price` 填入同一报价反解后可回代的数值，单位、财期和口径与该行 `consensus`、`our_base` 对齐。固定假设、不同财期或无法独立反解的项留 `null`，用 `gap_summary` 标明固定条件或缺口。反向 DCF 的三行指标沿用 `metrics`。新增的两个顶层对象均可省略，旧快照沿用原表。

| 可选对象 | 字段与口径 |
| --- | --- |
| `reverse_dcf` | `quote_as_of` 为带时区的 ISO 8601 报价时点，`quote_price` 为正的报价。`quote_currency` 可选，填三个大写字母，省略时沿用顶层 `currency`。`discount_rate_pct`、`terminal_growth_pct`、`excess_cash_discount_pct` 均用百分点数，例如 `10.5` 表示 10.5%。折现率为正且高于永续增速，现金折扣范围 0–100，`20` 表示计入八成。`stretch_summary` 为非空的预期拉伸度说明。`reproduced_quote` 可选，填同币种的正值回代价格。 |
| `conviction_ladder` | `tier` 取 `L0`、`L1`、`L2` 或 `L3`。`target_range_pct` 为与档位一致的两个百分数，例如 `[2, 4]` 表示 2%–4%。`upgrade_trigger` 写非空的量化经营门槛及核验财期，L3 写复查条件。`sector_cap_pct` 默认取 25–30 之间的百分点数。使用模拟组合正式预算时，可加 `portfolio_mandate: true` 并填章程上限（大于 0、至多 100）。预算尚未确定时可省略整个对象，并在文字中保留研究阶梯及预算缺口。 |

## 仓位阶梯

用同一证券、币种和估值证据时点的报价判断。以可核实且与估值相关的关键披露作为核心事实，以待核的后续经营结果作为升级信号。两类证据分别记录。按已满足的最高档列研究目标区间。实际交易与仓位由投资者决定。

| 档位 | 研究目标区间 | 判定 |
| --- | --- | --- |
| L0 | 0% | 价格高于一档线（基准值 × 80%）、有效赔率低于 2.0x、核心事实缺失或硬性证伪红线触发，任一即锁定 L0。其余尚未达到更高档的情况也归 L0。 |
| L1 | 2%–4% | 价格不高于一档线且赔率至少 3.0x，关键经营升级信号仍待核销，或已验证季数不足。 |
| L2 | 6%–10% | 价格与赔率达到 L1，且预先约定的改判条件已连续兑现 1–2 个财报季。事前写明须核销一季还是两季。 |
| L3 | 12%–18% | 通过 L0 的锁定检查后，同时满足三项。价格不高于二档线（保守值）或赔率至少 5.0x。核心现金流或护城河底线已有实证。计入拟议仓位后的同赛道总暴露不高于已确认的赛道上限。 |

赔率从 2.0x 到低于 3.0x 时，未独立满足 L3 条件的，继续列 L0。`floor_protected` 的赔率为 `null`，二档价格可以用于 L3 路径，仍须核清核心事实、经营底线和赛道预算。其他赔率缺失情形先查缺口。赛道预算核对的是拟议仓位纳入后的合计占比。预算或合计暴露缺失、或合计超限时，按已核实条件停在较低档。

纯函数 [`evaluate_conviction_tier`](../scripts/consensus_gap.py) 接收报价、两档线、赔率、核心事实和证伪状态，以及连续验证季数与赛道预算。仓位与赛道参数使用百分数。输出建议档位、目标区间和研究边界声明。

## 可选的 Macro/Quant 体检

公司研究完成原型三情景后，可在风格底稿加入 `macro_quant_check`，用 [`validate_macro_quant_check`](../scripts/style_profiles.py) 校验。四项分别为 `rate_fx_sensitivity`（利率与汇率冲击及影响）、`realized_vol_max_dd`（历史波动率、最大回撤及各自分位）、`portfolio_correlation_note`（与模拟持仓的相关性和共同暴露）和 `crowding_short_interest`（拥挤程度、做空比例）。有数据时记来源、日期、计算范围和口径，缺数据时标明缺口。 [详细字段](style-profiles.md)

体检用于识别共振和数据缺口。长期价值和安全边际沿用已核实的伯克希尔主模型。实际交易与仓位由投资者决定。
