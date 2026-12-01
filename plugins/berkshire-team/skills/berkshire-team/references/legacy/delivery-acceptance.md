# 统一交付验收（开发版）

> 这里保留旧三态交付和契约的说明，供回放既有记录或明确需要时查用。当前完整及专项研究默认以核心证据和适用估值复算核对成稿。

先判规则，再执行：

- **COMPLETE / 0**：声明的研究类型适用流程全部完成，实质底稿及质询/分歧处置记录齐全；当前 evidence gate 为 PASS；有定量估值时模型、关键输入、结果和可复算检查齐全；独立复核绑定当前全部必要依赖。
- **LIMITED / 2**：同样满足流程、最低证据、模型和当前独立复核要求。仅允许客观不可得且未用于结论或模型的数值缺口。保留原必要证据项（`reported_value=null`），逐项记录尝试来源、影响、禁止结论，并在报告披露。允许的 evidence INCOMPLETE 原因仅为 `reported value unknown`，且该事实无已取得的观测值。若已记录观测值，须先核对和处理，不能以清空报告值来放行冲突。至少一项最低事实经原 gate 通过，全部用于结论和模型的事实必须通过。报告和复核须明确同意 LIMITED 范围。
- **BLOCKED / 1**：任何流程、依赖、格式、独立性或复核有效性错误；证据 FAIL、空证据、缺最低事实、未经支持的关键数字、必要模型/输入缺失、未处置重大冲突、复核过期。不能把 FAIL 改称有限交付。

原 evidence_gate.py 的 PASS/FAIL/INCOMPLETE 与退出码 0/1/2 不变。统一入口只读，不替研究者或复核者完成工作，不刷新复核摘要。缺少新增交付契约的旧研究仍可使用旧 init/checkpoint/resume 命令，但不自动获得交付资格。

证据账本旁有 `run.json` 时，证据审计命令也校对研究截止时间。单独导出的证据账本仍按账本的截止时间审计。Markdown 抽样时保留财务字段所在行，并跳过日期、时刻及申报表单号。

`issues[].details` 提供坏指针的模型检查或字段、文件和路径，或算术不符时的复算值、保存值、差和容差。复核绑定变化时，列出新增、移除及内容变化的依赖和研究状态是否变化。按定位核对模型输入及原文，修订过的产物交原独立代理确认，再登记检查点。

## 数据契约

在研究目录新增 `delivery.json`（schema_version=1）：`research_type` 为 `full`（包含估值的完整公司研究）或 `qualitative_brief`；`applicable_roles` 为角色 ID 列表，full 必须四角色齐备，brief 须填写 `scope_reason`；`participants` 列出包含作者、协调者、模型作者在内的实际研究者；`minimum_claims`、`conclusion_claims` 列出最低事实和结论所依赖事实；`challenges` 指向质询 JSON；`valuation` 含布尔值 `required` 和需要时的 `manifest`；`limitations` 为缺口数组；`dependencies` 可补充必要文件。

质询 JSON 包含非空 `questions`（question/response/evidence 文件列表）及 `disagreements`（每项 material/status/resolution/evidence）。质询、答复和分歧处理说明须为去掉首尾空白后仍非空的文本。没有分歧须保留 `no_material_disagreements_reason`。重大分歧必须 resolved 且有处置依据，不能只写 done。

有估值时，manifest 包含非空 `models`、`inputs`、`outputs` 文件列表，`reproduce` 复算说明，`key_inputs`（file/pointer，事实用 claim_id，假设用 rationale）及 `checks`。检查使用受限十进制算术表达式（+ - * / **，整数指数最多100），variables 映射到输入 JSON 的 file/pointer；expected 指向输出 JSON；absolute_tolerance 不得超过 0.000001。不执行模型代码或命令。每个关键输入都必须参与复算检查，历史输入必须匹配经 gate 通过的事实，假设必须在 evidence 中明确登记为 assumption。支持 JSON/CSV/Python 等可审阅文本产物；现有文本模型无需改格式，用 manifest 适配。二进制模型/原件应先导出文本、公式与输入输出，未支持的文件格式会阻断而不会静默放过。检查保证声明范围的算术与输入引用，不能证明模型经济合理性或所有代码路径。

在估值清单的每项 `checks` 里，用 `expected.file` 和 `expected.pointer` 指向输出 JSON 中保留计算精度的值。例如，输出文件保留每股价值 `150.2368421053`，正文可显示 `150.24`。默认 `absolute_tolerance` 为 `0.000001`，允许 0 至 `0.000001`（含端点），使用该输出自身的单位。表达式报错时，按问题中的复算名称检查 `expression`、`variables` 或分母输入。

`review.json` 含 reviewer_id、decision（COMPLETE/LIMITED）、非空 checks，逐项覆盖 workflow/evidence/model/scope/counterevidence，及 limitations 中 claim_id 的 acknowledged_limitations。自辩论协议 4 起，另按[辩论验收标准](../debate-standard.md)写 `debate_judgments`。任一重大争点没有独立判断或被退回修订即阻断交付。`review.md` 保存具体复核论证。完成实际复核后才运行原 checkpoint 命令；有 delivery.json 时自动扩展必要依赖并记录 SHA-256 清单和研究状态语义摘要。

JSON 文件路径相对研究目录，Markdown 链接相对当前 Markdown 文件。允许解析后仍在研究目录内的上级引用，禁止越界及符号链接。Markdown 本地链接和 JSON 的 dependencies、file 引用递归纳入复核。证据的 `source` 使用 HTTP(S) URL 或本地路径。本地来源（含 UTF-8 HTML）绑定文件摘要，缺失或格式不支持时阻断。远程链接只校验结构。文件删除、替换、清单变化或研究角色状态、ID、产物变化均使复核失效。JSON 必须有效、非空且无重复键或非有限数，Python 模型须能解析，CSV 必须有表头与一致列数。run.json 的运行时间戳和交付输出不纳入依赖。保留名称 delivery-result.json 不得作为输入。验收输出只写 stdout，重定向到该名称可重复运行。

不同 reviewer ID 不能证明真正独立思考；文件存在不能证明反证充分；证据格式合格不能证明来源真实或解读正确。研究类型、适用范围、关键声明完整性、缺口是否真的客观、复核论证质量仍需 AI 或人工判断。

## 命令

```sh
python3 plugins/berkshire-team/skills/berkshire-team/scripts/delivery_gate.py --run /path/to/run
python3 plugins/berkshire-team/skills/berkshire-team/scripts/delivery_gate.py --run /path/to/run --json
python3 plugins/berkshire-team/skills/berkshire-team/scripts/delivery_gate.py --run /path/to/run --diagnose
```

结构化输出含 status、exit_code、evidence_gate 原始结果、issues（check/artifact/reason/repair/severity）、dependencies。退出码 0=完整、2=有限、1=阻断；命令行参数用法错误为 argparse 的 2（无交付结果 JSON）。

`--diagnose` 展示本次检查中记录的与当前的复核文件指纹、模型文件和字段指针，以及适用的复核快照命令。诊断仅读取文件。与 `--json` 同用时，人读说明写到标准错误，结构化结果仍写到标准输出。快照用于独立复核员核对现行文件，待实际复核及确认后再更新检查点。

估值范围由 `valuation.required` 声明。正文补充检查识别紧跟估值标签的金额，包括跨行和表格写法。其他表述是否构成估值结论仍需复核。依赖闭包依靠结构化清单及本地引用，研究者和复核者须登记完整的模型运行依赖，包括动态文件访问。复核或验收期间不得并发编辑产物。

## 当轮多方法复算

新研究立项自动登记 `valuation_methods_protocol: 2`。当 `valuation.required` 为 `true` 时，使用 `schema_version: 2` 提交五项方法。[多方法复算](../valuation-methods.md)的输入、结果纳入复核绑定，门禁用当轮标识、日期及截止时间复算并核对保存值。沿用旧研究目录并明确更新估值时，在 `delivery.json` 设 `valuation.method_review: 2`，重新运行并复核本轮结果。已完成的历史研究继续使用其原有契约和输入版本。

完整研报可把 `delivery.json` 中每项限制的影响、不可作出的结论及披露原文写在正文、文末附注或正文直接链接的本轮 `attachments.md`。五法输出可经该附件链接。两种入口都纳入依赖指纹，任何实质编辑均须重新复核。

正文直接链接附件入口，在附件中链接当次五法结果；原有正文链接也可验收。复核者检查五项方法的状态、口径和主要差异。适用时复核逐年 FCFF、折现率、终值和普通股资本桥，也复核归属于普通股的前瞻稀释 EPS、同行倍数和 P/E 的每股结果。确认资料不足时所查询的来源及不适用时的事实依据。整体交付状态按研究契约与证据覆盖判定。

涉及资本桥时，独立复核者按[跨期资本桥规范](../valuation-methods.md#跨期资本桥)核对三种时点、证据截止和重大期后事项的入模位置。复算需单列的每股影响，说明金额口径并指出漏算或重复计入。

入口脚本：[delivery_gate.py](../../scripts/delivery_gate.py)；复核登记：[research_run.py](../../scripts/research_run.py)；证据审计：[evidence_gate.py](../../scripts/evidence_gate.py)。

## FCFF 终值复算

稳定增长 FCFF 模型可在对应 `checks` 条目加 `"valuation_method": "reinvestment_terminal"`。变量为 `nopat`（预测期后第一年、扣再投资前的税后经营利润）、`g`（永续增速）、`roic`（终期增量资本回报率）、`wacc`（资本成本）和 `years`（整年预测期）。三项比率使用同币种名义口径的小数。保留原表达式与证据绑定；门禁另按 NOPAT × (1 − g / ROIC) ÷ (WACC − g) ÷ (1 + WACC)^years 复算终值现值。适用范围为正 NOPAT、非负增长、正增量 ROIC，且 g < WACC、g ≤ ROIC。

如本次交付要求指定终值复算，在 `delivery.json` 的 `valuation.required_terminal_checks` 数组登记输出 `file`、`pointer` 与 `valuation_method`。验收和辩论预检要求该输出用指定方法复算通过。交付契约与估值清单均纳入独立复核。

若原 FCFF 模型以现金兑现限制稳态终值，可选 `capped_reinvestment_terminal`。另提供经证据表记录的 `runrate_fcff`，即与终值同币种、同期间且非负的次年现金流上限。现金流取上限与 NOPAT × (1 − g / ROIC) 的较低者，再按原方法折现。此法适用于明确提出该上限的模型，依据由复核员检查。

## FCFF 预测期与每股价值

适用于逐年年末折现、预测期与终期共用 WACC 的模型。对每个用于结论的情景使用相同的 `scenario` 标识，并按依赖顺序登记。

1. `fcff_forecast_pv` 登记 `wacc` 与连续的 `fcff_1` 到 `fcff_N`，复算逐年现金流现值的合计。
2. 用 `reinvestment_terminal` 或 `capped_reinvestment_terminal` 复算同情景终值现值。
3. `fcff_equity_bridge` 中的 `pv_explicit` 和 `pv_terminal` 指向上述两项的原输出文件和指针。两项必须已有复算记录，情景、WACC 和预测年数一致。以两段独立复算的现值为输入，加上 `non_operating_assets`，减去 `non_equity_claims`，用正股数 `shares` 计算每股价值。统一金额和股数单位，扣除已计入经营估值的部分，记录资本桥经济口径。

将需要核验的每股输出按 `file`、`pointer`、`valuation_method` 登记进 `delivery.json` 的 `valuation.required_valuation_checks`。该声明独立于此前的 `required_terminal_checks`。已有报告仍按其保存的契约验收。
