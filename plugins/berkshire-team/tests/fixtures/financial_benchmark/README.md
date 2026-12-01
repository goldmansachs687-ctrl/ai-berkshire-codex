# 冻结真实财报基准 / Frozen financial filing benchmark

借鉴 [FinanceBench](https://github.com/patronus-ai/financebench) 的问题、金标答案、原始证据与定位分离设计，自建15题。没有复制其数据集，也不衡量通用财务问答或模型投资判断准确率。每次正常 unittest discover 自动执行25项：15个独立金标题，10个完整性、元数据及拒绝错误检查；没有跳过分支。

Inspired by FinanceBench's separation of questions, gold answers, source evidence and locators. These 15 locally annotated cases are not copied from its dataset and are not a general financial QA or investment-performance score. Standard unittest discovery runs 25 tests (15 gold cases and 10 integrity/metadata/rejection checks), with no dependency skips.

`cases.json` 保存独立核定答案、源操作数、原标签、USD/percent、精确期间、现金流符号口径、XBRL维度、accession及公式。XML/HTML/TXT保存源文件选段（保留原数字、标签、context、单位和同表干扰列）；HTML外壳和节标题选段是测试装配。`source-headers.json` 是可得原SGML的SEC头；`source-anchors.json` 按 document+fact_id 绑定原始章节/表题；`filing-provenance.json` 列出公开申报、期间和原件指纹。SHA-256闭合固定选段，不宣称门禁已自行核验源真实性。

Gold answers and source operands are separate. Original excerpt values, contexts, scales, labels and distractor columns are preserved. Source headers, original section headings, filing accessions and excerpt hashes make provenance inspectable. Hashes establish fixed inputs; they do not turn the delivery gate into a source-authenticity verifier.

| 公司 / Company | 金标 / Gold answer | 期间与口径 / Period and basis |
|---|---:|---|
| Apple | 12,912,000,000 USD | 2026-09-26 operating lease liability, present value |
| Apple | 1,456,000,000 USD | 2026-09-26 finance lease liability, present value |
| Apple | 1,980,000,000 USD | FY2027 operating lease payments, undiscounted bucket as of 2026-09-26 |
| Apple | 3,943,000,000 USD | FY2026 Q4 dividends and equivalents paid: 15,721m FY − 11,778m 9M |
| Apple | 7,500,000,000 USD | 2026-11-09 issued notes face value, seven tranches; **8-K** subsequent event |
| Alphabet | 20,640,000,000 USD | Q3 R&D expense |
| Alphabet | 131,953,000,000 USD | 9M cash purchases of PP&E, positive payment magnitude |
| Alphabet | 51,355,000,000 USD | Q3 cash CapEx: 131,953m 9M − 80,598m 6M |
| Alphabet | 23,338,000,000 USD | 9M SBC |
| Alphabet | 39,157,000,000 USD | Q3 Google Services operating income, Note 15 |
| Alphabet | 11,121,000,000 USD | Q3 Google Cloud operating income, Note 15 |
| Mastercard | 4,058,000,000 USD | Q3 value-added services and solutions net revenue, Note 3 |
| Mastercard | 11,334,000,000 USD | 9M value-added services and solutions net revenue, Note 3 |
| Mastercard | 6,369,000,000 USD | Q3 rebates and incentives reducing network revenue, not cash paid |
| Mastercard | 52.558178 percent | Q3: 100 × 6,369 / (5,749 + 6,369), ROUND_HALF_UP to 6 decimal places |

苹果第四季股息为财年与前九个月现金支出的差额。万事达卡返利率使用第三季经营数据。

Apple fiscal fourth-quarter dividends use full-year cash payments less the first nine months. The Mastercard rate uses the third-quarter revenue and rebate figures.

执行 / Run (from plugin root, with test dependencies installed once):

```bash
python -B -m unittest discover -s tests -p test_financial_benchmark_cases.py -v
python -B -m unittest discover -s tests -v
```

需要测试依赖 `edgartools==5.62.1`（见tests/requirements.txt），无依赖时直接失败，不跳过。测试把socket连接和DNS调用改成即时失败，既不联网也不依赖SEC身份、API密钥或用户本机缓存。EdgarTools实际解析XBRL/iXBRL；未标记的MD&A按原期间标题取相邻段落；发债调用现有capital_bridge_draft.scan。金额和衍生比率全用Decimal；原门禁拒绝单位、数值尺度、币种、期间和公式错误；原始附注标题由测试逐fact核对，不存在的附注和同一申报内真实但无关的表名均在门禁前拒绝。SGML头覆盖苹果年报/8-K、Alphabet两份10-Q；苹果9M和万事达卡按冻结URL、期间上下文与本次独立原文核对绑定accession。

Requires the pinned test dependency EdgarTools 5.62.1. Missing dependencies fail rather than skip. Socket connections and DNS resolution are forbidden during these tests; no SEC identity, key, cache or local research directory is required. The SDK parses XBRL/iXBRL, scoped retrieval reads the untagged MD&A paragraph, and the existing production capital-event parser reads note issuance prose. Decimal calculations feed the unchanged evidence gate. Original note citations are checked separately before that gate.
