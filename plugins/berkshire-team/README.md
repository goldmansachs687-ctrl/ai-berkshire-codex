# AI 伯克希尔 · 完整投研团队 / AI Berkshire · Research Team 2.4.0

在 Codex 中说「用伯克希尔完整研究一家公司的股票」。[技能入口](skills/berkshire-team/SKILL.md)会恢复已有有效底稿，或按四角色取证、LangGraph 多空质询、估值和[写作标准](skills/berkshire-team/references/report-writing.md)完成新研究。默认应用已启用 AIVA 的分析和写作方法，沿一套证据和模型工作。

Ask Codex to research a company with Berkshire. The [skill](skills/berkshire-team/SKILL.md) resumes valid workpapers or runs four research roles, a LangGraph bull/bear exchange, valuation, and the [report writing standard](skills/berkshire-team/references/report-writing.md). It applies enabled AIVA methods to the same evidence and model.

- **取证与计算 / Evidence and valuation.** 使用[取数入口](skills/berkshire-team/references/integrations.md)、[五法流程](skills/berkshire-team/references/valuation-methods.md)和[估值工具链](skills/berkshire-team/references/valuation-tools.md)。核心财报数值须核对，关键估值须复算。 Use the linked data sources, valuation methods, and toolchain. Check material filing figures and rerun the calculations that support the valuation.
- **估值分歧 / Valuation assumptions.** 从报价反推经营条件，并列投资人可自行选择的假设、每股价值和安全边际。多空双方各保留参数。使用同目录离线图表调整个人假设。 Start with the operating assumptions implied by the price. Compare distinct investor views, keep both sides of the debate, and adjust the inputs in the offline valuation panel.
- **定稿 / Delivery.** 交付正文、可追溯来源和模型，按需加图或补充材料。旧版附件、正文抽样和三态检查仍可查阅旧记录。 Deliver the report and traceable sources and models, with supporting material as needed. Historical audits and delivery checks remain available for older records.
- **本地使用 / Local use.** Python 脚本在其适用环境运行，普通写作规则直接改。各项数据或外接工具的权限由所用环境提供。 Run Python tools in their applicable environments. Update writing guidance directly. The host supplies access to data and external tools.

## 使用示例 / Example requests

- 完整研究：用 AI 伯克希尔完整研究一家上市公司，交付商业模式、估值分析和安全边际三章。 / Full report: Research a listed company and deliver its business model, valuation and margin of safety.
- 专项研究：用 AI 伯克希尔核对一家公司最近一期财报中经营现金流与净利润的差额，逐项列出申报出处。 / Focused study: Reconcile operating cash flow to net income in a company’s latest filing and cite the disclosure supporting each adjustment.

需要运行早期社区版的学习回合或交付核验时，可参阅[学习流程](skills/berkshire-team/references/langgraph-learning.md)与[历史交付核验](skills/berkshire-team/references/legacy/delivery-acceptance.md)。 / For an earlier community learning run or formal delivery check, use the linked learning and delivery guides.

在已登记的社区市场运行 `codex plugin add berkshire-team@berkshire-community`。使用本机市场时运行 `codex plugin add berkshire-team@berkshire-local`。基于 [xbtlin/ai-berkshire](https://github.com/xbtlin/ai-berkshire) 适配，见 [LICENSE](LICENSE) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

For the registered community marketplace, run `codex plugin add berkshire-team@berkshire-community`. For the local marketplace, run `codex plugin add berkshire-team@berkshire-local`. Adapted from [xbtlin/ai-berkshire](https://github.com/xbtlin/ai-berkshire). See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md).
