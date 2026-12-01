# 本轮多方法复算

每次新完整研究、单独估值或估值更新，用本轮资料评估五项方法。先复核报告期、行情日期、证据截止时间及沿用的假设。证据充分时实际计算。数据不足时保存具体缺口及已查来源，结构性不适用时写明原因及证据。用户只问财报或公司基本情况时，按其指定范围交付。补证或辩论改动输入后，重算受影响的输出。按[写作标准的估值分析](report-writing.md#二估值分析)先列有不同经营逻辑的未来路径，再为适用方法取同口径输入。

## 分部估算与主业交叉核验

### 分部利润不足时的区间

先用已披露的同期间分部营业利润。仅披露分部毛利时，按「分部毛利 − 已分配经营费用」得到估算 EBIT。将集团经营费用先分为可直接归属项和共享项。共享项选有经营依据的分配键，例如同一成本口径的人员、使用量、销售或毛利占比。写明所用费用池、比例、依据和至少两种可辩护情景，逐项核对分部利润、保留在总部的费用、抵销及其他集团项目能否对到合并 EBIT。无法拆子业务时，可用披露分部或主业与其他资产的可复算桥。

对各段 EBIT、同期间倍数或现金流分别给出有源据的区间。合计分部经营价值时计入未分摊总部成本，资本桥只过一次。有分部利润但缺同行时，可用有证据的资本化率、成熟经营情景或可复算的母公司隐含主业区间，说明它和 DCF 有哪些共同输入。集团只披露收入或连有依据的估计锚都缺时，先给能核实的合并拆分、主要成本与假设边界。只在营业利润和定价都有依据的层级给金额区间。记录尝试过的来源、缺口及不能独立定价的部分，不能用资料不足直接留下空白，也不能把猜测写成分部披露。机器五法按既有证据规则记录状态；条件性区间在附注中披露，可核对的结果写进正文。

### 隐含倍数与维持现金

先对齐证券、时间、币种和经营范围。隐含主业 EV/EBIT 用「主业隐含企业价值 ÷ 同口径正常化税前营业利润」。由可比普通股市值桥接主业企业价值，列出现金、债务、优先和非控股权益、非经营资产及可支持的非主业价值调整。用「主业隐含普通股价值 ÷ 同口径正常化稀释普通股盈利」得到主业 P/E，或按相同稀释股数换成每股。移除非主业价值时同时移除其盈利。只有合并口径可复算时，给带清楚标签的合并经营代理，不把它称为独立分部倍数。前瞻与历史期分别标注。亏损、接近零或不可比的分母不报倍数，给能核实的输入和解释。

另做「剔除可辨扩张资本开支」的现金对照。用披露或同口径估算把现金资本开支拆成维持与扩张，按可辨扩张部分调整 FCFF，写明两端假设及依据，未辨认支出仍留在现金扣减中。用同口径 EV/正常化经营现金或估计期限比较 DCF。资本开支是现金流项目，EBIT 与 EPS 不直接加回资本开支。需要调整正常化盈利时，仅调整有证据可归属的折旧、费用或非经常项目，保留税务、租赁和股数一致。并列披露全投入现金口径，避免把剔除扩张的现金当成既保留增长又可分配的现金。

## 跨期资本桥

当本轮估值涉及从企业价值到普通股价值的资本桥，在估值底稿或附注列出资产负债表余额日、在外普通股数日、行情时点及其时区，并注明证据截止。日期不一致时，分别查阅余额日和在外股数日之后至行情时点的重大回购、分红、融资、并购和股份发行，只使用截止时点前已公开的信息。

逐项记录事件期间、原始披露及定位、币种与单位、金额口径，以及现金与债务、在外股数和经营现金预测中分别是否已计入。已计入的影响只保留一次。股数日覆盖回购窗口时沿用披露股数，剩余回购授权记为额度。若现金或股数无法完整对账，保留有依据的基准并写明缺口。对明确未计入且可以量化的单项现金影响，用有符号金额除以对应在外普通股数，单列条件性每股增量，注明是已结算现金还是披露金额代理。标明各适用估值方法沿用的桥。若没有发现范围内的事项，登记已查来源及覆盖日期。

已保存申报或公告的 UTF-8 文本时，可先生成[带定位的期后事项草稿](capital-bridge-draft.md)。复核事项覆盖、时点、结算口径和入模位置后，再准备估值输入。

## 入口与产物

在本轮研究目录准备 `valuation-methods-input.json`，用 Python 3.9+ 标准库运行。查看输出，并保存模型输入、结果和适用口径。对旧研究另起一轮时，复用原始资料并复核其当轮适用性。

```sh
python3 <skill>/scripts/valuation_methods.py --run <run>
```

输出为 `valuation-methods.json`。内置[计算器](../scripts/valuation_methods.py)校验输入并以十进制计算，数值结果存为字符串以保留精度。研究者须核对事实、会计口径、比较基础和研究假设，详见[证据表](evidence-ledger.md)（历史契约见[旧版交付验收](legacy/delivery-acceptance.md)）。

一键复算时，三情景齐备则写入报价币种口径的赔率，同时将可选的一致预期快照加入离线图表。字段与缺数规则见[买方估值数据口径](buy-side-data.md)。

只有旧版估值清单的研究目录，沿原清单重算已声明的数值检查，并校对模型所用事实与证据表。旧模型结果保留原文件。含可选预期差快照时，在图表中加入对应表格。

## 输入结构

新估值顶层使用 `schema_version: 2`、与本轮一致的 `run_id` 和 `as_of`（YYYY-MM-DD）、`currency`、`amount_unit`，以及下列五个键组成的 `methods`。旧目录中的 `run.json` 没有 `run_id` 时填目录名称。有 `evidence_cutoff` 时与 `run.json` 原值一致。金额与股数按同一数量级输入，例如金额使用百万美元时，股数使用百万股。同行企业价值和前瞻经营指标使用各自币种，金额数量级与主体一致。P/E 同行股价和 EPS 使用同一币种的每股数值。百分比用小数表示，例如 `"0.10"` 代表 10%。已完成的版本 1 估值按原契约读取。

| `methods` 键 | 计算 |
| --- | --- |
| `fcff_dcf` | 逐年 FCFF 预测、DCF 折现与普通股每股价值 |
| `owner_earnings_epv` | 正常化经营所有者收益与零增长 EPV |
| `sotp` | 分部企业价值合计与普通股资本桥 |
| `forward_comps` | 同口径前瞻 EV/EBIT、EV/FCFF 与可选金融 P/B |
| `forward_pe` | 正常化前瞻稀释 EPS 与同行 P/E |
| `capex_dual_engine`（可选，`capex` 原型） | 主业核心 EBIT、显式期净再投资与扣除永续期新增常态维护 CapEx 后的双引擎估值 |
| `residual_income_roe`（可选，`roe` 原型） | 期初每股净资产一次性坏账扣减加显式期、永续期股权剩余收益（$\text{ROE} - k_e$）与隐含 P/B |
| `cycle_transition_epv`（可选，`epv` 原型） | 本轮高景气过渡期现金流加跨周期常态所有者收益零增长 EPV |

版本 2 可在顶层加 `archetype`、`quote_currency`、`fx`、`balance_date`、`valuation_as_of` 与 `stub_period_fcf`。交付门禁要求所选原型的主方法状态为 `computed`，映射为 `fcff → fcff_dcf`、`capex → capex_dual_engine`、`roe → residual_income_roe`、`epv → cycle_transition_epv`。

### 币种统一与单一真相源重算

- **统一币种 Schema**：只要输入包含 `quote_currency`、`archetype`、`fx`、`balance_date`/`valuation_as_of`/`stub_period_fcf` 或原型专属方法（以保持无新字段的历史归档回放逐字节一致），`valuation-methods.json` 中所有已计算方法（含 `fcff_dcf`、`owner_earnings_epv`、`sotp`、`forward_pe`、`capex_dual_engine`、`residual_income_roe`、`cycle_transition_epv` 与 `forward_comps` 各指标卡）的 `values` 均统一输出：
  - `per_share_report_ccy`：财报币种每股价值（如 CNY）；
  - `per_share_quote_ccy`：报价币种每股价值（按 `fx = 财报币种 / 报价币种` 换算，如 HKD；缺少可用 `fx` 时为 `null` 并在顶层 `warnings` 提示）；
  - `per_share_currency`：标明保留兼容字段 `per_share` 所属的币种。新生成报告与对照脚本统一优先读取 `per_share_quote_ccy`。
- **一键重算入口**：使用 `python3 <skill>/scripts/recompute_all.py --run <研究目录>` 自动识别目录内的 `valuation-spec.json` 或 `valuation-archetypes-input.json` 及 `valuation-methods-input.json`，按序重跑 `valuation_archetypes.py`、`valuation_methods.py`，并以当前插件版求值器重绘 `charts.html`（同时用嵌入式 JS 对全部预设做回代校验，误差上限 `<= 1e-6`），最后在标准输出汇总三情景、一/二档线、Y1/Y5 双锚点与全部 `warnings`。

`capex_dual_engine`、`residual_income_roe` 和 `cycle_transition_epv` 可共用总额资本桥。固定净额沿用 `capital_bridge`（面板 `fixedBridge`），可另传 `cash_exposure`（面板 `cashExposure`）、`liquid_credit`（0 至 1，默认 1）和 `fx`（默认 1）。净桥等于固定净额加现金暴露额乘计入比例。按同数量级的 `shares`（面板 `equityUnits`）把总额换成每股。最后除以 `fx`，即 `fx = 财报币种 / 报价币种`。例如美元财报、港元报价的汇丰 `fx = 0.12853`。跨币种时在版本 2 顶层填 `quote_currency`，用它核对以报价币种输入的每股重置成本，并输出这三种方法的每股报价币种。`reproduction_value_per_share` 已按报价币种传入。

- `capex_dual_engine` 接受 `core_ebit`、`ebit_mode`（面板 `ebitMode`，默认 `y1_only`）、`maint_start_year`（`maintStartYear`，默认首个永续年）、`extra_capex`、`expansion_roic`（`expansionRoic`，默认 0）和 `expansion_lag`（`expansionLag`，默认 1）。结构性平移可用行标记 `adjustable_ebit`（`adjustableEbit`）指定适用年份，`adjustable_capex`（`adjustableCapex`）指定追加扩建年份。维护开支若已进入显式期，下一年按 `maint_capex × (1 + g)` 计入终值。只从永续期开始时，首年扣输入的维护额。扩建若在显式期后投产，模型采用有扩建回报的首个永续年常态现金流。
- `residual_income_roe` 使用期初 `book_value_per_share`（面板 `bvps`）和每股剩余收益。`roe` 为显式期，`terminal_roe`（`terminalRoe`）为永续期，省略时取显式期 ROE。`payout_ratio`（`payoutRatio`）为现金分红加净回购，范围 0 至 1.5，且显式期账面价值增长因子须为正。省略时按 `g` 推进账面价值。`dilution_factor`（`dilutionFactor`）在汇兑前乘每股权益价值，范围大于 0 且不超过 1。使用 `capital_bridge_per_share`（`bridgePerShare`）时只传每股口径资本桥。
- `cycle_transition_epv` 的 `terminal_growth`（面板 `g`）为零。`cycle_mode`（`cycleMode`）取 `peak_to_mid` 或 `trough_to_mid`，`cycle_extra_capex` 可为负。`cycle_nwc`（`cycleNwc`）默认等于 `normal_nwc`。可填 `wacc_basis`（`waccBasis`）为 `real` 或 `nominal`，后者触发零增长提示。填写 `reproduction_value_per_share`（`reproductionValuePerShare`）时输出 `epv_to_reproduction`。常态所有者收益须为正。
- `fcff`、`capex` 与 `epv` 的面板可设 `taxLossRefund: false`，亏损 EBIT 直接进入 NOPAT。双引擎与周期过渡主模型使用 `tax_loss_refund: false`。缺省时沿用按税率计算的旧模型。
- `fcff` 的离线面板支持 `marginMode`：`flat`（默认，保持既有行为，仅直接覆盖标记或末年稳态利润率）或 `parallel_shift`（读取基准稳态锚点 `model.margin` 或末年基准 `forecast[last].margin`，按 `delta = controls.margin - baseSteadyMargin` 对 `adjustableMargin !== false` 的预测年份执行坡道平行移动，`reverse_solve` 对 `margin` 同步适用，Python 与 JS 两侧求值误差 `< 1e-9`）。可用 `rev_scale` 调整显式期营收，`adjustableRevenue` 指定适用行，无行标记时调整全部年份；`scaleReinvestmentWithRev` 为真时同比缩放这些年份的净再投资，默认关闭。永续期 FCFF 须为正。反推先按已知模型约束解析裁剪输入边界，再在裁剪区间内从 32 点起按需分层加密探测（最多 125 / 497 个不重复点），并细化非法与合法的过渡边界。解析裁剪后无可行区间、采样未命中（提示缩小范围重试）、没有可回代价格或上下界对应同一估值时，工具分别说明原因。
- **反推双锚点（`implied_anchors`）与四项体检告警（Model Sanity Warnings）**：
  - `reverse_solve` 与 `reverse_valuation` 在反解收敛后自动附带 `implied_anchors`：`capex` 输出 `y1_ebit`、`y5_ebit` 及相对基期的变化说明；`fcff` 输出 `y1_margin`、`y5_margin`、`y1_revenue` 与 `y5_revenue`。
  - 四项模型体检告警不阻断计算，自动写入返回 `warnings`、`charts.html` 明细与 `valuation-methods.json`：
    1. **显式期增量 ROIC 异常**：`fcff` 与 `capex` 中若 `NOPAT_last > NOPAT_1` 且 `sum(net_reinvestment) > 0`，计算 `(NOPAT_last - NOPAT_1) / sum(net_reinvestment)`，超过 `model.sanityRoicCap`（默认 `0.50`）即告警；
    2. **终值占比过高**：`terminal_pv / (explicit_pv + fade_pv + terminal_pv) > 0.75` 时告警；
    3. **SOTP 分部负价值**：`valuation_methods.py` 中任意独立分部 `enterprise_value < 0` 时写入 `methods.sotp.warnings`；
    4. **跨期现金空窗**：存在 ISO 日期 `balance_date` 与 `valuation_as_of` 且间隔 `> 90 天`、又未提供 `stub_period_fcf` 时告警。

### 原型终值封顶与再投资过渡（`fcff` / `capex`）

原型引擎与离线面板的 `model.fadeYears` 可设 0–20 的非负整数，省略或 `null` 均为 0。默认仍严格使用 `min(末年现金流 × (1 + g), 次年 NOPAT × (1 − g / roic))`，不改变既有黄金估值。`capex` 先比较不含额外维护开支的现金流，再单独扣维护，避免重复扣减。

输出 `terminal_cap_triggered` 表示**实际采用封顶**；触发时 `warnings` 中文说明末年净再投资率、理论稳态再投资率及隐含永续 ROIC，提示核实投入是否永久存在，或考虑过渡期。`implied_terminal_roic` 未封顶时等于输入 `roic`；封顶时由 `g / (1 − fcff_N / nopat_N)` 反推，`g = 0` 或分母／NOPAT 非正时为 `null`。`capex` 的 `fcff_N` 为扣额外维护前口径，并沿用已有扩建投产后的常态末年基数。

可选过渡仅在末年 NOPAT 为正且实际净再投资率高于 `g / roic` 时启用。设显式期为 N 年、过渡 F 年，第 k 年 NOPAT 按 `(1 + g)^k` 增长，再投资率为 `r_end + (g / roic − r_end) × k / (F + 1)`。逐年折现后计入 `fade_pv`，第 `N + F + 1` 年才进入理论稳态，终值折现 N + F 年。没有超额再投资时直接沿用次年理论稳态，不插入过渡或人为提高现金流。过渡用于有证据的投入强度回落，不应拿来抹掉永久维护支出。

- `fade_years` 返回配置年数；`fade_forecast` 逐年列出 `year`（N + k）、`nopat`、`net_reinvestment_rate`、`fcff_ex_maint`、`maint_capex`、`fcff` 和 `pv`。未实际启用时明细为空、`fade_pv = 0`，不推迟终值。
- `theoretical_terminal_fcff` 与 `base_terminal_fcff` 均为**实际永续首年、扣额外维护前**的理论／采用值；`terminal_maint` 单列该年维护额，`terminal_fcff = base_terminal_fcff − terminal_maint` 为净现金流。`fcff` 的额外维护额为零。有过渡时不再施加末年永久封顶，因此封顶标记为假、隐含 ROIC 回归输入值。
- `capex` 若维护已在显式期开始，第 k 个过渡年扣 `maint_capex × (1 + g)^k`，永续首年扣 `(1 + g)^(F + 1)` 倍；若从显式期后首年开始，对应指数为 k − 1 与 F。显式期已扣维护不会在末年净再投资率中重复计算。
- 总股权价值为显式期现值 + `fade_pv` + 终值现值 + 资本桥；永续净现金流仍须为正。正过渡期下反推保留参数约束裁剪，跳过不再适用的末年线性现金流裁剪，交由分层采样探测；价差归因沿用同一正算口径。此参数属于原型 `model`，不是独立五法 `fcff_dcf.terminal.fcff_cap` 的替代字段。

此外，四类原型的反向估值求解（`reverse_solve`）、投资人视角批量求值与多因素 Shapley 价差归因（`attribute_spread`）统一使用 `python3 <skill>/scripts/valuation_archetypes.py --input <spec.json> --output <investor-views.json>`，其十进制计算公式与 [assumption_panel.py](../scripts/assumption_panel.py) 的四套内置前端求值器（`assumption_panel_fcff.js`、`assumption_panel_capex.js`、`assumption_panel_roe.js`、`assumption_panel_epv.js`）严格逐项对齐。若中间混合条件越界，价差归因返回 `feasible_permutations_fallback`、非法组合数及合法排列数。没有合法单因素顺序时，合并列示需同时变动的因素贡献。

每种方法填 `status`。可计算填 `ready` 和证据表中的 `evidence_ids`，输出状态为 `computed`。资料不足填 `insufficient_evidence`、具体 `reason` 和 `attempted_sources`。结构性不适用填 `not_applicable`、`reason` 和 `evidence_ids`，至少有一条事实已核验。带小数的输入可用十进制字符串，币种用三字母大写代码，金额单位使用 `units`、`thousands`、`millions` 或 `billions`。有来源支持的真零值应明示其依据。按实际研究语言写原因和来源说明。

在方法项内添加 `input_claims`，对所用每个数值输入登记相对于方法项的 JSON Pointer 和事实或假设的 ID，例如 `"/forecast/0/nopat": "fcff.y1.nopat"`、`"/maintenance_capex": "owner_cash.maintenance_capex"` 或 `"/peers/0/forward_eps": "pe.peer.a.forward_eps"`。值应与证据表中按照输入单位登记的数值完全一致。事实须列为必核且已核验，假设须有理由。方法下使用的证据 ID 一并交复核。对于已核验事实，金额单位与模型数量级对应，例如 `million` 或 `millions`，主体及分部现金和价值用主体币种，同行使用各自币种。股数币种填 `N/A`，例如单位填 `million shares`。WACC、永续增长及终期增量 ROIC 的币种填 `N/A`，单位用 `ratio`、`fraction` 或 `decimal`，数值采用小数。P/E 同行股价和 EPS 的单位用 `per share`。

## 逐年 FCFF 预测与 DCF

提交按第一年至最后一年排序的 `forecast`。每年填写 `nopat` 和有符号的 `net_reinvestment`。净再投资由资本开支减折旧摊销、加营运资金变化及其他有依据的经济再投资调整构成，财务底稿拆列各项并勾稽租赁、设备更新及股权激励。各年 FCFF 等于 NOPAT 减净再投资。以 `wacc` 对各年 FCFF 作年末折现。

`terminal` 包含 `next_year_nopat`、`growth` 和 `incremental_roic`。稳态 FCFF 为次年 NOPAT ×（1 − 增长率 / 增量 ROIC）。采用现金兑现上限时，登记有依据的 `fcff_cap`，取稳态 FCFF 与上限的较低值。以 WACC 与永续增速的差额资本化，折回估值日。企业价值为显式期现值加终值现值，加 `non_operating_assets`、减 `non_equity_claims`，以正数 `shares` 得到每股价值。

此复算适用于固定 WACC、逐年年末折现和正终期 NOPAT，要求 0 ≤ 永续增速 < WACC、正增量 ROIC 且不低于增速。主模型采用其他折现时点、期间或适用的现金流口径时，按原结构复算并解释不同。研究时先按[写作标准](report-writing.md#二估值分析)区分四类经济原型：稳态现金牛（`fcff`）直接用五期 FCFF 与剩余现金折扣；重投入双引擎（`capex`）拆分主业核心 EBIT 与显式期／永续期常态维护资本开支；银行与保险等金融企业（`roe`）因负债属于经营投入而不适用 FCFF/WACC，以证据解释并改用期初净资产坏账扣减加剩余收益（ROE 对比股权成本 $k_e$）估值；强周期与产能驱动企业（`epv`）不将景气顶点或底部线性外推至永续，以近期景气过渡期现金流加跨周期正常化所有者收益（零增长 EPV）估值。

## 正常化所有者收益与 EPV

提交 `normalized_nopat`（正常化税后营业利润）、`depreciation_amortization`、`maintenance_capex`、`maintenance_lease_cost`、`maintenance_nwc_investment`、`sbc_adjustment`、`wacc`、`capital_bridge` 和 `shares`。正常化经营现金等于 NOPAT 加折旧摊销，扣除维持投入、租赁、营运资金与未反映的股权激励经济成本。勾稽已经进入 NOPAT 或其他现金项的成本。若正常化 NOPAT 已反映全部持续股权激励经济成本，可用有依据的 `sbc_adjustment: 0`。按业务规模大致维持的条件估算设备更新和必要营运资金。用正现金流除以 WACC，接资本桥并除正股数。资本桥是对经营价值的有符号净调整。

维护与扩张难区分、现金流为负或商业模式正在重构时，说明可辨认的维护投入范围或适用边界。零增长假设用来估现有经营现金的价值。范围随维护投入及其他假设变化。

## 分部估值

提交 `expected_segment_ids`、`segments`、`unallocated_cost_pv`、`capital_bridge` 和 `shares`。每个分部项含 `id`、`enterprise_value`、`valuation_basis` 及 `evidence_ids`。以公司的分部披露和经济活动确定全组范围，至少含两个经济上可区分的经营部分。每个主要业务和必要后续投入只计算一次。用适用的分部 DCF、倍数或交易资料得出分部企业价值，记录可复算的来源。合计后扣尚未计入的共享费用现值，加资本桥并除股数。集团债务、现金、少数权益及非经营投资各处理一次。

共享研发、基础设施或资本开支无法可靠切分时，写明哪部分无法独立定价。Waymo 等业务可按商业化情景估算增量价值，结合融资条款、经济权益和后续注资，勾稽集团已经负担的现金消耗。

## 同口径前瞻可比

提交 `target_id`、`capital_bridge`、`shares` 和 `metrics`。常规指标卡为 `ev_ebit`、`ev_fcff`，各自填写状态。金融企业可添加 `pb` 或单用 `pb`。至少一项可计算时，将该方法标为 `ready`。可计算的指标卡另填 `evidence_ids`、`market_as_of`、`forecast_start`、`forecast_end`、`basis`、`target_metric` 与 `peers`。每个同行包含 `id`、`market_as_of`、`forecast_start`、`forecast_end`、`basis`、`currency`、`enterprise_value`、`forward_metric` 及 `evidence_ids`。

用同一行情观察日及同一前瞻期间对齐企业价值与预测分母；前瞻期间结束日晚于行情日。两个指标均出结果时采用同一行情观察日。说明会计口径和预测性质，区分公司指引、市场共识与本轮预测。核对租赁与非经营资产，在可行时用多个有经济可比性的同行。以同行 EV／前瞻指标的中位数乘本公司同口径指标，接资本桥并除股数。披露样本、范围和主要差异。EPS、TTM 与前瞻 EBIT／FCFF 分开。只有一个真实可比时披露单一标杆的局限。

P/B 指标卡用 `book_value_per_share` 填主体账面价值。同行沿用同日、同期间及同口径约束，在各自币种填写 `price` 和 `book_value_per_share`，可另给 `roe` 解释资本收益差异。用同行股价除以每股净资产的中位倍数乘主体每股净资产，直接得到股权每股价值。同行金额单位为 `per share`，ROE 为小数比率。

## 正常化前瞻 P/E

主体提交 `target_id`、`market_as_of`、`forecast_start`、`forecast_end`、`basis`、`normalized_net_income_to_common`、`diluted_shares` 和 `peers`。每个同行提交 `id`、一致的行情日、预测期间和口径、`currency`、`price`、`forward_eps` 和 `evidence_ids`。采用稳定的发行人标识，同一发行人只取一个可比报价。股价和 EPS 对照同一股类、稀释口径与 ADR 换算比例。

用前瞻的正常化税后归属普通股净利润除以稀释股数得到主体 EPS。说明剔除的一次性损益和保留的持续成本，标明盈利数字源于公司指引、市场共识或本轮模型。将每家同行的股价除以前瞻 EPS，取中位倍数乘主体 EPS 得到每股价值，并列最小与最大倍数对应的结果。股权价值口径直接得出每股价值。盈利和股数须为正，缺乏可比较的正 EPS 时按实际证据记录缺口或不适用。只有一个可比时说明其局限。

估值章节解释每种方法回答什么、本轮采用哪种及原因。共用同一组现金或预测时，说明哪些结论随同一假设一起变化。以业务证据和口径匹配度选择主要判断。
