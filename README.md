# AI Berkshire · AI 伯克希尔

**[CIO Workbench 3.0 · 新版 CIO 工作台](https://goldmansachs687-ctrl.github.io/ai-berkshire-codex/cio/)**

Explore the research workflow with a public dataset and a synthetic portfolio. The local research system handles authenticated execution and private records.

新版工作台用公开资料与合成组合演示研究流程。真实研究执行和私人记录在本机系统处理。

**[Open the public website · 打开公开网站](https://goldmansachs687-ctrl.github.io/ai-berkshire-codex/)** · **[Case library · 案例库](https://goldmansachs687-ctrl.github.io/ai-berkshire-codex/#cases)** · **[Interactive sandbox · 互动沙盒](https://goldmansachs687-ctrl.github.io/ai-berkshire-codex/#demo)**

The website links eleven interactive company studies covering all seven Magnificent Seven companies (Apple, Microsoft, Alphabet, Amazon, NVIDIA, Meta Platforms and Tesla), plus Xiaomi, POP MART, PDD and Mastercard. Each study connects public evidence to valuation assumptions you can adjust.

网站收录十一家公司的互动研究，涵盖美股科技七姐妹（苹果、微软、Alphabet、亚马逊、英伟达、Meta 和特斯拉），以及小米、泡泡玛特、拼多多和万事达卡。每篇都可查阅公开证据、调整估值假设。

[Buy-side research terminal / 买方研究终端](#buy-side-research-terminal--买方研究终端) · [Mastercard case / 万事达卡案例](#mastercard--万事达卡) · [Alphabet report / 谷歌研报](#alphabet--谷歌) · [English](#english) · [简体中文](#简体中文) · [Install / 安装](#install--安装)

[Website source and build instructions · 网页源码与构建说明](berkshire-showcase/README.md)

**From how a company makes money to what would change your valuation.**

**从公司怎么赚钱，到哪些证据会改变估值。**

## Buy-side research terminal / 买方研究终端

**Which company in a sector offers the widest margin of safety? What happens to portfolio drawdown if the position gets larger?** Filter the watchlist by sector, compare the discount to base value and the ratio of upside to downside, then use Risk X-Ray to compare current and proposed exposure and drawdown.

**同一赛道里，哪家公司的报价留出了更大的安全边际？加大仓位会把组合回撤推到哪里？** 先按赛道筛选，比较基准折价和上行／下行赔率，再到 Risk X-Ray 核对拟议仓位计入后的赛道暴露和压力回撤。

The demo uses fictional securities, synthetic valuations, and a simulated portfolio. Download the HTML from the file page and open it in a browser. It runs offline. [English HTML](docs/examples/buy-side-terminal-en.html)

演示采用虚构标的、合成估值和模拟组合。从文件页下载 HTML 后用浏览器打开，即可离线使用。 [简体中文 HTML](docs/examples/buy-side-terminal.html)

## Mastercard / 万事达卡

**[Open the interactive case · 打开完整互动案例](https://goldmansachs687-ctrl.github.io/ai-berkshire-codex/cases/mastercard/)** · **[Edit assumptions in five valuation methods · 五法估值与参数试算](https://goldmansachs687-ctrl.github.io/ai-berkshire-codex/cases/mastercard/#valuation-analysis)**

**Can public evidence support slower growth in Mastercard’s services business?** Berkshire Team tests the two sides’ claims against the evidence and reruns the DCF with one assumption changed at a time.

**公开证据支持下调万事达卡增值服务的增长预期吗？** 伯克希尔团队核对多空双方的依据，每次只改一项假设，再复算现金流折现估值（DCF）。

| Bull/bear challenge / 多空质询 | Base → stress DCF (USD/share) / 基准 → 压力估值（美元/股） |
|---|---:|
| **Services growth / 增值服务增速。** The bull asked what disclosures supported 11% first-year services net revenue growth. The bear found no direct evidence for that slowdown and asked how 15% growth would translate into cash. The team kept 15% as a conditional revenue base, tested 11%, and tracked cash conversion separately.<br>多方追问，哪些披露支持把首年增值服务净收入增速降到 11%？空方承认缺少直接证据，并反问 15% 的增长如何兑现为现金。团队有条件保留 15% 的收入基准，测试 11%，并单独跟踪现金兑现。 | 15% → 11%<br>**$468.28 → $460.46** |
| **Network rebates / 网络返利率。** The bull questioned whether Capital One’s partial migration justified a 57% global rebate rate in year five. The bear agreed the local evidence could not support that extrapolation. The team kept 54.5% as its base and tested 57% with volume held fixed.<br>多方追问，Capital One 局部迁移能否支持第五年全球返利率升至 57%？空方承认局部证据不足以外推。团队保留 54.5% 的基准，并在交易量不变的条件下测试 57%。 | 54.5% → 57%<br>**$468.28 → $465.67** |

![Mastercard dashboard during bull/bear cross-examination / 万事达卡多空质询阶段的研究进度面板](docs/examples/mastercard-progress.png)

This replay shows cross-examination at **20:17:33 Hong Kong time on 10 November 2026**, after both sides submitted their opening cases. The local run used Berkshire Team **2.2.8** and recorded 27 events.

截图回放 **2026 年 11 月 10 日香港时间 20:17:33** 的质询阶段，当时多空双方已提交开篇。这次本地研究使用伯克希尔团队 **2.2.8**，共记录 27 条事件。

```mermaid
flowchart LR
    A["20:02 · Independent research<br/>独立取证"] --> B["20:14 · Bull and bear debate<br/>多空交锋"]
    B --> C["20:21 · Independent review<br/>独立复核"]
    C --> D["20:26 · Limited delivery<br/>附限制交付"]
```

The reviewer checked 13 groups of facts and independently recomputed 438 calculations, all of which passed. Mastercard did not disclose a standalone services operating margin, so the reviewer marked the delivery **LIMITED** to a conditional group-level valuation.

独立复核员抽查了 13 组事实，独立复算 438 项，全部通过。万事达卡未披露增值服务的独立营业利润率，交付因此判为 **LIMITED（附限制可用）**，适用于集团层面的条件估值。

## Reading to research / 书里的原则怎么用进研报

See how *The Intelligent Investor*, *Valuation* and *Financial Shenanigans* inform the plugin’s research rules. The guide lists the passages read and walks through calculations for price versus value, reinvestment and cash flow quality. [Reading guide](docs/reading-to-research.md#english) · [American Water blind test](docs/examples/american-water-blind-test.md#english)

看《聪明的投资者》《估值》和《财务诡计》怎样写进插件的研究规则。导读列出实际读过的选段，并演示如何复算价格与价值的差距、再投资需求及现金流质量。[中文导读](docs/reading-to-research.md#简体中文) · [美国水务盲评](docs/examples/american-water-blind-test.md#简体中文)

## Alphabet / 谷歌

**How much cash does AI and Cloud growth leave for common shareholders?** The report follows Search, YouTube and Cloud, reconstructs ten years of financials, and shows how the bull/bear exchange changes two valuation sensitivities. [English PDF](docs/examples/alphabet-research-en.pdf) · [Worked example](docs/examples/alphabet-research.md#english)

**AI 和 Cloud 增长能为普通股股东留下多少现金？** 研报拆解搜索、YouTube 和 Cloud，整理十年财务，并展示多空质询后怎样复算两项估值敏感性。[中文 PDF](docs/examples/alphabet-research-zh-CN.pdf) · [可复算示例](docs/examples/alphabet-research.md#简体中文)

## English

**Berkshire Team 2.4.0** runs fundamental company research in Codex. Four researchers independently cover business and moat, financials and valuation, industry and competition, and management and risk. Two debaters test the investment case. The research lead reconciles the evidence and estimates. An independent review is available on request. **AI Value Investing Agents (AIVA) 1.2.3** adds analytical and writing guidance within the same team when enabled. Berkshire Library indexes investment materials in your workspace.

> **Try a full study:** Use Berkshire Team to research Mastercard (MA). Explain how it earns money, test the most consequential valuation assumptions, and show what evidence would change your view.
>
> **Try a focused question:** How does Mastercard make money? Cite your sources.

### Follow the research

| Stage | What you can inspect |
|---|---|
| **Understand the company** | Its history, ownership, management and operations. Who pays, what they buy, why they return, and what it costs to grow. |
| **Reconstruct the financial record** | A ten-year target with original filing links where available. Periods, currencies, units, accounting changes and missing figures are explicit. |
| **Challenge the thesis** | Four independent research notes, verbatim bull/bear questions and answers, and the evidence that changed each position. The local dashboard updates as work is recorded. |
| **Value and review** | A bridge from earnings to cash available to shareholders, suitable methods such as DCF and sum-of-the-parts, and controlled tests of disputed assumptions. The market-implied assumptions and the investor’s assumptions can be checked against the same dated quote. External analyst views come after the team's own valuation and are labeled as full reports, public summaries, or rating actions. |

Full reports in both languages open with a conclusion and cover the business model, valuation and margin of safety. The research team works in the requested language. A company overview or earnings recap can run on its own.

### What's new

LangGraph dispatches the live debate, waits for both opening cases before sharing them, and forwards each side's original questions after both submit. It can retrieve evidence from registered files and return a specific issue to the original debater for revision. Saved checkpoints support replay and resumption. [Live debate setup](plugins/berkshire-team/skills/berkshire-team/references/langgraph-debate.md)

The local learning workflow records a baseline answer, source reading, teacher feedback, revision, and an independently graded retest. The source material and results stay in your workspace. [Learning workflow](plugins/berkshire-team/skills/berkshire-team/references/langgraph-learning.md) · [American Water blind test](docs/examples/american-water-blind-test.md) · [Blind-test comparison](docs/examples/principle-card-blind-tests.md)

## 简体中文

**伯克希尔团队 2.4.0** 在 Codex 中做公司基本面研究。四位研究员分别独立分析商业模式与护城河、财务与估值、行业与竞争、管理层与风险。两位辩手检验投资逻辑，研究负责人核对证据与估值，需要时可另做独立复核。启用 **AI Value Investing Agents（AIVA）1.2.3** 后，同一团队会采用它的分析与写作方法。伯克希尔资料库可为你工作区中的投资资料建立索引。

> **试做完整研究**　用伯克希尔团队研究万事达卡（MA）。说明它怎么赚钱，检验最影响估值的假设，写清什么证据会让你改判。
>
> **试问一个专项问题**　万事达卡怎么赚钱？请附上来源。

### 跟着研究读

| 阶段 | 可以看到什么 |
|---|---|
| **读懂公司** | 发展历史、股权、管理层和业务。谁付钱、买什么、为什么继续买，以及业务增长需要付出什么成本。 |
| **还原长期财务** | 尽量整理十年数据，附可取得的原始财报链接，注明期间、币种、单位、口径变化和数据缺口。 |
| **质疑投资逻辑** | 四份独立研究底稿、多空原始问答、哪些证据促使双方改判。本地面板随研究记录更新。 |
| **估值并复核** | 从利润到股东可得现金的推导，适用的现金流折现或分部估值，以及对争议假设的单变量检验。市价隐含的经营条件和投资人自己选择的假设，都用同一时点的报价检验。团队先形成自己的估值，最后参考外部机构，并区分研报全文、公开摘要和评级行动。 |

中英文完整研报先给出核心结论，再讲商业模式、估值分析和安全边际。研究团队使用你指定的语言。只问公司概况或财报复盘时，可以走对应专项流程。

### 这版增加了什么

LangGraph 接管正式多空调度，双方交齐开篇后才互看原文，交齐质询后再转发原始问题。它可从已登记文件补证，把复核员退回的具体问题交给原辩手修订，并通过检查点回放或续跑。[正式辩论配置](plugins/berkshire-team/skills/berkshire-team/references/langgraph-debate.md)

本地资料学习流程记录初答、原文阅读、老师批改、修订和独立同题验收。资料和结果保存在你的工作区。[资料学习流程](plugins/berkshire-team/skills/berkshire-team/references/langgraph-learning.md) · [美国水务盲评](docs/examples/american-water-blind-test.md) · [盲评总表](docs/examples/principle-card-blind-tests.md)

## Install / 安装

```sh
codex plugin marketplace add goldmansachs687-ctrl/ai-berkshire-codex
codex plugin add berkshire-team@berkshire-community
```

Already using the marketplace? Run `codex plugin marketplace upgrade berkshire-community`, then rerun the install command. For joint mode, also install `ai-value-investing-agents@berkshire-community`. Open a new Codex session after installing. The desktop plugin directory lists **AI 伯克希尔 · 社区版**. [Official OpenAI installation guide](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)

已添加市场的用户先运行 `codex plugin marketplace upgrade berkshire-community`，再重新执行安装命令。使用联合模式时，同时安装 `ai-value-investing-agents@berkshire-community`。安装后开启新的 Codex 会话，也可以在桌面插件目录选择 **AI 伯克希尔 · 社区版**。[OpenAI 官方安装文档](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)

Full studies require internet access and subagent support. Live LangGraph debate requires Python 3.12, pinned dependencies, and a signed-in Codex CLI. Core evidence checks use the Python standard library. Market and earnings integrations use available and authorized data sources. [Plugin details](plugins/berkshire-team/README.md) · [Joint mode](plugins/berkshire-team/skills/berkshire-team/references/joint-mode.md)

完整研究需要联网和子代理能力。LangGraph 正式辩论需要 Python 3.12、固定版本依赖和已登录的 Codex CLI。基础证据核验使用 Python 标准库，行情和财报功能使用可用且已授权的数据源。[插件详情](plugins/berkshire-team/README.md) · [联合模式](plugins/berkshire-team/skills/berkshire-team/references/joint-mode.md)

## Verification / 验证

```sh
python3 -m pip install -r requirements-ci.txt
python3 scripts/check_plugins.py
python3 scripts/run_tests.py
```

The offline suite verifies plugin configuration, evidence, valuation and delivery. CI also builds the public website and checks the case pages in desktop and mobile Chromium against Python. See the Actions run for the published revision. [Delivery acceptance](docs/delivery-acceptance.md)

离线测试覆盖插件配置、证据、估值和交付。CI 也会构建公开网站，用桌面和手机视口下的 Chromium 核对各案例页和 Python 的计算结果。发布版本的结果可在 Actions 查看。[交付验收](docs/delivery-acceptance.md)

## Data and licensing / 数据与许可

Research outputs and library records are stored in your workspace. Follow each provider's data terms. Report vulnerabilities privately through GitHub and use Issues for ordinary feedback. The community edition derives from AI Berkshire and AI Value Investing Agents and is unaffiliated with Berkshire Hathaway. It is for research and education. [Security policy](SECURITY.md) · [MIT license](LICENSE) · [Upstream credits and third-party notices](NOTICE.md)

报告和资料库记录保存在工作区。使用数据时遵守各提供方条款。漏洞请在 GitHub 私密提交，普通反馈可用 Issues。本社区版源自 AI Berkshire 和 AI Value Investing Agents，与伯克希尔哈撒韦无隶属关系，供研究与学习使用。[安全说明](SECURITY.md) · [MIT 许可证](LICENSE) · [上游和第三方声明](NOTICE.md)
