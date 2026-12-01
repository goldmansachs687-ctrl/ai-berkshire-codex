function evaluate(model, controls) {
  const roe = Number(controls.roe ?? model.roe);
  const haircut = Number(controls.bv_haircut ?? controls.haircut ?? 0);
  const ke = Number(controls.ke ?? controls.wacc ?? controls.rate);
  const g = Number(controls.g ?? model.g ?? 0);
  const terminalRoe = Number(controls.terminal_roe ?? controls.terminalRoe ?? model.terminalRoe ?? model.terminal_roe ?? roe);
  // payoutRatio 为综合资本返还比例，包含现金分红与净回购。
  const rawPayout = controls.payout_ratio ?? controls.payoutRatio ?? model.payoutRatio ?? model.payout_ratio;
  const payout = Number(rawPayout);
  if (rawPayout != null && (typeof rawPayout === "boolean" || !(payout >= 0 && payout <= 1.5))) {
    throw Error("综合资本返还比例须介于 0% 与 150% 之间。");
  }
  const rawDilution = controls.dilution_factor ?? controls.dilutionFactor ?? model.dilutionFactor ?? model.dilution_factor ?? 1;
  const dilution = Number(rawDilution);
  if (typeof rawDilution === "boolean" || !(dilution > 0 && dilution <= 1)) {
    throw Error("稀释因子须大于 0 且不超过 1。");
  }
  const bookLabel = model.bookLabel ?? "期初每股净资产";
  const bvps = Number(model.bvps ?? model.bookValue);
  const rawHorizon = model.horizon ?? 5;
  const horizon = Number(rawHorizon);
  if (typeof rawHorizon === "boolean" || !Number.isInteger(horizon) || horizon < 0) {
    throw Error("horizon 须为有效的整数年份。");
  }
  const units = Number(model.equityUnits ?? model.shares ?? 1);
  const fx = Number(model.fx ?? 1);
  const unitLabel = model.amountUnit || "";
  if (!(ke > g && g >= 0 && Number.isFinite(roe) && Number.isFinite(terminalRoe))) {
    throw Error("股权要求回报率须高于非负的永续增速，净资产收益率须为有效数值。");
  }
  if (g > terminalRoe) {
    throw Error("内生永续增速不能高于可持续净资产收益率（ROE）。");
  }
  if (!(bvps > 0 && haircut >= 0 && haircut < 1 && units > 0 && fx > 0)) {
    throw Error("请核对期初净资产、坏账扣减比例（0% 至 100% 之间）、预测期、股数和汇率。");
  }
  const amount = v => v.toFixed(2) + (unitLabel ? " " + unitLabel : "");
  const adjBV0 = bvps * (1 - haircut);
  const bvGrowth = rawPayout == null ? g : roe * (1 - payout);
  if (1 + bvGrowth <= Number.EPSILON) {
    throw Error("显式期净资产增长因子 1 + ROE × (1 − 综合资本返还比例) 须为正。");
  }
  let explicitRI = 0;
  for (let t = 1; t <= horizon; t++) {
    const bvStart = adjBV0 * (1 + bvGrowth) ** (t - 1);
    explicitRI += (bvStart * (roe - ke)) / (1 + ke) ** t;
  }
  const terminalBV = adjBV0 * (1 + bvGrowth) ** horizon;
  const terminalRI = terminalBV * (terminalRoe - ke);
  const terminalPV = terminalRI / (ke - g) / (1 + ke) ** horizon;
  const cashExposure = Number(model.cashExposure ?? 0);
  const liquidCredit = Number(controls.liquid_credit ?? model.liquid_credit ?? 1);
  if (!(liquidCredit >= 0 && liquidCredit <= 1)) {
    throw Error("现金计入比例须介于 0% 与 100% 之间。");
  }
  const bridge = Number(model.fixedBridge ?? model.bridge ?? 0) + cashExposure * liquidCredit;
  if ((bridge !== 0 || cashExposure !== 0) && model.equityUnits == null && model.shares == null) {
    throw Error("使用总额资本桥时请填写对应的股数。");
  }
  if (model.bridgePerShare !== undefined && (model.fixedBridge !== undefined || model.bridge !== undefined || model.cashExposure !== undefined)) {
    throw Error("每股资本桥和总额资本桥仅可填写一项。");
  }
  const bridgePerShare = Number(model.bridgePerShare ?? (bridge / units));
  const perShare = (adjBV0 + explicitRI + terminalPV + bridgePerShare) * dilution;
  // fx = 财报币种 / 报价币种，例如汇丰 USD/HKD = 0.12853。
  const value = perShare / fx;
  if (!Number.isFinite(value)) throw Error("净资产或剩余收益数据不完整。");
  const detail = [
    [bookLabel, amount(bvps)],
    [model.bookLabel ? "扣减后" + bookLabel : "扣减后每股净资产", amount(adjBV0)],
    ["每股预测期剩余收益现值", amount(explicitRI)],
    ["每股永续期剩余收益现值", amount(terminalPV)],
    ["每股资本桥", amount(bridgePerShare)],
    [model.bookLabel ? "隐含价格／期初每股价值" : "隐含市净率（相对期初净资产）", (perShare / bvps).toFixed(2) + "x"]
  ];
  if (rawPayout != null) detail.push(["综合资本返还（现金分红加净回购）", (payout * 100).toFixed(2) + "%"]);
  detail.push(["稀释因子", (dilution * 100).toFixed(2) + "%"]);
  return { value, detail };
}
