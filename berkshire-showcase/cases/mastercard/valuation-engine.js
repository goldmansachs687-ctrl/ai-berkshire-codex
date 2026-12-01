/* Public Mastercard research valuation. Use fixed-point BigInt for browser finance. */
(() => {
  "use strict";

  const PRECISION = 24;
  const ONE = 10n ** BigInt(PRECISION);
  const ZERO = 0n;
  const abs = (number) => number < ZERO ? -number : number;
  const minimum = (a, b) => a < b ? a : b;
  const multiply = (a, b) => a * b / ONE;
  const divide = (a, b) => a * ONE / b;

  function fixed(input) {
    const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))$/u.exec(String(input).trim());
    if (!match) throw new RangeError("invalid_decimal");
    const [, sign, whole, decimal, fraction] = match;
    const tail = (decimal ?? fraction ?? "").slice(0, PRECISION).padEnd(PRECISION, "0");
    return (sign === "-" ? -1n : 1n) * (BigInt(whole ?? "0") * ONE + BigInt(tail));
  }

  function output(number) {
    const value = abs(number);
    const fraction = (value % ONE).toString().padStart(PRECISION, "0").replace(/0+$/u, "");
    return (number < ZERO ? "-" : "") + (value / ONE).toString() + (fraction ? "." + fraction : "");
  }

  function serialize(value) {
    if (typeof value === "bigint") return output(value);
    if (Array.isArray(value)) return value.map(serialize);
    if (value && typeof value === "object") {
      return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, serialize(item)]));
    }
    return value;
  }

  function readRates(row) {
    return Object.fromEntries(Object.entries(row).map(([key, value]) => [key, fixed(value)]));
  }

  function interpolate(start, end, index, distance) {
    return start + (end - start) * BigInt(index) / BigInt(distance);
  }

  function operatingYear(priorRevenue, priorNwc, growth, opm, a) {
    const revenue = multiply(priorRevenue, ONE + growth);
    const ebit = multiply(revenue, opm);
    const nopat = multiply(ebit, ONE - a.tax);
    const da = multiply(revenue, a.da_rate);
    const capex = multiply(revenue, a.capex_rate);
    const deltaNwc = multiply(revenue, a.nwc_rate) - priorNwc;
    return {revenue_growth: growth, revenue, opm, ebit, nopat, da, capex, delta_nwc: deltaNwc,
      fcff: nopat + da - capex - deltaNwc};
  }

  function calculateDcf(baseline, assumptions) {
    const a = readRates(assumptions);
    const shareCount = fixed(baseline.shares);
    const netCash = fixed(baseline.net_cash);
    let revenue = fixed(baseline.revenue);
    const g = a.terminal_growth;
    if (shareCount <= ZERO || revenue <= ZERO || a.wacc <= g || g < ZERO ||
        a.terminal_roic <= g) {
      throw new RangeError("invalid_dcf_rates");
    }
    for (const growth of [a.y1_growth, a.y5_growth, a.y10_growth]) {
      if (growth <= -ONE) throw new RangeError("invalid_growth");
    }
    for (const ratio of [a.y1_opm, a.y10_opm, a.tax, a.da_rate, a.capex_rate, a.nwc_rate]) {
      if (ratio < ZERO || ratio > ONE) throw new RangeError("invalid_operating_rates");
    }
    const years = [];
    let priorNwc = fixed(baseline.nwc);
    let pvCash = ZERO;
    let discount = ONE;
    for (let year = 1; year <= 10; year += 1) {
      const revenueGrowth = year <= 5
        ? interpolate(a.y1_growth, a.y5_growth, year - 1, 4)
        : interpolate(a.y5_growth, a.y10_growth, year - 5, 5);
      const opm = interpolate(a.y1_opm, a.y10_opm, year - 1, 9);
      const row = operatingYear(revenue, priorNwc, revenueGrowth, opm, a);
      discount = multiply(discount, ONE + a.wacc);
      const pvFcf = divide(row.fcff, discount);
      pvCash += pvFcf;
      years.push({year, ...row, pv_fcff: pvFcf});
      revenue = row.revenue;
      priorNwc += row.delta_nwc;
    }
    const terminalNopat = multiply(years[9].nopat, ONE + g);
    const impliedTerminalCash = multiply(terminalNopat, ONE - divide(g, a.terminal_roic));
    const cappedTerminalCash = multiply(years[9].fcff, ONE + g);
    const terminalCash = minimum(impliedTerminalCash, cappedTerminalCash);
    if (terminalCash <= ZERO) throw new RangeError("non_positive_terminal_cash");
    const terminalValue = divide(terminalCash, a.wacc - g);
    const pvTerminal = divide(terminalValue, discount);
    const enterpriseValue = pvCash + pvTerminal;
    const equityValue = enterpriseValue + netCash;
    return {
      assumptions: a, years, pv_fcff: pvCash, pv_terminal: pvTerminal, terminal_fcff: terminalCash,
      terminal_nopat: terminalNopat, terminal_roic_cash: impliedTerminalCash,
      terminal_cash_cap: cappedTerminalCash, terminal_capped: cappedTerminalCash < impliedTerminalCash,
      terminal_uncapped: cappedTerminalCash, terminal_cap: impliedTerminalCash, terminal_value: terminalValue,
      terminal_share: enterpriseValue > ZERO ? divide(pvTerminal, enterpriseValue) : null,
      enterprise_value: enterpriseValue, net_cash: netCash, equity_value: equityValue,
      per_share: divide(equityValue, shareCount)
    };
  }

  function dcf(baseline, assumptions) {
    return serialize(calculateDcf(baseline, assumptions));
  }

  function reverse(baseline, assumptions, target, anchor, minGrowth, maxGrowth) {
    if (anchor !== "y1_growth" && anchor !== "y5_growth") throw new RangeError("invalid_anchor");
    const price = fixed(target);
    if (price <= ZERO) throw new RangeError("invalid_price");
    let left = fixed(minGrowth);
    let right = fixed(maxGrowth);
    const evaluate = (growth) => calculateDcf(baseline, {...assumptions, [anchor]: output(growth)});
    const first = evaluate(left).per_share;
    const last = evaluate(right).per_share;
    if (price < first || price > last) {
      return {status: "out_of_range", min_price: output(first), max_price: output(last)};
    }
    for (let iteration = 0; iteration < 90 && right - left > 1n; iteration += 1) {
      const mid = (left + right) / 2n;
      if (evaluate(mid).per_share < price) left = mid;
      else right = mid;
    }
    const solvedLeft = evaluate(left);
    const solvedRight = evaluate(right);
    const useLeft = abs(solvedLeft.per_share - price) <= abs(solvedRight.per_share - price);
    const growth = useLeft ? left : right;
    const solved = useLeft ? solvedLeft : solvedRight;
    return serialize({
      status: "solved", key: anchor, growth, per_share: solved.per_share,
      y1_growth: solved.years[0].revenue_growth, y5_growth: solved.years[4].revenue_growth,
      y1_revenue: solved.years[0].revenue, y5_revenue: solved.years[4].revenue,
      y1_opm: solved.years[0].opm, y5_opm: solved.years[4].opm,
      y1_fcff: solved.years[0].fcff, y5_fcff: solved.years[4].fcff,
    });
  }

  function matrix(baseline, assumptions, waccs, terminalGrowths) {
    return waccs.map((wacc) => terminalGrowths.map((terminal_growth) => {
      try {
        return dcf(baseline, {...assumptions, wacc, terminal_growth}).per_share;
      } catch (error) {
        if (!(error instanceof RangeError)) throw error;
        return null;
      }
    }));
  }

  function other(method, baseline, settings, currentDcf, assumptions) {
    const inputs = readRates(settings);
    const bridge = fixed(baseline.net_cash);
    const shares = fixed(baseline.shares);
    const tax = fixed(assumptions.tax);
    const quote = inputs.reference_price;
    if (shares <= ZERO || tax < ZERO || tax >= ONE) throw new RangeError("invalid_operating_rates");

    if (method === "epv") {
      const rate = inputs.discount_rate;
      const maintenance = inputs.maintenance_capex;
      if (rate <= ZERO || rate >= ONE || maintenance < ZERO) throw new RangeError("invalid_epv_inputs");
      const ebit = fixed(baseline.ebit);
      const nopat = multiply(ebit, ONE - tax);
      const da = fixed(baseline.da);
      const cash = nopat + da - maintenance;
      if (cash <= ZERO) throw new RangeError("non_positive_owner_earnings");
      const enterpriseValue = divide(cash, rate);
      return serialize({normalized_ebit: ebit, nopat, da, normalized_cash: cash, bridge, tax,
        discount_rate: rate, maintenance_capex: maintenance, enterprise_value: enterpriseValue,
        per_share: divide(enterpriseValue + bridge, shares)});
    }
    let year = currentDcf?.years[0];
    if (!year) {
      const rates = readRates(assumptions);
      year = serialize(operatingYear(fixed(baseline.revenue), fixed(baseline.nwc), rates.y1_growth, rates.y1_opm, rates));
    }
    const groupEbit = fixed(year.ebit);
    if (method === "sotp") {
      const share = inputs.services_revenue_share;
      const margin = inputs.service_margin;
      if (share <= ZERO || share >= ONE || margin <= ZERO || margin >= ONE ||
          inputs.network_multiple <= ZERO || inputs.service_multiple <= ZERO) {
        throw new RangeError("invalid_sotp_inputs");
      }
      const revenue = fixed(year.revenue);
      const servicesRevenue = multiply(revenue, share);
      const networkRevenue = revenue - servicesRevenue;
      const servicesEbit = multiply(servicesRevenue, margin);
      const networkEbit = groupEbit - servicesEbit;
      if (networkEbit <= ZERO || networkEbit >= networkRevenue) throw new RangeError("invalid_network_margin");
      const netValue = multiply(networkEbit, inputs.network_multiple);
      const svcValue = multiply(servicesEbit, inputs.service_multiple);
      const enterpriseValue = netValue + svcValue;
      return serialize({
        group_ebit: groupEbit, enterprise_value: enterpriseValue, bridge,
        services_revenue_share: share, per_share: divide(enterpriseValue + bridge, shares),
        network: {revenue: networkRevenue, ebit: networkEbit, margin: divide(networkEbit, networkRevenue),
          multiple: inputs.network_multiple, ev: netValue},
        services: {revenue: servicesRevenue, ebit: servicesEbit, margin, multiple: inputs.service_multiple, ev: svcValue}
      });
    }
    if (method !== "forward" && method !== "pe") throw new RangeError("invalid_method");
    const interest = inputs.y1_net_interest;
    const income = multiply(groupEbit - interest, ONE - tax);
    const eps = divide(income, shares);
    const fcff = fixed(year.fcff);
    if (method === "pe" ? eps <= ZERO || inputs.pe_multiple <= ZERO :
        groupEbit <= ZERO || fcff <= ZERO || inputs.ev_ebit_multiple <= ZERO || inputs.ev_fcff_multiple <= ZERO) {
      throw new RangeError("invalid_forward_inputs");
    }
    const marketCap = quote === undefined ? null : multiply(quote, shares);
    const marketEv = marketCap === null ? null : marketCap - bridge;
    const valueAt = {
      ev_ebit: (multiple) => divide(multiply(groupEbit, multiple) + bridge, shares),
      ev_fcff: (multiple) => divide(multiply(fcff, multiple) + bridge, shares),
      pe: (multiple) => multiply(eps, multiple)
    };
    const chosen = {};
    const ranges = {};
    for (const [key, value] of Object.entries(valueAt)) {
      chosen[key] = value(inputs[key + "_multiple"]);
      const low = inputs[key + "_low"];
      const high = inputs[key + "_high"];
      if (low !== undefined && high !== undefined) ranges[key] = [value(low), value(high)];
    }
    return serialize({
      y1_ebit: groupEbit, y1_fcff: fcff, y1_net_interest: interest, y1_net_income: income, y1_eps: eps,
      market_ev: marketEv, market_cap: marketCap, ev_ebit: marketEv === null || groupEbit <= ZERO ? null : divide(marketEv, groupEbit),
      ev_fcff: marketEv === null || fcff <= ZERO ? null : divide(marketEv, fcff), pe: quote === undefined || eps <= ZERO ? null : divide(quote, eps),
      chosen_values_per_share: chosen, per_share: chosen.pe,
      implied_values_per_share: Object.keys(ranges).length ? ranges : null
    });
  }

  const api = {dcf, reverse, matrix, other};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof document !== "undefined") globalThis.MastercardValuation = api;
})();
