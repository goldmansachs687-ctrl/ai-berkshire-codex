---
name: berkshire-team
description: 研究公司、财报与预期、估值、公司沿革，做多空质询或恢复研究，写买方一页 IC Memo、财报夜 15 分钟快评或研后一页先导。完整研究默认由伯克希尔四角色取证，联合 AIVA，并用 LangGraph 调度多空辩论。
---

# AI 伯克希尔 · 买方实战工作流 2.4.0

公司明确就开始，默认长期基本面研究，研究和基准测试优先使用美股与港股。按请求意图和范围选流程。研究员、辩手与交付使用用户指定语言，未指定时沿用提问语言。原文引语及出处保留原语。已有同一证券、范围和时点的进行中研究时沿有效底稿继续。用户暂停的研究等明确恢复。

## 任务入口 / Requests

- 完整研究：“请用伯克希尔完整研究一家上市公司，交付商业模式、估值分析和安全边际。” / Full report: “Research a listed company with Berkshire and deliver its business model, valuation and margin of safety.”
- 专项：“只核对最近一期财报的资本开支和经营现金流，附披露位置。” / Focused question: “Reconcile capital expenditure and operating cash flow in the latest filing and cite the disclosures.”

The same request in either language uses the same evidence, research roles, valuation methods and review criteria. Use the requested output language or the language of the request.

| 用户要什么 | 怎么做 |
| --- | --- |
| 完整研究一家公司 | 走下文取证、四角色、多空、估值、写作流程。其他市场按明确要求研究。 |
| 一页纸 IC Memo（买方 Pitch） | 走[一页 IC Memo](references/ic-memo.md)，复用已核实的模型和证据，按反向 DCF 三栏对照写清长期判断和复查条件。证据齐备时可附[仓位阶梯](references/buy-side-data.md#仓位阶梯)。可以单独发起。 |
| 财报夜极速快评 | 走[财报夜快评](references/earnings-flash.md)，用公告前快照对照官方披露，排查五年期核心假设，并观察价格反应和安全边际。 |
| 一页先导 | 从[完成的全稿](references/research-preview.md)提炼。需要最新结论时先补影响判断的证据和模型。 |
| 公司背景、沿革、近期财报或分析师预期 | 读取[公司信息](references/company-info.md)或[财报与预期](references/us-earnings.md)，查所问披露。财报加资本桥使用[期后资本桥](references/capital-bridge-draft.md)。 |
| 单独估值、更新估值 | 在当前证据上复算[适用的五种方法](references/valuation-methods.md)，从原模型和实际差异出发。 |
| 继续项目、回放既有辩论 | 先看运行目录和底稿，用 `research_run.py resume --run <目录>` 检查旧记录。明确需要重演时使用[离线回放](references/langgraph-replay.md)。 |
| 对照同一证券的两份研究 | 核对同证券、期间和币种，从[证据表](references/evidence-ledger.md)和原始披露比较。符合条件的原稿可用[归档对照](references/investment-agent-second-opinion.md)。 |
| 多风格视角或模拟组合复核 | 标准公司研究完成后可附[风格与 Macro/Quant 体检](references/style-profiles.md)。虚拟组合、赛道预算和压力测试走[组合模拟账本](scripts/portfolio_ledger.py)。 |
| 晨会筛选、事前风控与季报后重估 | 用[离线买方终端](scripts/watchlist_screener.py)比较同赛道价格与风险。拟议仓位先做 What-If，再核对模拟记账门禁。季报披露后按[重估清单](references/reunderwrite-checklist.md)核销原红线与经营条件。 |
| 资料库登记、检索 | 登记书籍、股东信或笔记用同插件 `berkshire-library`，研究用[知识资料](references/knowledge.md)检索已读部分。 |

FinanceToolkit 和 company-valuation 是默认估值工具链。Public Equity Investing 建模、Investment Agent（含[价格观察](references/investment-agent-prices.md)）只在用户明确要求时调用。适用的交易专项仍可使用 Investment Banking 工具。外部 Gemini 桌面交叉质询已取消。

## 完整研究

完整研究默认采用**「价投定锚 + 买方听诊」双层分离**。战略层只以商业本质与护城河、管理层资本配置、5–10 年自由现金流折现和安全边际决定买不买、拿不拿。生意未坏且安全边际充足时，缺少近期催化或单季波动只需记录和复查。战术层用现价反推、卖方一致预期（`consensus_gap`）、季报快评、赔率比、电话会口径漂移和产业链互证，判断市场先生是过度悲观还是过度狂热，并排查长期逻辑是否出现裂缝。证据足以改变具体参数时，重算受影响期间的价值和安全边际。结构性受损足以推翻核心投资前提时，撤回原持有判断。

沿用下列流程，在原三章内回答[买方研究问题](references/buy-side-research.md)。取证时收集有判别力的电话会和产业链证据，记录经营验证窗口。估值时先冻结我们的基准，再对照卖方一致预期。

新研究可在[预期差快照](references/buy-side-data.md#可选的预期差快照)附反向 DCF 固定条件及 L0–L3 阶梯。阶梯使用同一报价时点的价值、赔率和经营证据。实际交易与仓位由投资者决定。

标准四角色取证、AIVA、LangGraph 多空和原型三情景完成后，按需要补充[风格与 Macro/Quant 体检](references/style-profiles.md)。风格和组合压力供战术复核，持有判断仍由商业本质、护城河、资本配置和 5–10 年自由现金流的安全边际决定。

1. **接续或立项。** 用 `scripts/research_run.py init --root <研究目录>/berkshire-team --company <公司> --symbol <证券> --date <YYYY-MM-DD>` 初始化新研究。已有目录从原断点继续。沿用当前工作区的研究目录，缺省用 `reports`。指定历史研究时点时用 `--evidence-cutoff` 传带时区的时间，核对资料实际公开时间。当前研究分别记录财报、行情和证据时点。本项目研究日期用香港时间。按[团队调度](references/team-progress.md)留存实际进展和角色底稿。
2. **四角色取证。** 按[分工](references/roles.md)让商业、财务、行业、风险角色先独立形成证据、最强反证和底稿，再交换发现。背景和沿革可从 Wiki 正文入手，关键事实和数字回到财报、公告或监管原文。完整研究以十年财务为目标，有条件时保留可取得的原始历史财报，写明实际覆盖。用[本地资料库](references/knowledge.md)及适用的[已读原则](references/learned-principles.md)提出检验问题。研究既有公司时读回上次[争点和改判条件](references/debate-conditions.md)。
3. **数据入口。** 已授权的[长桥](references/longbridge.md)优先用于行情、静态证券信息及多期财务，年度显式取十年并检查覆盖，用 `longbridge_data.py` 对齐原字段。按市场用 `market_data.py` 的 [AKShare／EdgarTools](references/local-market-data.md)，用 [`us_earnings.py`](references/us-earnings.md) 查美股实际与一致预期。Quartr、Financial Datasets 等按[能力表](references/integrations.md)补取。源缺失就回查公开原文，写明实际缺口。同一提供商的多个接口算同源。
4. **联合 AIVA，多空由 LangGraph 调度。** 从立项开始按[联合模式](references/joint-mode.md)实际读取已启用 AIVA 插件内的投资人报告模块，应用到同一团队的分析和成稿编辑。用户指定单用其中一个插件时沿指定入口，AIVA 不可用时说明并继续伯克希尔。四角色交稿后，按[现场多空辩论](references/langgraph-debate.md)用 `research_run.py graph-debate` 调度独立多空开篇、交换质询和回应。以同一口径覆盖至少两个重要争点，保留双方分别可复算的预测区间、证据缺口、下一至两季的复查信号及长期逻辑的证伪条件。负责人核对事实并解释分歧。调度中断从真实检查点恢复。
5. **估值复算。** [估值工具层](references/valuation-tools.md)默认读取 company-valuation 的适用方法，用可用的 FinanceToolkit 复算合适的现金流、财务指标或 DCF/DDM，主模型仍按[五法流程](references/valuation-methods.md)复算适用项。财务角色按公司经济原型（稳态现金牛 `fcff`、重投入双引擎 `capex`、金融资产负债表 `roe`、强周期产能 `epv`）处理正常化盈利、维护投入、账面净资产折扣、跨周期均值、股数、租赁、激励、现金和负债，使用随包 FCFF DCF、前瞻 P/E、终值和资本桥工具，保留每股推导、情景及敏感度。先按原型以同一时点报价反解一个核心经营条件并正向验算，输出必须同时附带 Y1 与 Y5 双锚点（`implied_anchors`），再把双方原参数及有依据的独立投资人视角分别送入脚本，核对各路径价值与价差归因。涉及跨期、负 EV 分部、隐含增量 ROIC 偏高或终值占比过高体检告警时，在第二章正面回应或修正模型；读取 `valuation-methods.json` 时优先取 `per_share_quote_ccy`。模型更新后统一运行 `python3 <skill>/scripts/recompute_all.py --run <目录>` 一键刷新原型结果、`valuation-methods.json` 与 `charts.html`（含预设回代校验）。仍未披露的经营结果或资本配置由读者选取。证券、币种先对齐，外部评级与目标价放在本轮独立估值之后作参考。
6. **成稿与核对。** 按唯一[写作标准](references/report-writing.md)和[报告骨架](references/report-template.md)写三章，用 AIVA 模块整理表达；禁止生造压缩词与审计公文腔，负折价小于 `-100%` 时附注“现价约为该估值的 X.X 倍”，涉及 IFRS 16 租后营业利润率口径切换时须给出历史口径换算差额。取证时把支持主要结论的财报值整理进[证据表](references/evidence-ledger.md)，实际运行 `python3 <skill>/scripts/evidence_gate.py --ledger <目录>/evidence.json --output <目录>/evidence-audit.json`。复查报告期、币种、单位和原始附注位置，关键估值用 `recompute_all.py` 与模型脚本复算。证据冲突时修正或撤回受影响结论，缺披露时写清仍可支持的范围。把正文、原始来源位置和可复算模型留在研究目录，在离线图表嵌入与本轮模型一致的个人假设试算面板，保留固定参考线，并链接模型或附注。落盘前用约 30 秒核对核心结论、三章正文、离线图及当轮自选股表的股价、保守值、基准值和两档差额，按同一证券、币种、时点和展示精度比对。修订已有研报时，在正文末尾或同目录留 3–5 行更新记录，写香港日期、关键假设及变动原因、估值前后值和证据入口。交付正文及重要限制，更新工作区报告入口。

历史报告保留原附件和记录。正文文本抽样、固定三节附件、独立成稿审查、旧三态交付和专项验收仅供旧档或明确请求使用。日常成稿核对证据、复算估值，并抽查面板与正文同口径。整套插件测试、历史回放和安装核验只在插件升级时运行。

默认研究为只读数据和本地交付。交易、持仓查询、公开发布、对外发送、付费购买及持续监控按各自已获授权的入口处理。
