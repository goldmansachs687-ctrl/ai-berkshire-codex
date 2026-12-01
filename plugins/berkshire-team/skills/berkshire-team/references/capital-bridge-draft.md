# 期后资本事项草稿

先按[跨期资本桥](valuation-methods.md#跨期资本桥)锁定三个时点和证据截止。保存 UTF-8 的原始 `.htm`、`.html` 或保留表头、行和段落的 `.txt`。以下字段放在研究目录的 `capital-bridge-sources.json`。日期和网址仅为示例。

```json
{
  "balance_sheet_date": "2026-09-30",
  "share_count_date": "2026-10-26",
  "quote_at": "2026-11-09T16:00:00-05:00",
  "evidence_cutoff": "2026-11-10T23:59:59+08:00",
  "filings": [{
    "file": "filing-excerpt.txt",
    "source": "https://example.com/filing",
    "currency": "USD",
    "public_by": "2026-10-30T00:00:00-04:00",
    "availability_locator": "Issuer publication date, with next local midnight as a conservative upper bound"
  }]
}
```

```sh
python3 <skill>/scripts/capital_bridge_draft.py --run <run>
```

结果为 `DRAFT`，所有候选均需复核。完整识别的已完成融资按当次发行和同一币种逐档汇总面额，现金净所得、转换条款和结算日期另查原文。核定的每股股息记录金额和应付日。可明确定位的回购现金金额保留原单位来源，千单位折为百万。回购表有可定位的期间、股数和每股均价时，按股数乘均价给估算，核对实际现金时须查现金流与结算。授权余额和未解析行单独列出。

申报默认币种为 USD、HKD、CNY 或 EUR。`$` 仅在 USD 语境采用。其他币种按原文明示的代码、符号或可核对的表格币种识别。各币种保留原值，按资金、股数和预测的实际口径完成对账后再入模。输出保留原链接、本地指纹及原文行号，HTML 同时给列号以定位长行。
