/* Deterministic fixed-point arithmetic for the public case exercises. */
(() => {
  "use strict";

  const digits = 24;
  const scale = 10n ** BigInt(digits);
  const hundred = 100n;
  const product = (a, b) => a * b / scale;
  const quotient = (a, b) => {
    if (!b) throw new RangeError("denominator");
    return a * scale / b;
  };
  const percent = (value) => value / hundred;
  const abs = (value) => value < 0n ? -value : value;

  function fixed(value) {
    const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))$/u.exec(String(value));
    if (!match) throw new RangeError("decimal");
    const [, sign, whole, decimal, fraction] = match;
    return (sign === "-" ? -1n : 1n) * (
      BigInt(whole ?? "0") * scale + BigInt((decimal ?? fraction ?? "").slice(0, digits).padEnd(digits, "0"))
    );
  }

  function perAds(v) {
    const wacc = percent(v.wacc), perpetuity = percent(v.terminal_growth);
    const fcffPerMargin = product(scale - percent(v.tax), percent(v.conversion));
    if (wacc <= perpetuity || v.ads <= 0n || v.fx <= 0n || fcffPerMargin <= 0n) {
      throw new RangeError("dcf_rates");
    }
    let revenue = v.revenue, discount = scale, revenuePV = 0n;
    const annual = [];
    for (let year = 0; year < 5; year += 1) {
      revenue = product(revenue, scale + percent(v.growth));
      discount = product(discount, scale + wacc);
      revenuePV += quotient(revenue, discount);
      annual.push(revenue);
    }
    const terminalPV = quotient(
      quotient(product(revenue, scale + perpetuity), wacc - perpetuity), discount
    );
    const operatingPV = revenuePV + terminalPV;
    const equityUnits = product(v.ads, v.fx);
    const margin = percent(v.margin);
    return {
      per_ads: quotient(product(operatingPV, product(margin, fcffPerMargin)) + v.net_cash, equityUnits),
      implied_margin: hundred * quotient(product(v.price, equityUnits) - v.net_cash, product(operatingPV, fcffPerMargin)),
      y1_revenue: annual[0], y5_revenue: annual[4],
      y1_fcff: product(annual[0], product(margin, fcffPerMargin)),
      y5_fcff: product(annual[4], product(margin, fcffPerMargin)),
      terminal_share: hundred * quotient(terminalPV, operatingPV)
    };
  }

  const models = {
    segment(v) {
      const gross = product(v.revenue, percent(v.gross_margin));
      return {gross_profit: gross, profit: gross - v.expenses, breakeven_margin: hundred * quotient(v.expenses, v.revenue)};
    },
    cash_capitalization(v) {
      const cash = v.operating_cash - v.ppe - v.intangibles - v.lease;
      const annualCash = product(cash, v.annual_factor);
      return {period_cash: cash, annual_cash: annualCash, capitalized_cash: annualCash > 0n
        ? quotient(annualCash, percent(v.discount)) : null};
    },
    inventory_cash(v) {
      const daily = v.annual_cost / 365n;
      const starting = product(daily, v.starting_days), ending = product(daily, v.scenario_days);
      return {starting_balance: starting, scenario_balance: ending, cash_release: starting - ending};
    },
    reverse_fcff: perAds,
    dso(v) {
      const daily = quotient(v.revenue, v.period_days);
      const starting = product(daily, v.starting_dso), ending = product(daily, v.scenario_dso);
      return {per_day: daily, base_receivables: starting, scenario_receivables: ending, cash_tied: ending - starting};
    },
  };

  function calculate(kind, entries) {
    const values = Object.fromEntries(Object.entries(entries).map(([key, raw]) => [key, fixed(raw)]));
    return models[kind](values);
  }

  function format(value) {
    if (value === null) return "—";
    const cents = (abs(value) * hundred + scale / 2n) / scale;
    const whole = (cents / hundred).toString().replace(/\B(?=(\d{3})+(?!\d))/gu, ",");
    const fraction = (cents % hundred).toString().padStart(2, "0");
    return (value < 0n && cents ? "−" : "") + whole + "." + fraction;
  }

  if (typeof module !== "undefined" && module.exports) module.exports = {calculate, format};
  if (typeof document === "undefined") return;

  const lang = () => document.documentElement.lang === "en" ? "en" : "zh";
  const boards = [...document.querySelectorAll("[data-model]")];
  function refresh(board) {
    const fields = [...board.querySelectorAll("[data-number]")];
    const outputs = board.querySelectorAll("[data-result]");
    const status = board.querySelector(".lab-error");
    try {
      for (const field of fields) field.setAttribute("aria-invalid", String(!field.validity.valid));
      if (fields.some(field => !field.validity.valid)) throw new RangeError("control");
      const inputs = Object.fromEntries(fields.map(field => [field.dataset.number, field.value]));
      const result = calculate(board.dataset.model, inputs);
      for (const output of outputs) output.textContent = format(result[output.dataset.result]);
      status.hidden = true;
    } catch (error) {
      for (const output of outputs) output.textContent = "—";
      status.textContent = lang() === "en"
        ? "Check the input ranges. For DCF, WACC must exceed terminal growth."
        : "请核对输入范围。DCF 折现率须高于永续增长率。";
      status.hidden = false;
    }
  }

  function setLanguage(language) {
    document.documentElement.lang = language === "en" ? "en" : "zh-CN";
    const name = document.querySelector(".kicker ." + language);
    if (name) document.title = name.textContent + (language === "en" ? " · AI Berkshire" : " · AI 伯克希尔");
    for (const button of document.querySelectorAll("[data-language]")) {
      button.setAttribute("aria-pressed", String(button.dataset.language === language));
    }
    for (const link of document.querySelectorAll("[data-home-link]")) {
      const fragment = link.getAttribute("href").includes("#cases") ? "#cases" : "";
      link.href = "../../index.html" + (language === "en" ? "?lang=en" : "") + fragment;
    }
    boards.forEach(refresh);
  }

  for (const button of document.querySelectorAll("[data-language]")) {
    button.addEventListener("click", () => setLanguage(button.dataset.language));
  }
  for (const board of boards) {
    board.addEventListener("input", () => refresh(board));
    board.querySelector("[data-reset]").addEventListener("click", () => {
      for (const field of board.querySelectorAll("[data-number]")) field.value = field.defaultValue;
      refresh(board);
    });
  }
  setLanguage(new URLSearchParams(window.location.search).get("lang") === "en" ? "en" : "zh");
})();
