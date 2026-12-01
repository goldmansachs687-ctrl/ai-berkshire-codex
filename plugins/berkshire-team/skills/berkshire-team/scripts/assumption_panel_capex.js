function evaluate(model, controls) {
  const refundLosses = model.taxLossRefund ?? true;
  if (typeof refundLosses !== "boolean") throw Error("taxLossRefund 须为布尔值。");
  const afterTax = (ebit, tax) => !refundLosses && ebit < 0 ? ebit : ebit * (1 - tax);
  const rawFadeYears = model.fadeYears ?? 0;
  if (!["number", "string"].includes(typeof rawFadeYears) ||
      (typeof rawFadeYears === "string" && !rawFadeYears.trim())) {
    throw Error("fadeYears 须为 0 至 20 的非负整数。");
  }
  const fadeYears = Number(rawFadeYears);
  if (!Number.isInteger(fadeYears) || fadeYears < 0 || fadeYears > 20) {
    throw Error("fadeYears 须为 0 至 20 的非负整数。");
  }
  const rawRoicCap = model.sanityRoicCap;
  const sanityRoicCap = rawRoicCap == null ? 0.50 : Number(rawRoicCap);
  if (rawRoicCap != null && (typeof rawRoicCap === "boolean" || !(Number.isFinite(sanityRoicCap) && sanityRoicCap > 0))) {
    throw Error("sanityRoicCap 须为正数。");
  }
  const parseIsoDate = (value, label) => {
    if (typeof value !== "string") throw Error(label + " 须为有效的 ISO 日期（YYYY-MM-DD）。");
    const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$/.exec(value);
    if (!m) throw Error(label + " 须为有效的 ISO 日期（YYYY-MM-DD）。");
    const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
    const dt = new Date(Date.UTC(y, mo - 1, d));
    if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) {
      throw Error(label + " 须为有效的 ISO 日期（YYYY-MM-DD）。");
    }
    return Date.UTC(y, mo - 1, d);
  };
  const wacc = Number(controls.wacc ?? controls.rate);
  const g = Number(controls.g ?? model.g ?? 0);
  const coreEbit = controls.core_ebit ?? controls.firstEbit;
  const extraCapex = Number(controls.extra_capex ?? 0);
  const maintCapex = Number(controls.maint_capex ?? controls.maintenance ?? 0);
  const bridgeCredit = Number(controls.liquid_credit ?? controls.bridge_credit ?? model.liquid_credit ?? 1);
  const rows = model.forecast || model.rows || [];
  const roic = Number(model.roic);
  const units = Number(model.equityUnits ?? model.shares);
  const fx = Number(model.fx ?? 1);
  const unitLabel = model.amountUnit || "";
  if (!(wacc > g && g >= 0 && roic > 0 && g <= roic)) {
    throw Error("折现率须高于永续增速，永续增速须介于零和增量投入资本回报率之间。");
  }
  if (!(units > 0 && fx > 0 && rows.length && bridgeCredit >= 0 && bridgeCredit <= 1 && maintCapex >= 0)) {
    throw Error("请核对股数、汇率、预测期、常态维护开支及资本桥计入比例。");
  }
  const ebitMode = model.ebitMode ?? "y1_only";
  if (!["y1_only", "parallel_shift"].includes(ebitMode)) {
    throw Error("ebitMode 须为 y1_only 或 parallel_shift。");
  }
  const rawMaintStart = model.maintStartYear ?? rows.length + 1;
  const maintStart = Number(rawMaintStart);
  if (typeof rawMaintStart === "boolean" || !Number.isInteger(maintStart) || maintStart < 1 || maintStart > rows.length + 1) {
    throw Error("maintStartYear 须为有效的整数年份。");
  }
  const rawExpansionRoic = controls.expansion_roic ?? model.expansionRoic ?? 0;
  const expansionRoic = Number(rawExpansionRoic);
  if (typeof rawExpansionRoic === "boolean" || !(Number.isFinite(expansionRoic) && expansionRoic >= 0)) {
    throw Error("expansionRoic 须为非负数。");
  }
  const rawExpansionLag = model.expansionLag ?? 1;
  const expansionLag = Number(rawExpansionLag);
  if (typeof rawExpansionLag === "boolean" || !Number.isInteger(expansionLag) || expansionLag < 0) {
    throw Error("expansionLag 须为有效的整数年份。");
  }
  const expansionNopat = Math.max(extraCapex, 0) * expansionRoic;
  const parallel = ebitMode === "parallel_shift";
  const ebitSelection = parallel && rows.some(row => row.adjustableEbit !== undefined);
  const baseEbit = (row, applyMargin = true) => Number(row.ebit ?? (
    row.revenue * (applyMargin && row.adjustableMargin ? controls.margin ?? row.margin : row.margin)
  ));
  const delta = parallel && coreEbit != null ? Number(coreEbit) - baseEbit(rows[0], false) : 0;
  const amount = v => v.toFixed(2) + (unitLabel ? " " + unitLabel : "");
  let explicitPV = 0, firstNopat = 0, lastForecastNopat = 0, sumReinvestment = 0, nopat = 0, fcffExMaint = 0;
  const detail = [];
  rows.forEach((row, i) => {
    const year = i + 1;
    const useCore = row.adjustableEbit !== undefined ? Boolean(row.adjustableEbit) : i === 0;
    const ebit = parallel
      ? baseEbit(row) + (!ebitSelection || row.adjustableEbit ? delta : 0)
      : useCore && coreEbit != null ? Number(coreEbit) : baseEbit(row);
    const tax = Number(row.tax ?? model.tax ?? 0);
    const useExtra = row.adjustableCapex !== undefined ? Boolean(row.adjustableCapex) : (i === 0);
    const reinvestExMaint = Number(row.netReinvestment ?? row.net_reinvestment ?? 0) + (useExtra ? extraCapex : 0);
    nopat = afterTax(ebit, tax) + (year >= 1 + expansionLag ? expansionNopat : 0);
    if (i === 0) firstNopat = nopat;
    lastForecastNopat = nopat;
    const rowMaint = year >= maintStart ? maintCapex : 0;
    sumReinvestment += reinvestExMaint + rowMaint;
    fcffExMaint = nopat - reinvestExMaint;
    const fcff = fcffExMaint - rowMaint;
    explicitPV += fcff / (1 + wacc) ** (i + 1);
    detail.push(["Y" + (i + 1) + " 企业自由现金流", amount(fcff)]);
  });
  if (expansionLag >= rows.length) {
    // 终值采用扩建投产后的常态回报。
    nopat += expansionNopat;
    fcffExMaint += expansionNopat;
  }
  const steadyRate = g / roic;
  const endRate = nopat !== 0 ? 1 - fcffExMaint / nopat : null;
  // Do not create a fade from round-off at an exactly steady reinvestment rate.
  const rateNoise = 4 * Number.EPSILON * Math.max(1, Math.abs(endRate), Math.abs(steadyRate));
  const effectiveFadeYears = fadeYears > 0 && nopat > 0 && endRate - steadyRate > rateNoise ? fadeYears : 0;
  let fadePV = 0;
  const fadeForecast = [];
  for (let k = 1; k <= effectiveFadeYears; k++) {
    const year = rows.length + k;
    const fadeNopat = nopat * (1 + g) ** k;
    const reinvestmentRate = endRate + (steadyRate - endRate) * k / (effectiveFadeYears + 1);
    const fadeExMaint = fadeNopat * (1 - reinvestmentRate);
    const maint = maintCapex * (1 + g) ** (maintStart <= rows.length ? k : k - 1);
    const fadeFCFF = fadeExMaint - maint;
    const pv = fadeFCFF / (1 + wacc) ** year;
    fadePV += pv;
    fadeForecast.push({year, nopat: fadeNopat, net_reinvestment_rate: reinvestmentRate,
      fcff_ex_maint: fadeExMaint, maint_capex: maint, fcff: fadeFCFF, pv});
  }
  const theoreticalTerminal = nopat * (1 + g) ** (effectiveFadeYears + 1) * (1 - steadyRate);
  // With no configured fade, retain the original cap before extra maintenance.
  // Long expansion lags have already normalized both nopat and fcffExMaint above.
  const baseTerminal = fadeYears === 0 ? Math.min(fcffExMaint * (1 + g), theoreticalTerminal) : theoreticalTerminal;
  const terminalMaint = maintCapex * (1 + g) ** (maintStart <= rows.length ? effectiveFadeYears + 1 : effectiveFadeYears);
  const terminalFCFF = baseTerminal - terminalMaint;
  // Classification ignores only floating-point noise; the old capped amount is unchanged.
  const capNoise = 4 * Number.EPSILON * Math.max(Math.abs(baseTerminal), Math.abs(theoreticalTerminal));
  const terminalCapTriggered = fadeYears === 0 && theoreticalTerminal - baseTerminal > capNoise;
  const impliedTerminalRoic = !terminalCapTriggered ? roic
    : g > 0 && endRate > 0 && nopat > 0 ? g / endRate : null;
  const pct = rate => (Math.floor(rate * 10000 + 0.5 + 1e-8) / 100).toFixed(2) + "%";
  const warnings = terminalCapTriggered ? [
    `终值已按末年现金流封顶：末年净再投资率 ${pct(endRate)}，理论稳态再投资率 ${pct(steadyRate)}，隐含永续 ROIC ${impliedTerminalRoic == null ? "无法计算" : pct(impliedTerminalRoic)}。请核实是否为永久维护开支，或配置 fadeYears 过渡期。`
  ] : [];
  // Protect the zero crossing when subtraction cancels cash flows in double precision.
  const terminalNoise = Number.EPSILON * (Math.abs(nopat) * (1 + g) ** (effectiveFadeYears + 1) + terminalMaint);
  if (terminalFCFF <= terminalNoise) throw Error("永续期自由现金流须为正，无法对非正现金流做永续资本化。");
  const terminalPV = terminalFCFF / (wacc - g) / (1 + wacc) ** (rows.length + effectiveFadeYears);
  const bridge = Number(model.cashExposure ?? 0) * bridgeCredit + Number(model.fixedBridge ?? model.bridge ?? 0);
  const value = (explicitPV + fadePV + terminalPV + bridge) / units / fx;
  if (!Number.isFinite(value)) throw Error("经营预测或资本桥数据不完整。");

  const incRoic = lastForecastNopat > firstNopat && sumReinvestment > 0
    ? (lastForecastNopat - firstNopat) / sumReinvestment : null;
  const opPV = explicitPV + fadePV + terminalPV;
  const tvShare = opPV > 0 ? terminalPV / opPV : null;
  const sanityEntries = [];
  if (incRoic !== null && incRoic - sanityRoicCap > 4 * Number.EPSILON * Math.max(1, Math.abs(incRoic), Math.abs(sanityRoicCap))) {
    const w = `显式期隐含增量 ROIC 偏高（${pct(incRoic)}，阈值 ${pct(sanityRoicCap)}）：预测末期较首年 NOPAT 增量与显式期净再投资之和的比值偏高，请核实利润增速或再投资假设是否偏乐观。`;
    warnings.push(w);
    sanityEntries.push(["增量 ROIC 体检提示", w]);
  }
  if (tvShare !== null && tvShare - 0.75 > 4 * Number.EPSILON) {
    const w = `终值占比过高：终值现值占经营现值合计的 ${pct(tvShare)}（超过 75.00%），估值对永续增速、ROIC 与折现率高度敏感，请核实显式期长度及终值假设。`;
    warnings.push(w);
    sanityEntries.push(["终值占比体检提示", w]);
  }
  const bridgeObj = model.capital_bridge && typeof model.capital_bridge === "object" ? model.capital_bridge : {};
  const rawBalDate = model.balance_date ?? model.balanceDate ?? bridgeObj.balance_date;
  const rawAsOfDate = model.valuation_as_of ?? model.valuationAsOf ?? bridgeObj.valuation_as_of;
  const stubFcf = model.stub_period_fcf ?? model.stubPeriodFcf ?? bridgeObj.stub_period_fcf ?? bridgeObj.stubPeriodFcf;
  if (rawBalDate != null && rawAsOfDate != null) {
    const balMs = parseIsoDate(rawBalDate, "balance_date");
    const asOfMs = parseIsoDate(rawAsOfDate, "valuation_as_of");
    const gapDays = Math.round((asOfMs - balMs) / 86400000);
    if (gapDays > 90 && stubFcf == null) {
      const balIso = rawBalDate.slice(0, 10), asOfIso = rawAsOfDate.slice(0, 10);
      const w = `资产负债表跨期空窗提示：资产负债表日（${balIso}）距估值基准日（${asOfIso}）已间隔 ${gapDays} 天（超过 90 天），且资本桥未提供过渡期现金流估算（stub_period_fcf），请核实并补充过渡期现金流估算或说明空窗影响。`;
      warnings.push(w);
      sanityEntries.push(["跨期现金空窗提示", w]);
    }
  }

  detail.push(["预测期现值合计", amount(explicitPV)],
              ["终值封顶状态", terminalCapTriggered ? "已按末年现金流封顶" : "未触发封顶"],
              ["理论稳态首年现金流（扣增量维护前）", amount(theoreticalTerminal)],
              ["采用的终值现金流（扣增量维护前）", amount(baseTerminal)],
              ["终值增量维护开支", amount(terminalMaint)],
              ["隐含永续 ROIC", impliedTerminalRoic == null ? "无法计算" : pct(impliedTerminalRoic)],
              ["配置过渡年数", fadeYears + " 年"], ["实际过渡年数", effectiveFadeYears + " 年"],
              ["过渡期现值合计", amount(fadePV)]);
  for (const row of fadeForecast) {
    const label = "Y" + row.year + " 过渡期";
    detail.push([label + " NOPAT", amount(row.nopat)],
                [label + "净再投资率", pct(row.net_reinvestment_rate)],
                [label + "现金流（扣增量维护前）", amount(row.fcff_ex_maint)],
                [label + "增量维护开支", amount(row.maint_capex)],
                [label + "企业自由现金流", amount(row.fcff)], [label + "现金流现值", amount(row.pv)]);
  }
  if (terminalCapTriggered) detail.push(["终值封顶提示", warnings[0]]);
  for (const entry of sanityEntries) detail.push(entry);
  detail.push(["永续期首年现金流（扣增量维护后）", amount(terminalFCFF)],
              ["终值折现", amount(terminalPV)], ["资本桥净额", amount(bridge)]);
  return { value, detail, theoretical_terminal_fcff: theoreticalTerminal,
    base_terminal_fcff: baseTerminal, terminal_maint: terminalMaint, terminal_fcff: terminalFCFF, terminal_pv: terminalPV,
    terminal_cap_triggered: terminalCapTriggered, implied_terminal_roic: impliedTerminalRoic,
    explicit_incremental_roic: incRoic, terminal_pv_share: tvShare,
    warnings, fade_years: fadeYears, fade_pv: fadePV, fade_forecast: fadeForecast };
}
