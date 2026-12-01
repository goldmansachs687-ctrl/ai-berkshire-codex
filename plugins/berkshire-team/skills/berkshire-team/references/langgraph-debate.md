# LangGraph 正式辩论调度

完整研究的四位研究员完成取证后，Leader 准备争点和中性材料，由 LangGraph 接管多空阶段。两位辩手使用不同的 Codex 会话。完成并校验双方开篇后才交换原文，收齐双方质询后才转发给原辩手作答。辩手可按争点请求指定材料。调度器从已登记的本地文件中提取原文，由调度器审视争点依据和双方回应。争点审视要求补答时，调度器把具体问题发回原辩手，最多再核对一轮。中断时保留争点状态和真实回执。

## 准备与执行

使用 Python 3.12，安装[固定版本依赖](langgraph-requirements.txt)，并用已登录的 Codex CLI 执行。项目通常已有 `.runtime/langgraph/bin/python`，否则在工作区创建隔离环境：

```sh
python3.12 -m venv .runtime/langgraph
.runtime/langgraph/bin/python -m pip install -r "<skill>/references/langgraph-requirements.txt"
```

1. 使用现有 `init`、`progress-start` 和角色登记完成 `research` 阶段。保留共用的 `debate-basis.md`，避免提前派出辩手。
   按[买方交锋规则](debate-standard.md#买方交锋)准备可检验的争点和原始出处，安排空头查验产业链矛盾及承重参数，要求多头按规则明确回应。
2. 在运行目录创建 `debate-brief.json`。 `facts` 为截至研究日的中性事实和来源定位，包含计量口径和已知缺口。 `issues` 为数组，每条含 `dispute_id` 和 `topic`。新立项另填 `driver`（可追溯的估值驱动项）、`period`、`unit`，例如 `{"dispute_id":"retention","topic":"续约率能维持多久？","driver":"renewal_rate","period":"FY2028","unit":"ratio (0–1)"}`。brief 中的 period 是共同建模参照期。两方各自填写其证据支持的预测期间 period 和参数区间，可与参照期及对方期限不同。正式报告至少两个重大争点。 `sources` 为按来源 ID 索引的对象，每项含运行目录内的 `path`、简短 `description` 和 1 起算的 `first_line`、`last_line`。开篇只收到 `facts` 和 `issues`，其中排除 Leader 的模型基准、目标价和已有结论。来源目录可含已保存的原文或研究员摘录，描述明确标记各自类型。将报告语言写入 `output_language`（如 `English` 或 `Simplified Chinese`），调度器会把它传给每个辩手及复核轮次。旧底稿省略此字段时沿用简体中文。
3. 运行以下命令，打开运行目录的 `progress.html`。中断后使用同一命令并加 `--resume`。继续沿用检查点中的角色身份和已收到的产物。记录失败原因，修复后只恢复未完成工作。

```sh
.runtime/langgraph/bin/python "<skill>/scripts/research_run.py" graph-debate --run "<运行目录>" [--effort medium|high|low] [--timeout 180]
```

Codex 执行器明确使用 OpenAI 提供方和登录状态，以只读方式运行，默认推理强度为 `medium`（可用 `--effort` 或环境变量 `BERKSHIRE_DEBATE_EFFORT` 切换 `low`/`medium`/`high`，`--timeout` 调整单轮超时秒数）。补证只从当前运行目录登记的来源读取。两位辩手各三轮，复核最多两轮，每个争点最多追加一次共同追问或单方补答。首轮真实验收可使用一个小范围争点。

Codex 执行器报告 `nonzero_exit`、`turn_failed`、`timeout` 或其他具体失败类别。查看运行目录 `.debate-graph/` 内对应轮次的 `*.failure.json`，其中记录角色、轮次、已否登记会话及可识别的诊断类别。退出码在可取得时附上。记录保留最近一次失败，完成回执另行保存。诊断类别来自 CLI 输出，需结合环境验证；原始错误、提示词及凭证不写入失败记录。修复后用 `--resume`，核对已保存回执及原会话，调度器只执行未完成的轮次。

`cross-examination.md` 展示原始交锋，`debate-transcript.json` 提供正式 `challenges.json` 所需的问答。补证和每轮辩论审视另存为 `debate-evidence.json`、`debate-review-pass-*.json`。面板随实际执行事件更新。成功后进入估值。新立项会生成 `debate-positions.json`，按争点并列双方最终端点、适用期间、单位、证据缺口与原答文件。正式交接使用补答或共同追问后的最后一次原话。财务角色把双方参数分别送入同一个估值脚本，给出各自价值及对账的价差来源。负责人列出未来一至两季可证伪的披露。accept 表明问答已经核清，两方可以继续持相反判断。辩论内部的复核限于争点、证据和问答。

## 双方定向追问

双方首答后，辩论审视可提出一次共同追问。只有仍有实质估值分歧、已登记材料能够区分两种判断时才派工。Leader 也可在初次命令加 `--pause-after-replies`，检查双方原答后写入 `debate-follow-up-request.json`，再用 `graph-debate --resume`。该文件是数组，每个待追问争点一行，包含 `dispute_id`、`question`、`evidence_id`（来自原 brief 的来源 ID）及 `reason`（它如何区分双方估值判断）。没有合适争点时直接续跑。

原来的两位辩手分别收到同一问题和同一份带文件指纹的摘录，答复记录原预测、改判或保留、期间、模型参数、原始定位及后续改判条件。材料未取得时记录 `deferred`。原问答保存在 `debate-transcript.json`，共同追问和争点审视结果接在 `cross-examination.md`，结构化底稿为 `debate-follow-up.json` 与双方答复。争点审视可以接受双方保留分歧。续跑复用已经保存的答复。估值阶段按[争点条件与复盘](debate-conditions.md)冻结双方参数与证伪条件，完成各路径复算。

恢复既有手工辩论沿用原检查点。遇到执行器无法使用时，由 Leader 报告原因，按实际状态选择恢复当前辩论或另起手工流程。
