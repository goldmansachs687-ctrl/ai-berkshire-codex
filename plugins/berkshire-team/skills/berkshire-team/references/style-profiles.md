# 可选买方风格与 Macro/Quant 体检

先完成[伯克希尔工作流](../SKILL.md#完整研究)的四角色独立取证、AIVA 联合、LangGraph 独立多空、四类经济原型三情景估值和[三章正文](report-template.md)。买入与持有先过商业本质、护城河、资本配置和 5–10 年自由现金流安全边际。底座完成后，可以在同一轮底稿或附注选一个风格，说明它要解决哪个未决问题。宏观和量化信息用于观察风险暴露及复查条件。实际交易与仓位由投资者决定。

## 风格与适用证据

| 风格 | 建议经济原型及场景 | 补充关注 |
| --- | --- | --- |
| `berkshire_core` | 默认。适用 `fcff`、`capex`、`roe`、`epv`。 | 商业本质、ROIC、护城河久期、资本配置和 5–10 年自由现金流安全边际。无额外战术权重。 |
| `quality_compounder` | 稳态 `fcff` 或 `roe`。如腾讯、Costco、万事达卡的复利问题。 | 比较增量再投资回报和可拓展市场，追踪每股自由现金流转化，分清营运资金时点与持续性改善。 |
| `garp_expectation` | `capex` 或高增长 `fcff`。如英伟达、拼多多、Alphabet 的预期差问题。 | 对照反向 DCF 隐含增速与同口径一致预期，检验资本开支回收期及未来 2–4 季的经营验证信号。 |
| `cyclical_special` | `epv` 或转型期 `capex`。如阿里的转型现金流及品牌周期研究。 | 核对资产负债表现金托底、重置成本安全垫以及库存、利润率何时体现经营拐点。 |

公司仅作问题示例。当前主原型和情景仍由经营机制与同口径财务证据确定。风格可帮助选择复查指标和阅读顺序。新的重估或证伪结论须回到[买方研究规则](buy-side-research.md#从观察到重估或证伪)，把影响落到长期前提或可复算的估值输入。

[`style_profiles.py`](../scripts/style_profiles.py) 提供 `get_style_profile(style="berkshire_core")` 和 `suggest_style_profiles(archetype)`。前者返回标签、适用原型与可加权因子，后者返回默认基准及适用的风格建议。实际采用哪个透镜由本轮证据决定。

可用 `validate_style_weights(style, weights_pct=None)` 校验显式战术权重。省略权重时返回空对象。有权重时使用该风格的全套因子，每项为 0–100 的有限十进制百分数，合计精确为 100。因子权重只用于附注中排列复查优先级，三情景和长期安全边际继续按各自底稿复算。

| 风格 | `weights_pct` 因子 |
| --- | --- |
| `quality_compounder` | `reinvestment_runway`、`fcf_conversion` |
| `garp_expectation` | `reverse_dcf_gap`、`capex_payback`、`catalyst_delivery` |
| `cyclical_special` | `balance_sheet_floor`、`replacement_cost`、`inventory_margin_inflection` |

## Macro/Quant 可选数据口径

`validate_macro_quant_check(data=None)` 接受省略或 `null`。提供对象时写齐四项。每项写 `status` 和非空 `note`，注明可能影响的暴露或待核缺口。

- 数据尚缺时写 `{"status": "missing", "note": "<缺口及待核材料>"}`。
- 数据可用时写 `status: available`，再附非空 `source`、`as_of_date`（`YYYY-MM-DD`）、`basis` 和下表字段。来源可引用研究底稿或可核查的公开披露，口径和期间随数值一起留存。

| 字段 | `available` 的核验口径 |
| --- | --- |
| `rate_fx_sensitivity` | `rate_shock_bp` 与 `rate_impact_pct` 记录利率冲击及影响。 `fx_shock_pct` 与 `fx_impact_pct` 记录汇率冲击及影响。均为有符号数。 `basis` 标明币对及方向、基准估值和冲击的影响对象。 |
| `realized_vol_max_dd` | `realized_vol_pct` 为非负的实际波动率，`max_drawdown_pct` 为 0–100 的回撤幅度。 `realized_vol_percentile`、`max_drawdown_percentile` 为 0–100 的分位。 `basis` 写回报序列、样本期间和频率、年化与分位比较口径。 |
| `portfolio_correlation_note` | `note` 说明与现有持仓的同一经济暴露及可能的偏离。若已有同口径实测，可附 `correlation`，范围 −1 至 1。 `basis` 写比较持仓、收益币种和样本窗口。 |
| `crowding_short_interest` | `crowding_flag` 采用 `low`、`medium`、`high` 或 `unknown`，`short_interest_pct` 为非负数或 `null`。已知一项时在 `note` 标明另一项缺口。 `basis` 写机构持仓口径、拥挤度阈值和做空比例分母。 |

`*_pct` 使用百分数，例如 6.2% 写 `6.2`。Python 接口接收 `Decimal`、整数或十进制字符串，并把数值归一化为 `Decimal`。体检可单独校验。参见[买方数据规范](buy-side-data.md)。
