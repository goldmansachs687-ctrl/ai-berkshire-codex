# 争点条件与后续复盘

财务角色沿同一模型分别复算双方参数。负责人在 `debate-ruling.md` 交代哪些事实已经核实、哪些分歧仍在，以及未来一至两季什么披露有辨别力。经营模型的共同参照期和各方原答的实际期限分别保留。若将有数的一方映射到不同估值期间，须为该方登记 `period_mapping`，说明适用年份、到期如何处理及哪些属于分析者外推。用 `challenges.json` 的 `verdict: "parallel"`、`side_inputs` 登记各自代表端，给出区间、期间和计算入口。若缺少足以量化某条路径的披露，保留原辩手的缺口及可用的条件边界，另列研究者明确命名的压力测试。

## 登记原条件

估值完成后，为每个有重大估值影响的分歧登记未来一至两季的证伪条件。有可比较指标时按以下结构登记。若公司从未披露该指标，注明下一期能查的替代指标、它的解释限度和继续待核条件。以下数字和日期仅为演示。脚本读取原问答、两方各自的输入和研究截止日，分别冻结条件达成、未达成及披露不足时的处理。未使用旧版 delivery.json 的研究从 challenges.json 读取。旧档案继续按旧版采用值读取。旧档案中仅有文字条件时，只有在清楚标明本次补充、另存研究副本后，才将它登记为结构化测试。

```sh
python3 <skill>/scripts/research_run.py debate-conditions --run <run> --input <conditions-input.json>
```

```json
[
  {
    "dispute_id": "capital_efficiency",
    "parameter": "efficiency",
    "period": "Y4–Y12",
    "metric_kind": "operating",
    "metric": "incremental_sales_to_net_operating_capital",
    "unit": "USD/USD",
    "measurement_basis": "Matched operating cohorts, including leases, working capital and replacement investment",
    "observation_period": "FY2027",
    "period_end": "2027-12-31",
    "deadline": "2028-03-01",
    "operator": ">=",
    "threshold": "1.2",
    "if_met": "Revisit middle-period capital efficiency after reconciling leases, working capital and replacement needs.",
    "if_not_met": "Revisit the bull case if mature cohorts still require more capital per dollar of sales.",
    "if_missing": "Retain both views until an equivalent cohort is disclosed.",
    "evidence": {"source": "debate-ruling.md", "locator": "Capital efficiency"}
  }
]
```

## 公司或财报更新

本次开始时，使用新研究目录或财报专项底稿目录（含同发行人的 `run.json`）执行第一条命令。 `--history` 传该公司的原研究归档目录。两次研究都具备已核实的 SEC 发行人编号时，用 `init --cik <CIK>` 登记；其他情况要求发行人名称和至少一个股票代码一致。查看原始条件和此前的复盘记录，按冻结的指标、单位和观察期间，从新财报或公告取证。完成后用第二条命令保存本次结果。完整研究的报告或财报专项应交代重大状态与假设影响。

新协议可接续已交付的研究，旧协议继续按当时的归档状态读取。若脚本没有读到本次或上一轮已写在正文、裁决或底稿中的条件，直接读取原研究目录，核对时点、指标和证据后沿用。

```sh
python3 <skill>/scripts/research_run.py debate-revisit --run <current-run> --history <company-archive>
python3 <skill>/scripts/research_run.py debate-revisit --run <current-run> --history <company-archive> --observations <observations.json>
```

观测数组每行写 `condition_id`、`value`、`assumption_impact`。有数值时，加原 `metric`、`unit`、`measurement_basis`、`observation_period`。填写 `evidence`（source、locator，可选 local_file）、`available_at`、`availability_basis`、`availability_locator`，资料须在原截止日后、本次截止时已公开。条件可提前由已结束期间的合格资料验证。缺数填 `null`。验证期限到达时，同时给 `reason` 和实际检查过的披露及公开时间依据。结果分别为 `met`、`not_met`、`not_due`、`insufficient_disclosure`。按原经营指标核对，股价和收益率不能代替经营观测。原条件保存在 `debate-conditions.json`，本次结果写入 `debate-revisit.json`，相同截止时点重复提交相同记录可安全续跑。

## 近期披露复查

公司或财报更新时，把已有脚本支持的数值条件与正文里的近期条件一并读回。找同一发行人、范围适用的上一份已交付报告，核对时点和原模型。用负责本次相关条件的完整研报或专项。优先读取已指定的下一项披露及原安全边际判断，旧稿可从估值节或多空裁决引用原文；若原文只给方向，沿用方向并标注旧稿没有量化阈值。上一轮已明确保留且本次仍相关的未决条件继续追踪。没有可核旧条件时，按本轮通常取证。

在当轮已有财务底稿为最有影响的条件留一行，必要时同版正文用一句话交代结果。记录以下四点。

| 上次条件 | 本次证据 | 对原判断的影响 | 这次怎么处理 |
| --- | --- | --- | --- |
| 旧稿时点、原句及定位、同口径窗口。 | 用原口径比较，记录披露、公开时间、期间、来源定位。区分本期新公开、旧披露本轮补查、报价变化。缺数据写已经检查的文件和未取得的口径。 | 支持、削弱、未决或尚未到期。多指标条件只裁定证据实际覆盖的部分。 | 标明具体假设及为何更新或保留。若只有报价变化，更新价格比较。较早已公开的证据也可能纠正模型，但要说明何时已公开、之前为何遗漏。 |

沿用 `debate-revisit` 的既有数值语义。只问财报时，说明对原假设的影响和建议复算项，按请求范围交付。需要更新估值时按原模型复算受影响的输入，保留本轮和原稿的定位。历史档案和原条件保留。
