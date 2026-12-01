# 交付验收复现说明

早期社区版交付记录可以用[历史判定规则与数据契约](../plugins/berkshire-team/skills/berkshire-team/references/legacy/delivery-acceptance.md)复查。当前完整研报采用[三章写作标准](../plugins/berkshire-team/skills/berkshire-team/references/report-writing.md)。

从仓库根目录执行以下命令。全套测试使用 Python 3.12、Node.js 和 Chromium，交付门禁本身只使用 Python 标准库。

```sh
python3 -m pip install -r requirements-ci.txt
python3 -m playwright install chromium
python3 scripts/check_plugins.py
python3 scripts/run_tests.py
python3 tests/make_delivery_examples.py --output /tmp/berkshire-examples
```

生成器打印四个目录：complete、limited、blocked、qualitative。目录使用**虚构研究数据和虚构复核记录**，每次运行都创建新目录。执行 `python3 <complete目录>/model.py` 可用虚构收入 100 乘以假设倍数 10，得到 1000。门禁根据登记的算式独立复算。完整案例另附五法登记，零增长 EPV 为每股 12 美元，其余四法逐项说明缺少哪些输入。

```sh
python3 plugins/berkshire-team/skills/berkshire-team/scripts/delivery_gate.py --run <complete目录>
python3 plugins/berkshire-team/skills/berkshire-team/scripts/delivery_gate.py --run <limited目录> --json
python3 plugins/berkshire-team/skills/berkshire-team/scripts/delivery_gate.py --run <blocked目录> --json
```

期望分别为 COMPLETE/0、LIMITED/2、BLOCKED/1；qualitative 是无估值模型的限定范围简报，COMPLETE/0 仅表示该简报适用流程完成。LIMITED 不是 evidence PASS。BLOCKED 样例四角色 pending、证据为空，尽管虚构复核标 complete 仍阻断。

复核后的变更：在 complete 的 report.md、evidence.json、model.py 或 inputs.json 任一文件追加换行，再运行门禁，必须 BLOCKED；即使语义相同，文件内容已变也需要重新复核。删除必要依赖同样阻断。把输出重定向到 `delivery-result.json` 后再次验收，输入不变则结果完全一致。

真实研究先填写交付范围、质询记录、模型及可核对的来源。独立复核者在 `review-feedback.json` 记录发现，作者在 `review-resolution.json` 逐项回复。复核者核对修改，在 `review.json` 确认最终文件哈希。运行以下两条命令可以先查看待确认的文件，再登记已完成的复核。

```sh
python3 plugins/berkshire-team/skills/berkshire-team/scripts/research_run.py review-snapshot --run <研究目录>
python3 plugins/berkshire-team/skills/berkshire-team/scripts/research_run.py checkpoint \
  --run <研究目录> --role independent_review --status complete \
  --file review.md --note '填写实际复核结论与限制' --agent-id <实际复核者ID>
```

系统自动纳入模型、输入、输出及必要依赖；不能用重复 checkpoint 代替真正重审。验收本身绝不会调用 checkpoint。

CI 在 push 和 pull_request 执行相同配置检查和全套测试。包级版本分别核对，历史版本和上游版本不会被误判为必须一致。测试入口发现 skip/expected failure、空套件或真实失败均返回非零。CI 只验证配置和测试。结果可在仓库的 Actions 页面查看。

## English overview

For older community delivery records, use the historical contract linked above. Current full reports follow the three-chapter writing standard. Run the commands above from the repository root. The complete suite uses Python 3.12, Node.js and Chromium. The example generator uses fictional research and reviews. The arithmetic model yields 1000 from revenue of 100 and a multiple of 10. A separate five-method register recomputes zero-growth EPV at USD 12 per share and specifies the missing inputs for each other method. Run the delivery gate against each generated directory. The expected exit codes are COMPLETE/0, LIMITED/2 and BLOCKED/1. A complete qualitative brief applies only to the declared qualitative scope.

For a real review, the independent reviewer records findings in `review-feedback.json`, the author responds in `review-resolution.json`, and the reviewer confirms the final evidence and file hashes in `review.json`. The `review-snapshot` command lists the files before the final checkpoint. Changing a reviewed input requires review of the affected work. The gate is read-only. GitHub Actions runs the same configuration checks and offline test suite on push and pull request.
