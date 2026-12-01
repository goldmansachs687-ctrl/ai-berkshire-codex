(() => {
  "use strict";

  const mount = document.getElementById("valuation-workbench");
  const payload = document.getElementById("valuation-data");
  if (!mount || !payload) return;
  const data = JSON.parse(payload.textContent);
  const engine = globalThis.MastercardValuation;
  const L = (zh, en) => [zh, en];
  let lang = document.documentElement.lang.startsWith("en") ? 1 : 0;
  const tr = (label) => typeof label === "string" ? label :
    Array.isArray(label) ? label[lang] : label?.[lang ? "en" : "zh"] ?? "";
  const pf = (decimals) => new Intl.NumberFormat(lang ? "en-US" : "zh-CN", {
    minimumFractionDigits: decimals, maximumFractionDigits: decimals,
  });
  const finite = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  const fmt = (value, decimals = 2) => finite(value) ? pf(decimals).format(Number(value)).replace("-", "−") : "—";
  const usd = (value) => finite(value) ? "$" + fmt(value) : "—";
  const pct = (value) => finite(value) ? fmt(shift(value, 2)) + "%" : "—";
  const signed = (value, suffix = "") => finite(value) ? (Number(value) > 0 ? "+" : "") + fmt(value) + suffix : "—";
  const multiple = (value) => finite(value) ? fmt(value) + "×" : "—";

  function shift(value, places) {
    const match = /^([+-]?)(\d*)(?:\.(\d*))?$/.exec(String(value));
    if (!match || !(match[2] || match[3])) throw new Error("invalid decimal");
    const [, sign, whole, frac = ""] = match;
    const digits = whole + frac;
    const at = whole.length + places;
    const integer = at < 1 ? "0" : digits.slice(0, at).padEnd(at, "0");
    const fractional = (at < 0 ? "0".repeat(-at) + digits : digits.slice(at)).replace(/0+$/, "");
    const normal = (integer.replace(/^0+(?=\d)/, "") || "0") + (fractional ? "." + fractional : "");
    return sign === "-" && normal !== "0" ? "-" + normal : normal;
  }

  function discount(price, value) {
    if (Number(value) <= 0) return tr(L("不适用", "Not applicable"));
    const times = Number(price) / Number(value);
    const rate = signed(100 * (1 - times), "%");
    return times <= 2 ? rate : rate + tr(L("（现价约为该估值的 " + fmt(times, 1) + " 倍）",
      " (price is about " + fmt(times, 1) + " times this value)"));
  }

  const methods = {
    dcf: {
      label: L("自由现金流折现", "FCFF discounted cash flow"),
      rationale: L("主方法。用经营增长、现金利润率和再投资推十年现金流，再折现后续现金与资本桥。报价和披露数据带原始时点。", "Primary method. Forecast ten years of growth, margins and reinvestment, discount the cash flows, and bridge to common equity. The quote and filings are dated below."),
      formula: L("每股价值 =（十年 FCFF 现值 + 终值现值 + 普通股资本桥）÷ 在外普通股数。", "Value per share = (PV of ten years of FCFF + PV of terminal value + common-equity bridge) ÷ common shares outstanding."),
    },
    epv: {
      label: L("所有者收益／EPV", "Owner earnings / EPV"),
      rationale: L("用正常化利润减去维持现有业务的投入，估算停止增长后仍能产生的现金。", "Values today’s business using normalized earnings and required upkeep. The result excludes growth value and checks the cash earnings floor."),
      formula: L("所有者收益 = 正常化 NOPAT + 折旧摊销 − 维持资本开支 − 其他维持成本。每股 EPV =（所有者收益 ÷ WACC + 资本桥）÷ 股数。", "Owner earnings = normalized NOPAT + D&A − maintenance capital spending − other upkeep. EPV per share = (owner earnings ÷ WACC + equity bridge) ÷ shares."),
    },
    sotp: {
      label: L("分部加总／SOTP", "Sum of the parts"),
      rationale: L("公司披露两类收入，利润只落到集团。服务利润率由用户设定，支付网络利润是集团营业利润扣去服务利润的剩余。", "Mastercard discloses two revenue categories and group-level profit. The services margin is assumed, with network EBIT reconciled to group EBIT."),
      formula: L("集团营业利润 = 网络营业利润 + 假设的服务营业利润。两块按各自 EV／EBIT 倍数定价，再统一接资本桥。", "Group EBIT = network EBIT + assumed services EBIT. Capitalize each at its own EV/EBIT multiple, then apply one equity bridge."),
    },
    forward: {
      label: L("前瞻可比倍数", "Forward enterprise multiples"),
      rationale: L("将万事达卡同一前瞻期的营业利润和自由现金流各自乘可比倍数。两种分母对应不同现金转化程度，分别报值。", "Apply comparable multiples to Mastercard’s forward EBIT and free cash flow on the same basis. The two denominators capture different cash conversion, so each has its own result."),
      formula: L("每股价值 =（前瞻 EBIT 或 FCFF × 对应倍数 + 资本桥）÷ 股数。", "Value per share = (forward EBIT or FCFF × corresponding multiple + equity bridge) ÷ shares."),
    },
    pe: {
      label: L("前瞻市盈率", "Forward price / earnings"),
      rationale: L("用正常化每股盈利和所设 P/E 交叉验证普通股价值。EPS 以模型普通股数换算。", "Cross-check common equity value using normalized EPS and the selected P/E. EPS uses the model's common share count."),
      formula: L("每股价值 = 正常化前瞻 EPS × P/E。", "Value per share = normalized forward EPS × P/E."),
    },
  };
  const presetNames = {
    bear: L("保守", "Bear"), base: L("基准", "Base"), bull: L("顺利", "Bull"),
  };
  const dcfFields = {
    y1_growth: [L("首年营收增速", "Year 1 growth"), "%", -50, 100],
    y5_growth: [L("第五年营收增速", "Year 5 growth"), "%", -50, 100],
    y10_growth: [L("第十年营收增速", "Year 10 growth"), "%", -50, 100],
    y1_opm: [L("首年营业利润率", "Year 1 operating margin"), "%", 1, 95],
    y10_opm: [L("第十年营业利润率", "Year 10 operating margin"), "%", 1, 95],
    tax: [L("正常化税率", "Normalized tax rate"), "%", 0, 60],
    wacc: [L("折现率 WACC", "Discount rate WACC"), "%", 1, 30],
    terminal_growth: [L("永续增速", "Terminal growth"), "%", 0, 10],
    terminal_roic: [L("终期增量资本回报率", "Terminal incremental ROIC"), "%", 1, 100],
    da_rate: [L("折旧摊销／营收", "D&A / revenue"), "%", 0, 25],
    capex_rate: [L("资本开支／营收", "Capex / revenue"), "%", 0, 30],
    nwc_rate: [L("营运资金／营收", "Working capital / revenue"), "%", 0, 50],
  };
  let selected = "dcf";
  let activePreset = "base";
  let dcfDraft = {...data.scenarios.base.assumptions};
  const initialOther = data.other_methods;
  const otherDrafts = {};
  let currentDcf;
  const reverseTarget = data.quote.value;
  let refreshFrame = null;

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function button(label, click, className = "val-button") {
    const item = el("button", tr(label), className);
    item.type = "button";
    item.addEventListener("click", click);
    return item;
  }

  function putLink(url, label) {
    const link = el("a", tr(label));
    link.href = url;
    return link;
  }

  function quoteInfo() {
    const quote = data.quote ?? {};
    return {
      price: quote.value ?? quote.price ?? data.reverse.price ?? data.reverse.sample_price,
      date: quote.as_of ?? quote.date ?? quote.timestamp ?? data.valuation_at ?? data.as_of,
      source: quote.source ?? quote.source_id,
      reason: quote.note,
    };
  }

  function cards(values, className = "val-metrics") {
    const node = el("div", undefined, className);
    for (const [label, value, highlight] of values) {
      const card = el("div", undefined, "val-score" + (highlight ? " val-base" : ""));
      card.append(el("span", tr(label)), el("strong", value));
      node.append(card);
    }
    return node;
  }

  function region(label, className = "val-section") {
    const block = el("section", undefined, className);
    block.append(el("h3", tr(label)));
    return block;
  }

  function table(headers, rows, options = {}) {
    const scroller = el("div", undefined, "val-table-scroll");
    scroller.tabIndex = 0;
    if (options.caption) scroller.setAttribute("aria-label", tr(options.caption));
    const grid = el("table", undefined, "val-table" + (options.wide ? " val-wide" : "") + (options.className ? " " + options.className : ""));
    if (options.caption) grid.append(el("caption", tr(options.caption)));
    const head = el("thead");
    const columns = el("tr");
    for (const label of headers) {
      const th = el("th", tr(label));
      th.scope = "col";
      columns.append(th);
    }
    head.append(columns);
    const body = el("tbody");
    rows.forEach((values, row) => {
      const line = el("tr");
      values.forEach((value, column) => {
        const cell = el(column ? "td" : "th", value);
        if (!column) cell.scope = "row";
        if (options.current && options.current(row, column)) cell.className = "val-matrix-current";
        line.append(cell);
      });
      body.append(line);
    });
    grid.append(head, body);
    scroller.append(grid);
    return scroller;
  }

  function field(id, definition, value, callback) {
    const [label, unit, min, max, hint] = definition;
    const wrapper = el("label", undefined, "val-field");
    wrapper.append(el("span", tr(label) + (unit ? " · " + unit : "")));
    const input = el("input");
    input.type = "number";
    input.id = "val-input-" + id;
    input.name = id;
    input.step = "any";
    if (finite(min)) input.min = min;
    if (finite(max)) input.max = max;
    input.required = true;
    input.inputMode = "decimal";
    input.value = unit === "%" ? shift(value, 2) : value;
    input.addEventListener("input", () => {
      const valid = input.validity.valid && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(input.value);
      input.setAttribute("aria-invalid", String(!valid));
      callback(input.value, valid);
    });
    wrapper.append(input);
    if (hint) {
      const message = el("small", tr(hint), "val-help");
      message.id = input.id + "-hint";
      input.setAttribute("aria-describedby", message.id);
      wrapper.append(message);
    }
    return wrapper;
  }

  function schedule(action) {
    if (refreshFrame !== null) cancelAnimationFrame(refreshFrame);
    refreshFrame = requestAnimationFrame(() => {
      refreshFrame = null;
      action();
    });
  }

  function invalid(parent, formula = false) {
    const card = el("p", tr(formula ? L("目前的参数组合不能产生有效估值。折现率应高于永续增速，终期增量回报需覆盖永续增速，现金流与分母须为正。", "These assumptions do not give a valid valuation. WACC must exceed terminal growth, terminal ROIC must cover it, and cash-flow and valuation denominators must be positive.") :
      L("有输入为空或超出范围。请检查带边框提示的字段。", "An input is empty or out of range. Check the fields marked in red.")), "val-guard");
    card.setAttribute("role", "status");
    parent.replaceChildren(card);
  }

  function forecast(valuation) {
    const forecast = region(L("十年经营预测与折现", "Ten-year operating forecast and discounting"));
    forecast.append(el("p", tr(L("金额为百万美元。FCFF = 税后营业利润 + 折旧摊销 − 资本开支 − 营运资金增加。", "USD millions. FCFF = NOPAT + D&A − capex − change in operating working capital."))));
    forecast.append(table([
      L("年份", "Year"), L("营收增速", "Sales growth"), L("营收", "Revenue"), L("营业利润率", "Operating margin"),
      "EBIT", "NOPAT", "D&A", "Capex", L("营运资金变化", "Δ NWC"), "FCFF", L("FCFF 现值", "PV of FCFF"),
    ], valuation.years.map((row, i) => [
      "Y" + (i + 1), pct(row.revenue_growth ?? row.growth), fmt(row.revenue, 0), pct(row.opm), fmt(row.ebit, 0),
      fmt(row.nopat, 0), fmt(row.da, 0), fmt(row.capex, 0), fmt(row.delta_nwc, 0), fmt(row.fcff, 0), fmt(row.pv_fcff, 0),
    ]), {wide: true, caption: L("逐年现金流 · 百万美元", "Annual cash flows · USD millions")}));
    return forecast;
  }

  function bridge(valuation) {
    const section = region(L("资本桥 · 从经营价值到每股", "Enterprise-to-equity bridge"));
    section.append(el("p", tr(L("金额为百万美元，股数为百万股，每股价值为美元。", "Amounts are in USD millions, share count in millions, and per-share values in dollars."))));
    const rows = [
      [L("十年 FCFF 现值", "PV of years 1–10 FCFF"), fmt(valuation.pv_fcff)],
      [L("终值现值", "PV of terminal value"), fmt(valuation.pv_terminal)],
      [L("终值占经营价值", "Terminal share of enterprise value"), pct(valuation.terminal_share)],
      [L("经营价值", "Enterprise value"), fmt(valuation.enterprise_value)],
      [L("普通股资本桥", "Common-equity bridge"), fmt(valuation.net_cash ?? data.baseline.net_cash)],
      [L("普通股权益价值", "Common-equity value"), fmt(valuation.equity_value)],
      [L("在外普通股数", "Common shares outstanding"), fmt(data.baseline.shares)],
      [L("每股价值", "Value per share"), usd(valuation.per_share)],
    ];
    const extra = [
      ["cash", L("可用现金", "Available cash")],
      ["investments", L("短期投资", "Short-term investments")],
      ["operating_reserve", L("经营现金储备", "Operating cash reserve")],
      ["debt", L("有息债务", "Interest-bearing debt")],
      ["minority", L("资本桥非控股权益调整", "Non-controlling interest adjustment")],
    ].filter(([key]) => finite(data.baseline[key]));
    if (extra.length) {
      rows.splice(4, 0, ...extra.map(([key, name]) => [name, fmt(data.baseline[key])]));
    }
    section.append(table([L("项目", "Component"), L("金额", "Amount")], rows.map(([label, value]) => [tr(label), value])));
    return section;
  }

  function sensitivity() {
    if (!data.matrix || !engine.matrix) return null;
    const section = region(L("折现率 × 永续增速", "WACC × terminal growth sensitivity"));
    section.append(el("p", tr(L("仅替换横纵轴，其他假设沿用当前个人试算。横轴为永续增速，每格为美元／股。", "Only WACC and terminal growth vary. All other inputs come from your current case. Columns are terminal growth and cells are USD per share."))));
    const axis = (old, center, base) => {
      const delta = Number(center) - Number(base);
      return old.map((value) => (Number(value) + delta).toFixed(8));
    };
    const base = data.scenarios.base.assumptions;
    const wacc = axis(data.matrix.waccs, dcfDraft.wacc, base.wacc);
    const growth = axis(data.matrix.terminal_growths, dcfDraft.terminal_growth, base.terminal_growth);
    const result = engine.matrix(data.baseline, dcfDraft, wacc, growth);
    const values = result.per_share ?? result;
    section.append(table(["WACC", ...growth.map(pct)], wacc.map((value, row) => [
      pct(value), ...values[row].map(usd),
    ]), {
      className: "val-matrix",
      current: (row, col) => row === Math.floor(wacc.length / 2) && col === Math.floor(growth.length / 2) + 1,
    }));
    return section;
  }

  function reverseResults(result) {
    const compare = [
      [L("首年营收增速", "Y1 growth"), "y1_growth", pct],
      [L("第五年营收增速", "Y5 growth"), "y5_growth", pct],
      [L("首年营收 · 百万美元", "Y1 revenue · USDm"), "y1_revenue", fmt],
      [L("第五年营收 · 百万美元", "Y5 revenue · USDm"), "y5_revenue", fmt],
      [L("首年 FCFF · 百万美元", "Y1 FCFF · USDm"), "y1_fcff", fmt],
      [L("第五年 FCFF · 百万美元", "Y5 FCFF · USDm"), "y5_fcff", fmt],
      [L("正算回代价格", "Forward-repriced value"), "per_share", usd],
    ];
    const current = {
      ...dcfDraft, per_share: currentDcf.per_share,
      y1_revenue: currentDcf.years[0].revenue, y5_revenue: currentDcf.years[4].revenue,
      y1_fcff: currentDcf.years[0].fcff, y5_fcff: currentDcf.years[4].fcff,
    };
    result.replaceChildren();
    const bound = data.reverse;
    const pairs = ["y1_growth", "y5_growth"].map((key) => engine.reverse(
      data.baseline, dcfDraft, reverseTarget, key, bound.min_growth, bound.max_growth
    ));
    const unavailable = tr(L("区间内无解", "Outside search range"));
    const rows = compare.map(([label, key, format]) => [
      tr(label), format(current[key]), ...pairs.map((item) => item && item.status !== "out_of_range" ? format(item[key]) : unavailable),
    ]);
    result.append(table([
      L("对照项目", "Metric"), L("当前正算", "Current forward case"),
      L("只反解首年增速", "Solve Year 1 growth only"), L("只反解第五年增速", "Solve Year 5 growth only"),
    ], rows));
    const names = [L("首年锚点", "Year 1 anchor"), L("第五年锚点", "Year 5 anchor")];
    pairs.forEach((item, index) => {
      if (item?.status !== "out_of_range") return;
      const bounds = [item.min_price, item.max_price].map(usd).join(" – ");
      result.append(el("p", tr(names[index]) + " · " + unavailable + " · " + bounds, "val-guard"));
    });
  }

  function reversePanel() {
    const section = region(L("同一报价需要多快的营收增长", "Growth required by the same close"));
    section.append(el("p", tr(data.policies.reverse)));
    const result = el("div");
    reverseResults(result);
    section.append(result);
    return section;
  }

  function showDcf(result) {
    const valuation = engine.dcf(data.baseline, dcfDraft);
    if (!valuation) throw new Error("invalid DCF");
    currentDcf = valuation;
    result.replaceChildren(
      cards([
        [L("按年度假设计算 · 美元／股", "Annual worksheet · USD/share"), usd(valuation.per_share), true],
        [L("收盘价相对估值的折价", "Discount to value at the close"), discount(quoteInfo().price, valuation.per_share)],
        [L("终值占经营价值", "Terminal value share"), pct(valuation.terminal_share)],
      ]),
      forecast(valuation), bridge(valuation), reversePanel()
    );
    const matrix = sensitivity();
    if (matrix) result.append(matrix);
  }

  function facts() {
    const section = region(L("真实输入、假设与查证位置", "Filed inputs, assumptions and source locations"));
    const financials = [...data.financials, ...(initialOther.financials ?? [])];
    const rows = financials.map((fact) => [
      tr(fact.label), String(fact.period ?? "—"), finite(fact.value) ? fmt(fact.value, Number(fact.value) % 1 === 0 ? 0 : 3) : tr(fact.value),
      tr(data.sources[fact.source]?.label ?? initialOther.sources?.[fact.source]?.label ?? "—"),
    ]);
    section.append(table([L("财报项目", "Filed item"), L("期间", "Period"), L("数值", "Value"), L("来源", "Source")], rows, {className: "val-facts", caption: L("金额为百万美元，股数与价格见项目标签", "USD millions except share count and per-share data as labeled")}));
    const list = el("ul", undefined, "val-source-list");
    for (const [id, record] of Object.entries({...data.sources, ...initialOther.sources})) {
      const item = el("li");
      item.id = "val-source-" + id;
      item.append(putLink(record.url, record.label));
      if (record.location) item.append(document.createTextNode(" · " + tr(record.location)));
      list.append(item);
    }
    const policy = el("ul", undefined, "val-policy");
    for (const record of Array.isArray(data.policies) ? data.policies : Object.values(data.policies ?? {})) {
      policy.append(el("li", tr(record)));
    }
    if (policy.childNodes.length) section.append(policy);
    section.append(list);
    return section;
  }

  const auxiliaryFields = {
    epv: {
      discount_rate: [L("资本化折现率", "Capitalization rate"), "%", 1, 40],
      maintenance_capex: [L("维持性资本开支", "Maintenance capex"), "USDm", 0, 30000,
        L("默认采用同期全部设备与资本化软件现金支出。", "Defaults to all trailing cash capex for equipment and capitalized software.")],
    },
    sotp: {
      services_revenue_share: [L("服务占集团营收", "Services share of revenue"), "%", 1, 95],
      service_margin: [L("假设服务营业利润率", "Assumed services operating margin"), "%", 1, 95],
      network_multiple: [L("支付网络 EV／EBIT", "Network EV/EBIT"), "×", 1, 150],
      service_multiple: [L("增值服务 EV／EBIT", "Services EV/EBIT"), "×", 1, 150],
    },
    forward: {
      ev_ebit_multiple: [L("假设 EV／EBIT", "Selected EV/EBIT"), "×", 1, 150],
      ev_fcff_multiple: [L("假设 EV／FCFF", "Selected EV/FCFF"), "×", 1, 150],
    },
    pe: {
      y1_net_interest: [L("首年净利息费用", "Year 1 net interest expense"), "USDm", -10000, 30000],
      pe_multiple: [L("假设前瞻 P/E", "Selected forward P/E"), "×", 1, 150],
    },
  };
  const metricNames = {ev_ebit: "EV/EBIT", ev_fcff: "EV/FCFF", pe: "P/E"};
  const settingsKey = (id) => id === "pe" ? "forward" : id;

  function defaultOther(key) {
    const values = {...initialOther[settingsKey(key)].controls};
    if (key === "sotp") values.services_revenue_share = initialOther.sotp.services_revenue_share;
    return values;
  }
  for (const key of ["epv", "sotp", "forward", "pe"]) otherDrafts[key] = defaultOther(key);

  function personalOutputs(result) {
    const settings = otherDrafts[selected];
    const computed = engine.other(selected, data.baseline, {...settings, reference_price: quoteInfo().price}, null, dcfDraft);
    if (!computed || computed.status === "invalid") throw new Error("invalid method");
    const items = [];
    if (selected === "epv") {
      items.push(cards([
        [L("按维护支出计算的每股 EPV", "Worksheet EPV per share"), usd(computed.per_share), true],
        [L("正常化所有者收益 · USDm", "Normalized owner earnings · USDm"), fmt(computed.normalized_cash)],
        [L("零增长经营价值 · USDm", "Zero-growth enterprise value · USDm"), fmt(computed.enterprise_value)],
      ]));
      items.push(table([
        L("项目", "Component"), L("金额（百万美元）", "USD millions"),
      ], [
        [tr(L("过去十二个月正常化 EBIT", "Trailing normalized EBIT")), fmt(computed.normalized_ebit)],
        ["NOPAT", fmt(computed.nopat)],
        ["D&A", fmt(computed.da)],
        [tr(L("维持性资本开支", "Maintenance capex")), fmt(computed.maintenance_capex)],
        [tr(L("正常化所有者收益", "Normalized owner earnings")), fmt(computed.normalized_cash)],
        [tr(L("普通股资本桥", "Common-equity bridge")), fmt(computed.bridge)],
      ]));
    } else if (selected === "sotp") {
      items.push(cards([
        [L("条件性每股价值", "Conditional value per share"), usd(computed.per_share), true],
        [L("合计经营价值 · USDm", "Enterprise value · USDm"), fmt(computed.enterprise_value)],
        [L("集团 EBIT · USDm", "Group EBIT · USDm"), fmt(computed.group_ebit)],
      ]));
      items.push(table([
        L("收入分类", "Revenue category"), L("首年收入 · USDm", "Y1 revenue · USDm"), L("营业利润率", "Operating margin"),
        "EBIT · USDm", "EV/EBIT", "EV · USDm",
      ], [
        [L("支付网络", "Payment network"), computed.network],
        [L("增值服务", "Value-added services"), computed.services],
      ].map(([label, row]) => [tr(label), fmt(row.revenue), pct(row.margin), fmt(row.ebit), multiple(row.multiple), fmt(row.ev)]),
      {wide: true, caption: L("条件性分拆，与集团 EBIT 对账", "Conditional split, reconciled to group EBIT")}));
    } else {
      const keys = selected === "pe" ? ["pe"] : ["ev_ebit", "ev_fcff"];
      const drivers = {
        ev_ebit: [L("首年 EBIT", "Year 1 EBIT"), computed.y1_ebit, fmt],
        ev_fcff: [L("首年 FCFF", "Year 1 FCFF"), computed.y1_fcff, fmt],
        pe: [L("首年正常化每股盈利（模型普通股股数）", "Year 1 normalized EPS (model common shares)"), computed.y1_eps, usd],
      };
      items.push(cards(keys.map((key, index) => [
        L("调整后 " + metricNames[key] + " · USD／股", "Adjusted " + metricNames[key] + " · USD/share"),
        usd(computed.chosen_values_per_share[key]), index === 0,
      ])));
      items.push(table([
        L("方法", "Method"), L("首年分母", "Year 1 denominator"), L("历史报价隐含", "Implied by historical quote"),
        L("Visa 对照", "Visa comparison"), L("所选假设倍数", "Selected multiple"), "USD/share",
      ], keys.map((key) => [
        metricNames[key],
        tr(drivers[key][0]) + " " + drivers[key][2](drivers[key][1]),
        multiple(computed[key]), multiple(initialOther.peer?.[key]), multiple(settings[key + "_multiple"]),
        usd(computed.chosen_values_per_share[key]),
      ]), {wide: true, caption: L("两家公司首年分母与同日市场倍数", "Year 1 denominators and same-date market multiples")}));
      const rangeInputs = initialOther.forward.assumed_multiple_ranges;
      if (rangeInputs) {
        items.push(table([
          L("方法", "Method"), L("倍数假设区间", "Assumed multiple range"), L("条件性每股区间", "Conditional value per share"),
        ], keys.map((key) => {
          const range = computed.implied_values_per_share?.[key] ?? rangeInputs[key].map((bound) => engine.other(selected, data.baseline, {
            ...settings, reference_price: quoteInfo().price, [key + "_multiple"]: bound,
          }, null, dcfDraft).chosen_values_per_share[key]);
          return [metricNames[key], rangeInputs[key].map(multiple).join(" – "), range.map(usd).join(" – ")];
        })));
      }
      if (initialOther.peer) {
        const notes = el("div", undefined, "val-block");
        notes.append(el("h4", "Visa · " + tr(L("同业参照", "Peer reference"))));
        notes.append(el("p", tr(initialOther.peer.interpretation)));
        const peerLinks = el("div", undefined, "val-sources");
        for (const [key, label] of [
          ["filing_url", L("Visa 财报", "Visa filing")], ["quote_url", L("Visa 历史报价", "Visa historical quote")],
          ["guidance_url", L("Visa 业绩及管理层指引", "Visa earnings and management outlook")],
        ]) {
          if (initialOther.peer[key]) peerLinks.append(putLink(initialOther.peer[key], label));
        }
        notes.append(peerLinks);
        items.push(notes);
      }
    }
    const interpretation = initialOther[settingsKey(selected)].interpretation;
    result.replaceChildren(el("p", tr(interpretation), "val-comparison-line"), ...items);
  }

  const invalidFields = {};
  const sharedInputs = {
    epv: ["tax"],
    sotp: ["y1_growth", "y1_opm"],
    forward: ["y1_growth", "y1_opm", "tax", "da_rate", "capex_rate", "nwc_rate"],
    pe: ["y1_growth", "y1_opm", "tax"],
  };
  let controlsMount, resultMount;

  function recompute() {
    if (invalidFields[selected]?.size) {
      invalid(resultMount);
      return;
    }
    try {
      if (selected === "dcf") showDcf(resultMount);
      else {
        const missing = sharedInputs[selected].filter(id => invalidFields.dcf?.has(id));
        if (missing.length) {
          resultMount.replaceChildren(el("p", tr(L("请在 DCF 工作表修正以下共用假设：", "Correct these shared inputs in the DCF worksheet: ")) +
            missing.map(id => tr(dcfFields[id][0])).join(tr(L("、", ", "))), "val-guard"));
        } else personalOutputs(resultMount);
      }
    } catch (error) {
      invalid(resultMount, true);
    }
  }

  function replacePreset(key) {
    dcfDraft = {...data.scenarios[key].assumptions};
    activePreset = key;
    invalidFields.dcf = new Map();
    renderMethod();
  }

  function methodFields() {
    const key = selected;
    const values = selected === "dcf" ? dcfDraft : otherDrafts[key];
    const definitions = selected === "dcf" ? dcfFields : auxiliaryFields[selected];
    const wrapper = el("div", undefined, "val-form-grid");
    if (!invalidFields[key]) invalidFields[key] = new Map();
    for (const [id, def] of Object.entries(definitions)) {
      const value = values[id];
      if (!finite(value)) continue;
      let definition = def;
      if (selected === "dcf" && data.controls[id]) {
        const [min, max] = data.controls[id];
        definition = [def[0], "%", shift(min, 2), shift(max, 2)];
      }
      const control = field(selected + "-" + id, definition, value, (newValue, valid) => {
        if (valid) {
          invalidFields[key].delete(id);
          values[id] = definition[1] === "%" ? shift(newValue, -2) : newValue;
          if (selected === "dcf") {
            activePreset = null;
            controlsMount.querySelectorAll("[data-valuation-preset]").forEach((item) => item.setAttribute("aria-pressed", "false"));
          }
        } else invalidFields[key].set(id, newValue);
        schedule(recompute);
      });
      if (invalidFields[key].has(id)) {
        const input = control.querySelector("input");
        input.value = invalidFields[key].get(id);
        input.setAttribute("aria-invalid", "true");
      }
      wrapper.append(control);
    }
    return wrapper;
  }

  function renderMethod() {
    const spec = methods[selected];
    const instruction = el("div");
    instruction.append(el("h3", tr(spec.label)), el("p", tr(spec.rationale)));
    const actions = el("div", undefined, "val-bars");
    if (selected === "dcf") {
      for (const [key, name] of Object.entries(presetNames)) {
        const option = button(name, () => replacePreset(key));
        option.dataset.valuationPreset = key;
        option.setAttribute("aria-pressed", String(activePreset === key));
        actions.append(option);
      }
    }
    actions.append(button(L("恢复默认参数", "Reset inputs"), () => {
      if (selected === "dcf") replacePreset("base");
      else {
        otherDrafts[selected] = defaultOther(selected);
        invalidFields[selected] = new Map();
        renderMethod();
      }
    }));
    if (selected !== "dcf") {
      actions.append(button(L("去 DCF 调整共用假设", "Edit shared DCF assumptions"), () => { methodTabs.querySelector('[data-method="dcf"]').click(); }));
    }
    instruction.append(actions);
    const form = el("div", undefined, "val-block");
    form.append(el("h4", tr(L("可编辑假设", "Editable assumptions"))), methodFields());
    controlsMount.replaceChildren(instruction, el("div", tr(spec.formula), "val-formula"), form);
    recompute();
  }

  const methodTabs = document.getElementById("method-tabs");
  methodTabs.addEventListener("click", (event) => {
    const tab = event.target.closest("[data-method]");
    if (!tab || !Object.hasOwn(methods, tab.dataset.method)) return;
    selected = tab.dataset.method;
    renderMethod();
  });

  function render() {
    lang = document.documentElement.lang.startsWith("en") ? 1 : 0;
    const lab = el("section", undefined, "val-lab");
    controlsMount = el("div", undefined, "val-analysis");
    resultMount = el("div", undefined, "val-result");
    resultMount.id = "valuation-result";
    const interfaceNode = el("div", undefined, "val-interface");
    interfaceNode.append(controlsMount, resultMount);
    lab.append(interfaceNode);
    mount.replaceChildren(lab, facts());
    renderMethod();
  }

  render();
  const languageObserver = new MutationObserver(() => {
    const newLanguage = document.documentElement.lang.startsWith("en") ? 1 : 0;
    if (newLanguage !== lang) render();
  });
  languageObserver.observe(document.documentElement, {attributeFilter: ["lang"]});
})();
