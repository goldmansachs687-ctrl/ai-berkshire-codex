(() => {
  "use strict";

  const copy = {
    skip: ["跳至正文", "Skip to content"],
    brand: ["AI 伯克希尔", "AI Berkshire"],
    topNav: ["页面导航", "Site navigation"],
    navIntro: ["系统介绍", "Overview"],
    navCases: ["案例库", "Cases"],
    navDemo: ["互动演示", "Interactive demo"],
    methodLink: ["研究方法", "Methodology"],
    heroKicker: ["基本面投研系统", "Fundamental equity research"],
    heroTitle: ["从公开证据到可复算的投资判断", "From public evidence to a thesis you can test"],
    heroLead: ["AI 伯克希尔把财报取证、独立多空和现金流估值放进同一套流程。读者可以检查关键证据、调整估值假设，再看新披露会怎样改变判断。", "AI Berkshire connects primary-source research, independent opposing views and cash-flow valuation. Check the evidence, adjust the assumptions and see which new disclosures would change the thesis."],
    browseCases: ["浏览真实案例", "Browse real cases"],
    start: ["试用投研沙盒", "Try the research sandbox"],
    github: ["GitHub ↗", "GitHub ↗"],
    mapTitle: ["一项研究如何形成", "How a thesis is built"],
    mapEvidenceTitle: ["取证与研究", "Primary-source research"],
    mapEvidence: ["查财报与公告，由商业、财务、行业、风险四角色独立取证。", "Four researchers cover the business, financials, industry and risks independently using filings and releases."],
    mapValuationTitle: ["质询与估值", "Debate and valuation"],
    mapValuation: ["结合 AIVA 分析与 LangGraph 多空复核，复算五法和反向 DCF。", "Use AIVA analysis and LangGraph bull and bear debate to test five valuation methods and the reverse DCF."],
    mapRiskTitle: ["比较与风控", "Relative value and portfolio risk"],
    mapRisk: ["比较同赛道的估值与赔率，再试算仓位、限额和压力损失。", "Compare valuations and payoffs across peers, then test sizing, limits and stressed losses."],
    mapReviewTitle: ["财报后重估", "Earnings review"],
    mapReview: ["对照事前预测与首次可比实绩，判断该改参数还是重审前提。", "Compare frozen forecasts with the first comparable results and decide which assumptions or thesis conditions to revisit."],
    casesTitle: ["公开案例库", "Public case library"],
    casesLead: ["十一家公司各从一项经营分歧出发。进入案例可查看商业模式、反推历史收盘价需要的经营条件，并比较五种估值方法与两档安全边际。", "Each of the eleven studies examines a specific operating question. Explore the business, solve for the conditions implied by its historical close, and compare five valuation methods and two price thresholds."],
    openCase: ["查看案例 →", "Read the case →"],
    caseXiaomiName: ["小米集团", "Xiaomi"],
    caseXiaomiBody: ["拆开手机、AIoT 与汽车业务，检验新业务的盈利门槛。", "Examine smartphones, AIoT and vehicles separately to test what it takes for the new business to be profitable."],
    casePopName: ["泡泡玛特", "POP MART"],
    casePopBody: ["从 IP、渠道和库存看增速，检验利润能留下多少现金。", "Trace growth through IP, channels and inventory to test how much profit turns into cash."],
    casePddName: ["拼多多", "PDD Holdings"],
    casePddBody: ["从集团盈利与再投资入手，检验价格对应的经营要求。", "Start from group earnings and reinvestment to test the operating assumptions behind a price."],
    caseNvdaName: ["英伟达", "NVIDIA"],
    caseNvdaBody: ["算力需求能否带来持续复购？把销售、客户回款和再投资放进同一份每股估值。", "Can demand for computing power sustain repeat orders? Value sales growth alongside collections and reinvestment."],
    caseMastercardName: ["万事达卡", "Mastercard"],
    caseMastercardBody: ["银行续约需要更多返利时，支付网络和增值服务还能为股东留下多少现金？", "How much cash can the network and services generate for shareholders if banks demand higher renewal rebates?"],
    caseAppleName: ["苹果", "Apple"],
    caseAppleBody: ["比较 iPhone 换机、服务毛利与研发投入，反推收盘价需要的集团盈利。", "Test which combination of iPhone upgrades, services margins and research costs could support the closing price."],
    caseMicrosoftName: ["微软", "Microsoft"],
    caseMicrosoftBody: ["把软件订阅带来的现金和云基础设施投入放在一起，看设备更新怎样影响每股价值。", "Compare subscription cash flow with cloud infrastructure spending and test what equipment replacement means for value per share."],
    caseAlphabetName: ["Alphabet（谷歌）", "Alphabet"],
    caseAlphabetBody: ["搜索广告赚到的现金，能否支付云和 AI 的建设、备货和设备更新？", "Can search advertising fund the data centers, inventory and replacement equipment needed for cloud and AI?"],
    caseAmazonName: ["亚马逊", "Amazon"],
    caseAmazonBody: ["分别看零售与 AWS 的经营利润，检验物流和算力投资要多久才能收回。", "Examine retail and AWS earnings, then test the payback required from logistics and computing capacity."],
    caseMetaName: ["Meta Platforms", "Meta Platforms"],
    caseMetaBody: ["广告收入和每次展示的价值，要增长多少才能支撑新增算力投入？", "What growth in ad revenue and value per impression would support more spending on computing capacity?"],
    caseTeslaName: ["特斯拉", "Tesla"],
    caseTeslaBody: ["从汽车价格、利润率和资本支出出发，检验不同经营情景能留下多少现金。", "Start with vehicle pricing, margins and capital spending to see how much cash survives each operating scenario."],
    demoKicker: ["投研沙盒", "Research sandbox"],
    demoTitle: ["用一个虚构标的走完四个研究环节", "Four research decisions with a fictional company"],
    demoLead: ["这里的证券、报价、披露和组合均为虚构。实际交易与仓位由投资者决定。", "Securities, prices, disclosures and the portfolio in this demo are fictional. Actual trades and position sizes are the investor’s decision."],
    stepsNav: ["案例步骤", "Case steps"],
    tabScreen: ["晨会筛选", "Screen"],
    tabResearch: ["公司研究", "Research"],
    tabRisk: ["事前风控", "Size the position"],
    tabEarnings: ["财报后重估", "Review earnings"],
    screenTitle: ["同赛道，谁值得继续研究？", "Which peer merits a closer look?"],
    screenLead: ["在同样的赛道风险下，先比较报价离基准和保守估值有多远。", "With sector exposure held constant, compare where each quote sits against its base and bear values."],
    researchTitle: ["把价差追到一条经营假设", "Trace the valuation gap to an operating assumption"],
    roleTitle: ["四角色取证", "Evidence from four research roles"],
    debateTitle: ["LangGraph 多空质询", "LangGraph bull and bear debate"],
    reportTitle: ["三章报告摘要", "Three-chapter report summary"],
    riskTitle: ["加仓前，先算组合会承担什么", "See what the portfolio takes on before sizing up"],
    riskLead: ["标的起始占比 3%，同赛道的其他仓位合计 12%。模型同时检查单票、赛道和现金。", "The case starts at 3%, with another 12% in the same sector. The model checks single-name exposure, sector concentration and available cash."],
    riskReset: ["现有仓位 · 3%", "Current position · 3%"],
    riskPass: ["试算 · 10%", "Test · 10%"],
    riskBlock: ["试算 · 15%", "Test · 15%"],
    earningsTitle: ["披露之后，哪条假设要改？", "Which assumption changes after the release?"],
    earningsLead: ["先读公告前冻住的数字，随后按同一口径对照本季实绩。", "Read the frozen pre-release figures first, then compare them with this quarter’s like-for-like results."],
    previous: ["上一步", "Previous"],
    next: ["下一步", "Next"],
    restart: ["重看案例", "Restart case"],
    methodKicker: ["系统如何工作", "How it works"],
    methodTitle: ["价值判断和证据复核各司其职", "Underwrite value. Recheck the evidence."],
    strategyTitle: ["判断企业价值", "Long-term underwriting"],
    strategyBody: ["从商业模式、护城河、资本配置和 5–10 年现金流出发，给出带条件的内在价值与安全边际。", "Start with the business model, moat, capital allocation and five to ten years of cash flow. State the conditions behind intrinsic value and the margin of safety."],
    tacticsTitle: ["检验经营假设", "Buy-side monitoring"],
    tacticsBody: ["用市场隐含预期、财报、同赛道证据与组合压力测试，定位需要复查的经营假设。", "Use price-implied expectations, earnings, peer evidence and portfolio stress tests to identify which assumptions need another look."],
    fcffTitle: ["稳态现金流", "Steady cash flow"],
    fcffBody: ["从正常化利润扣除维持性再投资，折现企业自由现金流。", "Deduct maintenance reinvestment from normalized profits and discount free cash flow to the firm."],
    capexTitle: ["重投入双引擎", "Capital-intensive growth"],
    capexBody: ["分别看成熟业务能贡献多少现金、新投入何时开始回报。", "Estimate cash from the mature business and when new investment starts to pay off."],
    roeTitle: ["金融资产负债表", "Financial balance sheets"],
    roeBody: ["把可持续净资产回报与权益成本对照，结合资本约束估值。", "Value sustainable return on equity against the cost of equity and capital requirements."],
    epvTitle: ["强周期产能", "Deeply cyclical capacity"],
    epvBody: ["用跨周期盈利与资产重置成本核对保守价值。", "Cross-check conservative value using through-cycle earnings and replacement cost."],
    fiveMethodsTitle: ["五种方法回答不同估值问题", "Five methods answer different valuation questions"],
    fiveMethodsBody: ["自由现金流折现、所有者收益／EPV、分部加总、前瞻企业价值倍数和前瞻 P/E，各自列出输入和适用条件。反向 DCF 用价格反推首年与第五年的经营条件。", "Discounted free cash flow, owner earnings / EPV, sum of the parts, forward enterprise multiples and forward P/E have different inputs and use cases. Reverse DCF solves for the operating conditions implied by a price in years one and five."],
    openValuation: ["打开五法试算 →", "Try the five valuation methods →"],
    checksTitle: ["证据、预测与交付", "Evidence, forecasts and deliverables"],
    checksBody: ["证据核验保留财期、币种和原文。事前锁定预测，披露后和实绩、简单基准对账。结果可写入三章研报、一页 IC Memo 或财报快评。", "Retain the period, currency and original source. Freeze forecasts and reconcile them against reported results and a simple benchmark. Deliver a three-chapter report, a one-page IC memo or an earnings review."],
    portfolioTitle: ["从个股判断到组合风险", "From single-stock research to portfolio risk"],
    portfolioBody: ["查看同赛道安全边际、赔率和仓位阶梯。用 Risk X-Ray 比较调仓前后的压力损失。模拟账本记录现金、限额、收益和归因。", "Compare margins of safety, payoff ratios and sizing tiers across peers. Risk X-Ray compares stressed losses before and after a resize. The simulated ledger tracks cash, limits, returns and attribution."],
    openSandbox: ["打开投研沙盒 →", "Open the research sandbox →"],
    footer: ["公开案例和沙盒用于研究展示。实际交易与仓位由投资者决定。", "Public cases and the sandbox demonstrate the research process. Actual trades and position sizes are the investor’s decision."],
    quote: ["报价", "Quote"],
    quoteDate: ["报价时点", "Quote as of"],
    discount: ["基准折价", "Discount to base"],
    payoff: ["上行／下行", "Upside / downside"],
    bear: ["保守", "Bear"],
    first_tier: ["一档线", "Tier-one"],
    base: ["基准", "Base"],
    bull: ["顺利", "Bull"],
    ruler: ["估值标尺", "Valuation ruler"],
    caseLead: ["演示标的", "Case company"],
    sector: ["赛道", "Sector"],
    source: ["案例依据", "Case evidence"],
    bullCase: ["多头", "Bull"],
    bearCase: ["空头", "Bear"],
    resolution: ["归纳与待核项", "Resolution and follow-up"],
    reverse: ["反向 DCF 与预期差", "Reverse DCF and expectations gap"],
    metric: ["经营指标", "Operating metric"],
    implied: ["现价隐含", "Price implied"],
    consensus: ["卖方一致预期", "Consensus"],
    ourBase: ["本方基准", "Our base case"],
    freezeTime: ["事前冻结", "Forecast frozen"],
    releaseTime: ["财报披露", "Release time"],
    forecast: ["事前预测", "Frozen forecast"],
    baseline: ["简单基准", "Simple benchmark"],
    actual: ["实绩", "Actual"],
    reveal: ["公布财报", "Publish earnings"],
    beforeRelease: ["等待披露。简单基准沿用上一季原值。", "Awaiting release. The simple benchmark carries forward last quarter."],
    reestimate: ["重估结果", "Re-underwriting result"],
    baseValue: ["每股基准值", "Base value per share"],
    tierValue: ["一档线", "Tier-one price"],
    redline: ["证伪条件", "Thesis failure condition"],
  };

  const $ = (selector) => document.querySelector(selector);
  const fixture = JSON.parse($("#case-fixture").textContent);
  const tabs = [...document.querySelectorAll("[role=tab]")];
  const panels = [...document.querySelectorAll("[role=tabpanel]")];
  const previous = $("#previous-step");
  const next = $("#next-step");
  const currentCase = fixture.market.candidates[fixture.hero_symbol];
  const valuationKeys = ["bear", "first_tier", "base", "bull"];
  let lang = new URLSearchParams(window.location.search).get("lang") === "en" ? "en" : "zh";
  let step = 0;
  let released = false;

  function tr(key) { return copy[key][lang === "zh" ? 0 : 1]; }
  function localized(value) { return value[lang]; }
  function safe(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }
  function amount(value, decimals = 2) {
    return new Intl.NumberFormat(lang === "zh" ? "zh-CN" : "en-US", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    }).format(Number(value));
  }
  function exactRatio(numerator, denominator) {
    const negative = numerator < 0n;
    const absolute = (negative ? -numerator : numerator) * 100n;
    const whole = absolute / denominator;
    const remainder = absolute % denominator;
    const rounded = whole + (remainder * 2n > denominator ||
      (remainder * 2n === denominator && whole % 2n === 1n) ? 1n : 0n);
    const integer = (rounded / 100n).toLocaleString(lang === "zh" ? "zh-CN" : "en-US");
    return `${negative && rounded !== 0n ? "−" : ""}${integer}.${String(rounded % 100n).padStart(2, "0")}`;
  }
  function timestamp(time) {
    return time.replace("T", " ").replace(/:00([+-])/, " UTC$1");
  }
  function unitLabel(unit) {
    return unit === "USDm" ? (lang === "zh" ? "百万美元" : "USD m") : unit;
  }
  function measure(value, unit) {
    return amount(value) + (unit === "%" ? "%" : ` ${unitLabel(unit)}`);
  }
  function tickerName(record) { return lang === "zh" ? record.company : record.company_en; }
  function riskBlock(locale) { return $(`[data-risk-lang="${locale}"]`); }

  function screenMetrics(record) {
    const inputs = [record.price, record.bear, record.bull, record.base].map((value) => String(value).split("."));
    const precision = Math.max(...inputs.map(([, fractional = ""]) => fractional.length));
    const [price, bear, bull, base] = inputs.map(([whole, fractional = ""]) =>
      BigInt(whole + fractional.padEnd(precision, "0"))
    );
    return {
      margin: `${exactRatio((base - price) * 100n, base)}%`,
      payoff: price > bear && price < bull ? `${exactRatio(bull - price, price - bear)}×` : "—",
    };
  }

  function drawRuler(record) {
    const values = valuationKeys.map((key) => Number(record[key]));
    const quote = Number(record.price);
    const left = Math.min(quote, ...values);
    const right = Math.max(quote, ...values);
    const x = (value) => right === left ? 160 : (12 + 296 * (value - left) / (right - left)).toFixed(2);
    const marks = valuationKeys.map((key, index) => {
      const mark = x(values[index]);
      return `<path class="mark" d="M${mark} ${index % 2 ? 16 : 13}v${index % 2 ? 10 : 16}"><title>${tr(key)} · ${safe(record[key])} ${safe(record.currency)}</title></path>`;
    }).join("");
    const caption = valuationKeys.map((key) =>
      `<span>${tr(key)}<b>${amount(record[key])}</b></span>`
    ).join("");
    return `<figure class="ruler" data-case-ruler><svg viewBox="0 0 320 40" role="img" aria-label="${tr("ruler")}">
      <path class="track" d="M12 21h296"/><path class="segment" d="M${x(values[0])} 21H${x(values[3])}"/>${marks}
      <circle class="quote" cx="${x(quote)}" cy="21" r="5"><title>${tr("quote")} · ${amount(record.price)} ${safe(record.currency)}</title></circle>
      </svg><figcaption>${caption}</figcaption></figure>`;
  }

  function renderQuotes() {
    const sectorNames = lang === "zh" ? fixture.market.sector_labels : fixture.sector_labels_en;
    const cards = Object.entries(fixture.market.candidates).map(([symbol, record]) => {
      const hero = symbol === fixture.hero_symbol;
      const row = screenMetrics(record);
      return `<article class="peer-card${hero ? " case" : ""}" data-peer="${safe(symbol)}">
        <div class="peer-heading"><div><h4>${safe(tickerName(record))}</h4><p>${safe(symbol)}</p></div>
        ${hero ? `<span class="pill">${tr("caseLead")}</span>` : ""}</div>
        <dl class="metric-grid"><div><dt>${tr("quote")}</dt><dd>${measure(record.price, record.currency)}</dd></div>
        <div><dt>${tr("discount")}</dt><dd>${row.margin}</dd></div><div><dt>${tr("payoff")}</dt><dd>${row.payoff}</dd></div></dl>
        ${drawRuler(record)}</article>`;
    }).join("");
    $("#peer-list").innerHTML = `<p class="sector-line">${tr("sector")} · ${safe(sectorNames[currentCase.sector_group])} ·
      ${tr("quoteDate")} ${safe(timestamp(fixture.quote_as_of))}</p><div class="peer-grid">${cards}</div>`;
  }

  function source(id) {
    const item = fixture.sources[id];
    return `<p class="source"><strong>${tr("source")} · ${safe(id)} · ${safe(localized(item.title))}</strong>
      <br>${safe(localized(item.note))}</p>`;
  }
  function summary(id, title, contents) {
    return `<details class="disclosure" data-detail="${safe(id)}"><summary>${safe(title)}</summary>${contents}</details>`;
  }
  function compareTable(columns, rows) {
    return `<div class="table-wrap" tabindex="0"><table class="data-table"><thead><tr>
      ${columns.map((column) => `<th scope="col">${tr(column)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(([name, ...values]) => `<tr><th scope="row">${safe(name)}</th>${values.map(
        (value) => `<td>${safe(value)}</td>`
      ).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  function renderResearch() {
    $("#case-pitch").textContent = localized(fixture.pitch);
    const reverse = fixture.reverse_dcf;
    const reverseRows = reverse.rows.map((row) => [
      localized(row.label), measure(row.implied, row.unit),
      measure(row.consensus, row.unit), measure(row.our_base, row.unit),
    ]);
    $("#reverse-panel").innerHTML = `<h4>${tr("reverse")}</h4><p class="setup-note">${safe(localized(reverse.fixed))}</p>
      ${compareTable(["metric", "implied", "consensus", "ourBase"], reverseRows)}
      <p class="return-line">${safe(localized(reverse.interpretation))}</p>${summary("reverse-source", localized(fixture.sources.F05.title), source("F05"))}`;
    $("#role-list").innerHTML = fixture.roles.map((role) => summary(
      `role-${role.id}`, localized(role.title), `<p>${safe(localized(role.finding))}</p>${source(role.source_id)}`
    )).join("");
    $("#debate-list").innerHTML = fixture.debate.map((debate, index) => {
      const positions = [["bullCase", "bull"], ["bearCase", "bear"], ["resolution", "resolution"]].map(([key, field]) =>
        `<div><dt>${tr(key)}</dt><dd>${safe(localized(debate[field]))}</dd></div>`
      ).join("");
      return summary(`debate-${index}`, localized(debate.title),
        `<dl class="decision-list">${positions}</dl>${source(debate.source_id)}`);
    }).join("");
    const chapters = fixture.report.map((chapter, index) => summary(
      `chapter-${index}`, localized(chapter.title), `<p>${safe(localized(chapter.text))}</p>`
    ));
    $("#report-list").innerHTML = `<div class="report-grid">${chapters.join("")}</div>`;
  }

  function renderEarnings(focus = false) {
    const earnings = fixture.earnings;
    const rows = earnings.metrics.map((metric) => [
      localized(metric.label), measure(metric.forecast, metric.unit), measure(metric.baseline, metric.unit),
      released ? measure(metric.actual, metric.unit) : "—",
    ]);
    const times = `<p class="earnings-times"><strong>${safe(earnings.period)}</strong>
      <span>${tr("freezeTime")} · ${safe(timestamp(earnings.freeze_as_of))}</span>
      ${released ? `<span>${tr("releaseTime")} · ${safe(timestamp(earnings.release_as_of))}</span>` : ""}</p>`;
    const prediction = summary("earnings-pre", localized(fixture.sources.F05.title), source("F05"));
    let state = `<div class="earnings-actions"><button type="button" class="button primary" id="reveal-earnings">
      ${tr("reveal")}</button></div><p class="earnings-notice">${tr("beforeRelease")}</p>`;
    if (released) {
      const parameter = earnings.parameter;
      const amountChange = (key) => `${measure(currentCase[key], currentCase.currency)}
        → ${measure(earnings.updated_valuation[key], currentCase.currency)}`;
      state = `<section class="reestimate" id="case-verdict" tabindex="-1"><h4>${tr("reestimate")}</h4>
        <p><strong>${safe(localized(parameter.label))}</strong> · ${measure(parameter.before, parameter.unit)} → ${measure(parameter.after, parameter.unit)}</p>
        <p><strong>${tr("baseValue")}</strong> · ${amountChange("base")}</p><p><strong>${tr("tierValue")}</strong> · ${amountChange("first_tier")}</p>
        <p>${safe(localized(earnings.decision))}</p><p><strong>${tr("redline")}</strong> · ${safe(localized(earnings.redline))}</p></section>
        ${summary("earnings-post", localized(fixture.sources[earnings.source_id].title), source(earnings.source_id))}`;
    }
    $("#earnings-card").innerHTML = times + compareTable(["metric", "forecast", "baseline", "actual"], rows) + prediction + state;
    if (released) {
      if (focus) $("#case-verdict").focus();
    } else {
      $("#reveal-earnings").addEventListener("click", () => {
        released = true;
        renderEarnings(true);
      });
    }
  }

  function applyRisk(locale, symbol, target) {
    const block = riskBlock(locale);
    const select = block.querySelector("[data-live-symbol]");
    const field = block.querySelector("[data-live-target]");
    if (!select || !field) return;
    if (select.value !== symbol) {
      select.value = symbol;
      select.dispatchEvent(new Event("change", {bubbles: true}));
    }
    field.value = target;
    field.dispatchEvent(new Event("input", {bubbles: true}));
  }

  function showStep(index, focus = false) {
    step = index;
    tabs.forEach((tab, position) => {
      tab.setAttribute("aria-selected", String(index === position));
      tab.tabIndex = index === position ? 0 : -1;
      panels[position].hidden = index !== position;
    });
    previous.disabled = index === 0;
    next.textContent = tr(index === panels.length - 1 ? "restart" : "next");
    $("#step-counter").textContent = lang === "zh" ? `第 ${index + 1} 步，共 ${panels.length} 步` :
      `Step ${index + 1} of ${panels.length}`;
    if (focus) panels[index].focus();
  }

  function renderLanguage(locale) {
    const open = new Set([...document.querySelectorAll("[data-detail][open]")].map((item) => item.dataset.detail));
    lang = locale;
    document.documentElement.lang = locale === "zh" ? "zh-CN" : "en";
    document.title = locale === "zh" ? "AI 伯克希尔 · 投研系统与公开案例" : "AI Berkshire · Research System and Public Cases";
    document.querySelectorAll("[data-copy]").forEach((element) => { element.textContent = tr(element.dataset.copy); });
    document.querySelectorAll("[data-label]").forEach((element) => {
      element.setAttribute("aria-label", tr(element.dataset.label));
    });
    document.querySelectorAll("[data-language]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.language === locale));
    });
    document.querySelectorAll("[data-risk-lang]").forEach((block) => {
      block.hidden = block.dataset.riskLang !== locale;
    });
    document.querySelectorAll("a[data-case-link]").forEach((link) => {
      const [page, fragment] = link.getAttribute("href").split("#", 2);
      const [path] = page.split("?", 1);
      link.href = path + (locale === "en" ? "?lang=en" : "") + (fragment ? "#" + fragment : "");
    });
    renderQuotes();
    renderResearch();
    renderEarnings();
    document.querySelectorAll("[data-detail]").forEach((detail) => { detail.open = open.has(detail.dataset.detail); });
    showStep(step);
  }

  document.querySelectorAll("[data-language]").forEach((button) => {
    button.addEventListener("click", () => {
      const old = riskBlock(lang);
      const symbol = old.querySelector("[data-live-symbol]")?.value;
      const target = old.querySelector("[data-live-target]")?.value;
      const locale = button.dataset.language;
      if (locale === lang) return;
      renderLanguage(locale);
      if (symbol && target !== undefined) applyRisk(locale, symbol, target);
    });
  });
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => { showStep(index); });
    tab.addEventListener("keydown", (event) => {
      const moves = {ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index + tabs.length - 1) % tabs.length,
        Home: 0, End: tabs.length - 1};
      if (!Object.hasOwn(moves, event.key)) return;
      event.preventDefault();
      const target = moves[event.key];
      showStep(target);
      tabs[target].focus();
    });
  });
  document.querySelectorAll("[data-risk-target]").forEach((button) => {
    button.addEventListener("click", () => { applyRisk(lang, fixture.hero_symbol, button.dataset.riskTarget); });
  });
  previous.addEventListener("click", () => { showStep(step - 1, true); });
  next.addEventListener("click", () => {
    if (step < panels.length - 1) {
      showStep(step + 1, true);
      return;
    }
    released = false;
    renderEarnings();
    applyRisk(lang, fixture.hero_symbol, fixture.market.target_pct);
    showStep(0, true);
  });
  renderLanguage(lang);
  $("#journey").hidden = false;
  $("#workflow-shell").hidden = false;
})();
