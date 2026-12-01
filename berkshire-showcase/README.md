# AI 伯克希尔公开网站 · AI Berkshire Public Site

首页可以打开十一家公司研究，包括小米、泡泡玛特、拼多多、英伟达、万事达卡、苹果、微软、Alphabet、亚马逊、Meta 和特斯拉。每个案例先给出核心结论，随后用商业模式、估值分析、安全边际三章解释同一时点的判断。

The homepage links eleven company studies covering Xiaomi, POP MART, PDD, NVIDIA, Mastercard, Apple, Microsoft, Alphabet, Amazon, Meta and Tesla. Each leads with the investment conclusion and follows with three chapters on the business, valuation and margin of safety.

估值章按公司的经济原型反推历史报价，列出首年和第五年的经营条件、回代价格与差额。可以比较投资人视角，修改假设，查看五种估值方法的适用范围和输入。安全边际章保留报告的两档参考值，让个人试算结果在同一条标尺上移动。万事达卡另附可展开的年度模型、同业计算明细和历史质询记录。

The valuation chapter solves for dated market expectations using the economics of each business. It shows the year-one and year-five implications and the price recovered by the model. Readers can switch perspectives, edit assumptions and inspect five valuation methods. The safety chapter places the edited estimate and the report's fixed reference values on one scale. Mastercard adds detailed annual worksheets, peer calculations and the historical debate.

每条反推结果会列出计算时固定的条件。例如，拼多多的零现金对照始终按零现金求解，另一行跟随读者输入的现金比例。报价超出所有区间时，页首给出最接近报价的边界及其经营条件。

Each reverse valuation lists the assumptions it holds fixed. In the PDD study, the zero-cash comparison always assigns no value to surplus cash, while the other row follows the reader’s chosen percentage. When the quote falls outside all tested ranges, the introduction shows the closest boundary and its operating assumptions.

首页的虚构案例演示晨会筛选、取证与估值、事前风控和财报后重估。证券、财报、估值和仓位来自本目录的合成示例。

The homepage also includes a fictional company walkthrough covering peer screening, research, portfolio risk and post-earnings review. All of its securities, financials, valuations and positions come from the synthetic fixture.

在本目录运行以下命令，随后用浏览器打开 `dist/index.html`。静态发布包包含首页、十一家公司的双语案例页和 `.nojekyll`。

Run the following commands from this directory and open `dist/index.html` in a browser. The static release contains the homepage, eleven bilingual company pages and the `.nojekyll` marker.

```sh
python3 -B build.py
python3 -B -m unittest discover -v
```

回归测试通过 Node.js 执行网页使用的 JavaScript 模型，与 Python 按情景、逐年现金流、反向求解、五法及价差归因核对。生成后可离线打开每个 HTML 文件，点击外部来源链接时需要联网。

The tests run the page's JavaScript model under Node.js and reconcile scenarios, annual cash flows, reverse solutions, valuation methods and spread attribution against Python. Generated HTML files work offline. Visiting external source links requires an internet connection.


## 构建依赖 · Build dependencies

Python 3.9 或以上版本可单独构建整个网站。完整回归测试另需 Node.js 18 或以上版本。构建和单元测试都可以离线完成。

Python 3.9 or later builds the entire site. Running all tests also requires Node.js 18 or later. Both the build and the unit tests work offline.

`engines/` 固定了生成这些历史页面时使用的四类估值计算器，以及合成演示所用的风控函数。公开的万事达卡回放图保存在 `assets/`，构建时核验其原始 Git blob 哈希。每家公司的双语正文、历史报价、模型假设及来源登记都在相应的 `cases/<company>/case.json`。

The four valuation calculators and the risk functions for the synthetic demo are pinned in `engines/`. The build verifies the Git blob hash of the public Mastercard replay image in `assets/`. Each study keeps its bilingual text, historical quote, assumptions and source register in its own `cases/<company>/case.json`. See [the bundled engine license](engines/LICENSE).

安装仓库根目录的测试依赖后，可以用下面的命令在断网的桌面和手机视口中检查全部案例。测试会在真实页面上切换语言、投资人视角和五种估值方法，调整估值标尺，并将页面计算结果逐项与 Python 比较。

After installing the repository’s test requirements, run the following checks from this directory. They load each case offline at desktop and mobile widths, exercise both languages, investor views, inputs and the five methods, and compare the rendered page’s model with Python.

```sh
python3 -m playwright install chromium
python3 -B build.py
python3 -B check_browser.py
```

已有 Chrome 或 Chromium 时，也可用 `--executable` 指定本机浏览器。 / To use an existing Chrome or Chromium installation, pass its path with `--executable`.
