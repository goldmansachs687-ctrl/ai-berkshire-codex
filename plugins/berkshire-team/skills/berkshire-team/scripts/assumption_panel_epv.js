function evaluate(model, controls) {
  const refundLosses = model.taxLossRefund ?? true;
  if (typeof refundLosses !== "boolean") throw Error("taxLossRefund 须为布尔值。");
  const afterTax = (ebit, tax) => !refundLosses && ebit < 0 ? ebit : ebit * (1 - tax);
  const midMargin = Number(controls.mid_margin ?? controls.margin);
  const cycleYears = Number(controls.cycle_years ?? model.cycleYears ?? 0);
  const maintCapex = Number(controls.maint_capex ?? controls.maintenance ?? model.maintCapex ?? 0);
  const wacc = Number(controls.wacc ?? controls.rate);
  const g = Number(controls.g ?? model.g ?? 0);
  const bridgeCredit = Number(controls.liquid_credit ?? controls.bridge_credit ?? model.liquid_credit ?? 1);
  const rawHorizon = model.horizon ?? 5;
  const horizon = Number(rawHorizon);
  if (typeof rawHorizon === "boolean" || !Number.isInteger(horizon) || horizon < 1) {
    throw Error("horizon 须为有效的整数年份。");
  }
  const tax = Number(model.tax ?? 0);
  const da = Number(model.da ?? 0);
  const normalNwc = Number(model.normalNwc ?? 0);
  const cycleNwc = Number(model.cycleNwc ?? normalNwc);
  const cycleMode = model.cycleMode ?? "peak_to_mid";
  if (!["peak_to_mid", "trough_to_mid"].includes(cycleMode)) {
    throw Error("cycleMode 须为 peak_to_mid 或 trough_to_mid。");
  }
  const waccBasis = model.waccBasis;
  if (waccBasis != null && !["real", "nominal"].includes(waccBasis)) {
    throw Error("waccBasis 须为 real 或 nominal。");
  }
  const rawReproduction = model.reproductionValuePerShare;
  const reproduction = Number(rawReproduction);
  if (rawReproduction != null && (typeof rawReproduction === "boolean" || !(Number.isFinite(reproduction) && reproduction > 0))) {
    throw Error("每股重置成本须为正。");
  }
  const cycleRev = Number(model.cycleRevenue ?? model.midRevenue);
  const midRev = Number(model.midRevenue);
  const cycleMargin = Number(controls.cycle_margin ?? model.cycleMargin ?? midMargin);
  const cycleExtraCapex = Number(model.cycleExtraCapex ?? 0);
  const units = Number(model.equityUnits ?? model.shares);
  const fx = Number(model.fx ?? 1);
  const unitLabel = model.amountUnit || "";
  if (g !== 0 || !(wacc > 0)) {
    throw Error("跨周期 EPV 要求永续增速为零、折现率为正。");
  }
  if (!(midRev > 0 && cycleRev > 0 && units > 0 && fx > 0 && cycleYears >= 0 && cycleYears <= horizon && maintCapex >= 0 && bridgeCredit >= 0 && bridgeCredit <= 1)) {
    throw Error("请核对跨周期营收、景气持续年数、常态维持开支、股数和汇率。");
  }
  const amount = v => v.toFixed(2) + (unitLabel ? " " + unitLabel : "");
  const cycleNopat = afterTax(cycleRev * cycleMargin, tax);
  const midNopat = afterTax(midRev * midMargin, tax);
  const cycleFCFF = cycleNopat + da - maintCapex - cycleExtraCapex - cycleNwc;
  const midOwnerEarnings = midNopat + da - maintCapex - normalNwc;
  // Decimal-zero owner earnings can leave a binary floating-point residue.
  const roundingNoise = Number.EPSILON * (Math.abs(midNopat) + Math.abs(da) + maintCapex + Math.abs(normalNwc));
  if (midOwnerEarnings <= roundingNoise) throw Error("跨周期常态所有者收益须为正，无法对非正收益做永续资本化。");
  let explicitPV = 0;
  const detail = [];
  for (let t = 1; t <= horizon; t++) {
    const w = Math.max(0, Math.min(1, cycleYears - (t - 1)));
    const fcff = w * cycleFCFF + (1 - w) * midOwnerEarnings;
    explicitPV += fcff / (1 + wacc) ** t;
    detail.push(["Y" + t + (cycleMode === "trough_to_mid" ? " 自由现金流（周期底部权重 " : " 自由现金流（景气权重 ") + (w * 100).toFixed(0) + "%）", amount(fcff)]);
  }
  const terminalEPV = midOwnerEarnings / wacc;
  const terminalPV = terminalEPV / (1 + wacc) ** horizon;
  const bridge = Number(model.cashExposure ?? 0) * bridgeCredit + Number(model.fixedBridge ?? model.bridge ?? 0);
  const value = (explicitPV + terminalPV + bridge) / units / fx;
  if (!Number.isFinite(value)) throw Error("周期过渡或跨周期所有者收益数据不完整。");
  detail.push(["跨周期常态所有者收益", amount(midOwnerEarnings)], ["过渡期现值合计", amount(explicitPV)],
              ["跨周期永续 EPV 折现", amount(terminalPV)], ["资本桥净额", amount(bridge)]);
  const warnings = waccBasis === "nominal" ? ["名义折现率配零增长隐含实际盈利萎缩。"] : [];
  if (warnings.length) detail.push(["折现率口径", warnings[0]]);
  if (rawReproduction != null) {
    detail.push(["每股重置成本", reproduction.toFixed(2)], ["EPV / 重置成本", (value / reproduction).toFixed(2) + "x"]);
  }
  return { value, detail, warnings };
}
