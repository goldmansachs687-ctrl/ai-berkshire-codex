# 统一证据表

`evidence.json`是关键字段的明确覆盖表；Markdown抽检只查额外抄录错误。主代理单写此文件。适用字段包括价格/时间、股份类型与股本、汇率方向/时间、期间收入及各利润口径、OCF、现金与确认capex、SBC、现金债务、重要合同承诺，以及决策敏感的其他事实。没有估值的研究可移除无关价格字段，但须在scope_notes说明；不能因取不到数而删除。

格式示例仅为虚构结构，不是腾讯或任何公司的事实：

```json
{
  "schema_version": 1,
  "required_claims": ["revenue"],
  "scope_notes": "限定核验年度收入；该示例不包含估值",
  "claims": [{
    "id": "revenue", "kind": "fact", "label": "年度收入",
    "metric": "consolidated_revenue", "reported_value": 100,
    "unit": "million", "currency": "CNY", "period": "FY20XX", "basis": "IFRS",
    "observations": [{
      "value": 100, "metric": "consolidated_revenue", "unit": "million",
      "currency": "CNY", "period": "FY20XX", "basis": "IFRS",
      "source": "实际原始公告URL或本地文件", "locator": "第X页，具体行项目",
      "accessed_at": "实际读取日期", "origin_group": "同一发行人-同一期公告"
    }]
  }]
}
```

每项事实或派生值的 `observations` 最多填两条规范化核验记录。更多来源保存到 `sources.md`。原始单位不同须保存原值、转换公式；最终 observation 的 metric/unit/currency/period/basis 必须一致才比较。`kind=derived` 的 observation 另需 `calculation` 说明原数到结果，程序不执行字符串公式。非货币字段用 `currency="N/A"`。

可选字段 `tolerance_pct` 以百分数填写，省略时为 1，合法范围为 0 至 5（含端点）。例如 `0.5` 表示 0.5%。采用自定义容差时按[核验规范](data-quality.md)记录口径或舍入依据。

使用两个平台时记录底层origin_group。新闻稿、财报、镜像及转引同一披露不独立；原始单源可验证抄录，但不能声称独立双核。只有确实需要独立来源的事实才设require_independent_sources=true；无法确认血缘不伪填不同组。可设置require_second_source=true要求两条展示路径，二者并非同一要求。

source填原文件地址，页码或锚点放locator。仅片段和UTM参数不同的同一地址不能充当第二来源；保存原始文件时可填可选source_sha256，两个相同的原文件指纹不能算独立。不同网址和分组仍需人工追溯底层披露。

模型假设设kind="assumption"并写rationale，不以伪造的观察值“验证”。假设不能替代required_claims里的历史事实。未知原数保留null并记录缺口，不能填0。

工具返回：PASS仅证明声明字段的数值与已提交证据、元数据一致；FAIL代表实质数值差异/无效输入；INCOMPLETE代表缺字段、缺来源或口径尚未统一。程序不联网、不鉴定URL真假，也不能检测代理虚报阅读，研究者仍需回到原文核对主要结论所用的数字和口径。

## 历史时点核验

历史复盘的数值观察登记 `available_at`、`availability_basis` 与 `availability_locator`。时间使用含秒与明确时区的 ISO 8601 格式。定位指向能核对时间和所引用版本的原始记录。派生值以最晚公开的实质输入为准，并记录各输入的依据。

| `availability_basis` | 记录含义 | 截止时间判定 |
| --- | --- | --- |
| `public_release` | 原始公开渠道所载的精确发布时间 | 晚于截止时间判 FAIL |
| `public_capture` | 当时确实捕获到该版本的时间 | 捕获晚于截止时间判 INCOMPLETE |
| `public_release_by` | 有证据支持的最迟公开时间 | 上界晚于截止时间判 INCOMPLETE |
| `sec_acceptance` | SEC 申报索引的接收时间 | 晚于截止时间判 FAIL；其余时间需要另找公开证据 |

SEC 接收时钟与网站公开时钟分开。只有可信的公开日期时，可用该发布渠道当地次日零点作为保守上界，并在定位说明日期、时区和来源。既有带精确截止时间的证据表需要补齐依据和定位。 [SEC 时间字段说明](https://www.sec.gov/about/webmaster-frequently-asked-questions)

例如，截止时间是纽约时间 16:00。原始公告标明 16:05 发布，使用 `public_release`，判 `FAIL`。若只存有 16:05 抓取的公开快照，使用 `public_capture`，判 `INCOMPLETE`。若存档能证明该版本最迟在 15:50 已公开，使用 `public_release_by`，公开时点这一项可通过。只有 15:55 的 SEC 接收记录时，使用 `sec_acceptance` 并另找公开证据，单凭接收记录判 `INCOMPLETE`。若该版本 16:05 才被接收，则判 `FAIL`。

历史复盘立项可给 `research_run.py init` 传 `--evidence-cutoff 2026-07-31T12:00:00+08:00`，同时写入运行状态和证据表。该时点在其注明的时区内须与 `--date` 同日。验收和辩论预检要求证据表匹配同一瞬间。已登记的截止时点变化后须重新复核。

旧版运行若只在证据表登记了精确截止时间，该时点在其注明时区内须与运行日期同日。两份快照都有精确截止时点时，按实际时间顺序比较。同一天一份有精确时间而另一份只有日期时，须补齐精确时点后再比较。

## 比较两份证据表

```bash
python3 <skill>/scripts/compare_research_evidence.py --before <旧研究目录> --after <新研究目录>
```

两个目录均需 `run.json` 和 `evidence.json`，证券标识一致。按稳定声明 ID 对齐，只有指标、单位、币种、期间与口径一致且两边通过核验，才给出事实数值差。来源和报告值变化、容差内的来源登记值变化、模型假设数值或理由变化均有记录。股票代码相同时，比较器也核对两边已有的 CIK 或公司名。新旧声明使用不同 ID 时会显示新增与删除。结合原文解释重分类、舍入和来源差异。措辞、定性判断与论文结论由研究者阅读原报告后评估。

同一来源、定位与数值只新增或移除文件摘要时，标为 `source_metadata_changed`。两边都保存了摘要且摘要不同，仍标为 `source_changed`。
