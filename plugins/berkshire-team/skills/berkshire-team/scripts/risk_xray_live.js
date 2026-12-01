/* Exact fixed-FX portfolio repricing. Number is used for SVG coordinates only. */
(() => {
  "use strict";

  const scenarios = [
    ["bear", "保守值"], ["first_tier", "一档线"], ["base", "基准值"], ["bull", "顺利值"],
  ];
  const zero = { n: 0n, d: 1n };
  const hundred = { n: 100n, d: 1n };
  const eighteen = { n: 18n, d: 1n };

  function fraction(n, d = 1n) {
    if (d === 0n) throw new Error("不能除以零");
    if (n === 0n) return zero;
    if (d < 0n) [n, d] = [-n, -d];
    let first = n < 0n ? -n : n;
    let second = d;
    while (second !== 0n) [first, second] = [second, first % second];
    return { n: n / first, d: d / first };
  }

  function decimal(value) {
    const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:e([+-]?\d+))?$/i.exec(String(value).trim());
    if (!match) throw new Error("需要有效的十进制数字");
    const tail = match[3] ?? match[4] ?? "";
    const digits = BigInt((match[2] ?? "0") + tail);
    const scale = BigInt(tail.length) - BigInt(match[5] ?? "0");
    if (scale > 1000n || scale < -1000n) throw new Error("数字超出计算范围");
    const n = match[1] === "-" ? -digits : digits;
    return scale >= 0n ? fraction(n, 10n ** scale) : fraction(n * 10n ** -scale);
  }

  const add = (a, b) => fraction(a.n * b.d + b.n * a.d, a.d * b.d);
  const subtract = (a, b) => fraction(a.n * b.d - b.n * a.d, a.d * b.d);
  const multiply = (a, b) => fraction(a.n * b.n, a.d * b.d);
  const divide = (a, b) => fraction(a.n * b.d, a.d * b.n);
  const compare = (a, b) => a.n * b.d - b.n * a.d;
  const maximum = (a, b) => compare(a, b) >= 0n ? a : b;
  const minimum = (a, b) => compare(a, b) <= 0n ? a : b;
  const percentage = (value, nav) => multiply(divide(value, nav), hundred);

  function roundedInteger(value, places) {
    const n = value.n < 0n ? -value.n : value.n;
    const scaled = n * 10n ** BigInt(places);
    let result = scaled / value.d;
    const rest = scaled % value.d;
    // Match Decimal formatting at a half-cent tie.
    if (rest * 2n > value.d || (rest * 2n === value.d && result % 2n === 1n)) result += 1n;
    return result;
  }

  function format(value, places = 2, signed = false, grouped = true) {
    const scaled = roundedInteger(value, places);
    const digits = scaled.toString().padStart(places + 1, "0");
    let whole = places ? digits.slice(0, -places) : digits;
    if (grouped) whole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    const sign = scaled === 0n ? "" : value.n < 0n ? "−" : signed ? "+" : "";
    return sign + whole + (places ? "." + digits.slice(-places) : "");
  }

  function percentageInput(value, places = 2) {
    return format(value, places, false, false).replace(/^−/, "-");
  }

  function prepare(market) {
    const candidates = {};
    for (const [symbol, item] of Object.entries(market.candidates)) {
      const strikes = Object.fromEntries(scenarios.map(([key]) => [key, decimal(item[key])]));
      candidates[symbol] = {
        ...item, price: decimal(item.price), ratesKnown: item.fx_rate != null && decimal(item.fx_rate).n > 0n,
        strikes,
      };
    }
    const positions = {};
    for (const [symbol, item] of Object.entries(market.positions)) {
      positions[symbol] = { ...item, price: decimal(item.price), marketValue: decimal(item.market_value) };
    }
    const nav = decimal(market.nav);
    if (nav.n <= 0n) throw new Error("组合净值须为正");
    return {
      candidates, positions, nav, cash: decimal(market.cash),
      singleCap: decimal(market.single_name_cap_pct),
      sectorCaps: Object.fromEntries(Object.entries(market.sector_caps_pct).map(([key, v]) => [key, decimal(v)])),
    };
  }

  function calculate(book, symbol, rawTarget) {
    const selected = book.candidates[symbol];
    if (!selected) throw new Error("请选择有估值数据的标的");
    const target = decimal(rawTarget);
    if (target.n < 0n || compare(target, hundred) > 0n) throw new Error("拟议仓位须在 0% 至 100% 之间");
    const existing = book.positions[symbol];
    const selectedPrice = existing?.price ?? selected.price;
    const currentValue = existing?.marketValue ?? zero;
    const targetValue = divide(multiply(book.nav, target), hundred);
    const cashAfter = subtract(book.cash, subtract(targetValue, currentValue));
    const sector = existing?.sector_group ?? selected.sector_group;
    const cap = book.sectorCaps[sector];
    let others = zero;
    for (const [peer, holding] of Object.entries(book.positions)) {
      if (peer !== symbol && holding.sector_group === sector) others = add(others, holding.marketValue);
    }
    const projected = percentage(add(others, targetValue), book.nav);
    const issues = [];
    if (compare(target, book.singleCap) > 0n) issues.push("single_name_cap");
    if (!cap) issues.push("unknown_sector_cap");
    else if (compare(projected, cap) > 0n) issues.push("sector_cap");
    if (cashAfter.n < 0n) issues.push("insufficient_cash");
    if (!selected.ratesKnown) issues.push("missing_fx");
    const canPreview = cashAfter.n >= 0n && selected.ratesKnown;

    let worstBefore = zero;
    let worstAfter = canPreview ? zero : null;
    const values = scenarios.map(([key, label]) => {
      let beforeChange = zero;
      let selectedBefore = zero;
      for (const [held, position] of Object.entries(book.positions)) {
        const strike = book.candidates[held].strikes[key];
        const swing = divide(multiply(position.marketValue, subtract(strike, position.price)), position.price);
        beforeChange = add(beforeChange, swing);
        if (held === symbol) selectedBefore = swing;
      }
      const beforeDrawdown = maximum(zero, percentage(subtract(zero, beforeChange), book.nav));
      worstBefore = maximum(worstBefore, beforeDrawdown);
      const before = { nav: add(book.nav, beforeChange), drawdown: beforeDrawdown, contribution: selectedBefore };
      if (!canPreview) return { key, label, before, after: null };
      const selectedAfter = divide(multiply(targetValue, subtract(selected.strikes[key], selectedPrice)), selectedPrice);
      const afterChange = add(subtract(beforeChange, selectedBefore), selectedAfter);
      const afterDrawdown = maximum(zero, percentage(subtract(zero, afterChange), book.nav));
      worstAfter = maximum(worstAfter, afterDrawdown);
      const after = { nav: add(book.nav, afterChange), drawdown: afterDrawdown, contribution: selectedAfter };
      return { key, label, before, after };
    });
    return {
      allowed: issues.length === 0, issues, cap, projected, sector, cashAfter,
      currentPct: percentage(currentValue, book.nav),
      beforeSector: percentage(add(others, currentValue), book.nav),
      values, worstBefore, worstAfter,
      drawdownDelta: worstAfter === null ? null : subtract(worstAfter, worstBefore),
    };
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { prepare, calculate, decimal, format };
  if (typeof document === "undefined") return;
  const root = document.currentScript.closest("[data-risk-live]");
  const query = (name) => root.querySelector(`[data-live-${name}]`);
  const market = JSON.parse(query("market").textContent);
  const english = market.language === "en";
  const englishLabels = {
    "保守值": "Bear", "一档线": "Tier 1", "基准值": "Base", "顺利值": "Bull",
    "当前": "Current", "拟议": "Proposed", "其他赛道": "Other sectors",
    "限额检查通过": "Within limits",
    "不能除以零": "Division by zero",
    "需要有效的十进制数字": "Enter a valid number",
    "数字超出计算范围": "Number is out of range",
    "组合净值须为正": "Portfolio NAV must be positive",
    "请选择有估值数据的标的": "Select a security with valuation data",
    "拟议仓位须在 0% 至 100% 之间": "Enter a weight between 0% and 100%",
  };
  const text = (value) => english ? englishLabels[value] ?? value : value;
  const status = query("status");
  const select = query("symbol");
  const slider = query("slider");
  const amount = query("target");
  const unit = market.base_currency;
  const chart = query("chart");
  const visuals = query("visuals");
  const svgNamespace = chart.namespaceURI;
  const money = (value) => `${format(value)} ${unit}`;
  const signedMoney = (value) => `${format(value, 2, true)} ${unit}`;
  const percent = (value) => `${format(value)}%`;
  const sectorName = (group) => market.sector_labels[group] ?? text("其他赛道");
  let book;

  function svgNode(parent, tag, attributes, value) {
    const node = document.createElementNS(svgNamespace, tag);
    for (const [key, attribute] of Object.entries(attributes)) node.setAttribute(key, attribute);
    if (value !== undefined) node.textContent = value;
    parent.appendChild(node);
    return node;
  }

  function drawChart(result) {
    chart.querySelector("g")?.remove();
    const layer = svgNode(chart, "g", {});
    const marks = result.values.flatMap((row) => row.after ? [row.before.nav, row.after.nav] : [row.before.nav]);
    const low = marks.reduce(minimum, book.nav);
    const high = marks.reduce(maximum, book.nav);
    const span = subtract(high, low);
    const padding = span.n === 0n ? multiply(book.nav, decimal("0.02")) : multiply(span, decimal("0.08"));
    const start = maximum(zero, subtract(low, padding));
    const end = add(high, padding);
    const range = subtract(end, start);
    const left = 68;
    const width = 440;
    const pixel = (v) => left + Number(roundedInteger(multiply(divide(subtract(v, start), range), decimal(width)), 0));
    for (let index = 0; index <= 4; index += 1) {
      const point = add(start, divide(multiply(range, decimal(index)), decimal(4)));
      const x = pixel(point);
      svgNode(layer, "line", { x1: x, y1: 12, x2: x, y2: 257, class: "live-grid" });
      svgNode(layer, "text", { x, y: 276, "text-anchor": "middle", "font-size": 10 }, format(point));
    }
    const axisLabel = english ? `Scenario NAV (${unit})` : `情景净值（${unit}）`;
    svgNode(layer, "text", { x: 288, y: 296, "text-anchor": "middle", "font-size": 11 }, axisLabel);

    result.values.forEach((row, index) => {
      const y = 25 + index * 60;
      const scenario = text(row.label);
      svgNode(layer, "text", { x: 5, y: y + 17, "font-size": 13, "data-scenario-label": row.key }, scenario);
      [[row.before, "current", "当前", y], [row.after, "proposed", "拟议", y + 18]].forEach(([state, type, label, level]) => {
        if (!state) return;
        const bar = svgNode(layer, "rect", {
          x: left, y: level, width: Math.max(1, pixel(state.nav) - left),
          height: 11, rx: 2, class: `live-${type}`, [`data-live-${type}-bar`]: row.key,
        });
        const description = english ? `${text(label)} NAV` : `${label}净值`;
        svgNode(bar, "title", {}, `${scenario} · ${description} ${money(state.nav)}`);
        svgNode(layer, "text", { x: left + width + 12, y: level + 9, "font-size": 12 }, money(state.nav));
      });
    });
    visuals.dataset.blocked = String(!result.allowed);
  }

  function drawTable(result) {
    const table = query("table");
    table.replaceChildren(...result.values.map((item) => {
      const row = document.createElement("tr");
      row.dataset.scenario = item.key;
      const values = [
        text(item.label), money(item.before.nav), item.after ? money(item.after.nav) : "—", percent(item.before.drawdown),
        item.after ? percent(item.after.drawdown) : "—",
        `${signedMoney(item.before.contribution)} → ${item.after ? signedMoney(item.after.contribution) : "—"}`,
      ];
      values.forEach((value, index) => {
        const cell = document.createElement(index ? "td" : "th");
        if (!index) cell.scope = "row";
        cell.textContent = value;
        row.appendChild(cell);
      });
      return row;
    }));
  }

  function refresh() {
    try {
      const candidate = market.candidates[select.value];
      const result = calculate(book, select.value, amount.value);
      const sector = sectorName(result.sector);
      const labels = english ? {
        single_name_cap: `Above the ${percent(book.singleCap)} single-name cap`,
        sector_cap: `Above the ${result.cap && percent(result.cap)} cap for ${sector}`,
        unknown_sector_cap: "No sector cap specified",
        insufficient_cash: "Insufficient cash",
        missing_fx: `No explicit rate for ${candidate.currency} to ${unit}`,
      } : {
        single_name_cap: `超过单票上限 ${percent(book.singleCap)}`,
        sector_cap: `超过${sector}上限 ${result.cap && percent(result.cap)}`,
        unknown_sector_cap: "缺少赛道限额",
        insufficient_cash: "现金不足",
        missing_fx: `缺少 ${candidate.currency} 至 ${unit} 的显式汇率`,
      };
      status.dataset.status = result.allowed ? "allowed" : "blocked";
      const blocked = english ? "Blocked" : "拦截";
      status.textContent = result.allowed ? text("限额检查通过") :
        `${blocked} · ${result.issues.map((key) => labels[key]).join(english ? "; " : "；")}`;
      const cashText = result.issues.includes("missing_fx") ? "—" : money(result.cashAfter);
      const exposure = `${percent(result.beforeSector)} → ${percent(result.projected)}`;
      query("context").textContent = english ?
        `Current weight ${percent(result.currentPct)} · ${sector} exposure ${exposure} · Proposed cash ${cashText}` :
        `当前仓位 ${percent(result.currentPct)} · ${sector}暴露 ${exposure} · 拟议现金 ${cashText}`;
      query("before").textContent = percent(result.worstBefore);
      query("after").textContent = result.worstAfter === null ? "—" : percent(result.worstAfter);
      const delta = result.drawdownDelta;
      const deltaField = query("delta");
      deltaField.textContent = delta === null ? "—" : `${format(delta, 2, true)} ${english ? "pp" : "个百分点"}`;
      deltaField.dataset.direction = delta?.n > 0n ? "loss" : delta?.n < 0n ? "gain" : "";
      const bear = result.values[0];
      query("contribution").textContent = `${signedMoney(bear.before.contribution)} → ${bear.after ? signedMoney(bear.after.contribution) : "—"}`;
      drawChart(result);
      drawTable(result);
      for (const key of ["metrics", "visuals", "table-wrap"]) query(key).hidden = false;
    } catch (error) {
      status.dataset.status = "blocked";
      status.textContent = `${english ? "Blocked" : "拦截"} · ${text(error.message)}`;
      query("context").textContent = "";
      for (const key of ["metrics", "visuals", "table-wrap"]) query(key).hidden = true;
    }
  }

  function syncSlider() {
    try {
      slider.value = percentageInput(maximum(zero, minimum(eighteen, decimal(amount.value))));
    } catch {
      // Keep the thumb in place while the user edits the numeric field.
    }
    refresh();
  }

  try {
    book = prepare(market);
    const options = Object.entries(market.candidates).map(([symbol, item]) => {
      const option = document.createElement("option");
      option.value = symbol;
      option.textContent = item.company === symbol ? symbol : `${item.company} · ${symbol}`;
      return option;
    });
    select.replaceChildren(...options);
    select.value = Object.hasOwn(market.candidates, market.selected_symbol) ? market.selected_symbol : options[0].value;
    const holdingWeight = () => percentage(book.positions[select.value]?.marketValue ?? zero, book.nav);
    amount.value = market.target_pct ?? percentageInput(holdingWeight(), 6);
    slider.addEventListener("input", () => { amount.value = slider.value; refresh(); });
    amount.addEventListener("input", syncSlider);
    select.addEventListener("change", () => {
      amount.value = percentageInput(holdingWeight(), 6);
      syncSlider();
    });
    query("controls").hidden = false;
    syncSlider();
  } catch (error) {
    status.dataset.status = "blocked";
    status.textContent = `${english ? "Blocked" : "拦截"} · ${text(error.message)}`;
  }
})();
