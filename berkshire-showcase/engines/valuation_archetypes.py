#!/usr/bin/env python3
"""Canonical Decimal calculator, reverse-valuation solver, and spread attribution for the four company archetypes.

Archetypes:
- fcff (cash_cow): 5-year revenue & adjustable operating margin + Gordon/ROIC capped terminal FCFF + cash bridge.
- capex (dual_engine): core operating profit (EBIT) + explicit/terminal extra maintenance CapEx + cash bridge.
- roe (financial): book value per share (BVPS) with bad-debt haircut + explicit/terminal residual income (ROE vs ke).
- epv (cycle): near-term cycle cash flows for cycle_years + through-cycle normalized mid-cycle EPV + cash bridge.
"""

import argparse
from datetime import date
from decimal import Context, Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
from itertools import permutations
import json
from pathlib import Path
import re
import sys

CANONICAL_ARCHETYPES = {
    "fcff": "fcff",
    "cash_cow": "fcff",
    "capex": "capex",
    "dual_engine": "capex",
    "roe": "roe",
    "financial": "roe",
    "epv": "epv",
    "cycle": "epv",
}

ZERO = Decimal("0")
ONE = Decimal("1")
TIER_ONE_RATIO = Decimal("0.80")
NONPOSITIVE_TERMINAL_FCFF = "永续期自由现金流须为正，无法对非正现金流做永续资本化。"
NONPOSITIVE_OWNER_EARNINGS = "跨周期常态所有者收益须为正，无法对非正收益做永续资本化。"
NOMINAL_ZERO_GROWTH = "名义折现率配零增长隐含实际盈利萎缩。"


def _coalesce(*values):
    return next((value for value in values if value is not None), None)


def _model_flag(model, key, default):
    flag = _coalesce(model.get(key), default)
    if not isinstance(flag, bool):
        raise ValueError(f"{key} 须为布尔值。")
    return flag


def _after_tax(ebit, tax, refund_losses):
    return ebit if ebit < ZERO and not refund_losses else ebit * (ONE - tax)


def _whole_year(value, label, minimum, maximum=None):
    year = _d(value, label)
    if year != year.to_integral_value() or year < minimum or (maximum is not None and year > maximum):
        raise ValueError(f"{label} 须为有效的整数年份。")
    return int(year)



def _d(val, label="value"):
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{label} must be a finite number")
    try:
        res = Decimal(str(val))
    except Exception as exc:
        raise ValueError(f"{label} must be a valid decimal: {val!r}") from exc
    if not res.is_finite():
        raise ValueError(f"{label} must be finite")
    return res


def normalize_archetype(archetype):
    if not isinstance(archetype, str) or archetype not in CANONICAL_ARCHETYPES:
        raise ValueError(f"unknown company archetype: {archetype!r}")
    return CANONICAL_ARCHETYPES[archetype]


def _fade_years(model):
    try:
        return _whole_year(_coalesce(model.get("fadeYears"), 0), "fadeYears", 0, 20)
    except ValueError as exc:
        raise ValueError("fadeYears 须为 0 至 20 的非负整数。") from exc


def _warning_percent(rate):
    # Round display-only basis points consistently with the browser. The tiny
    # tolerance absorbs double-precision noise at half-basis-point boundaries.
    basis = int((rate * 10000 + Decimal("0.5") + Decimal("1e-8")).to_integral_value(rounding=ROUND_FLOOR))
    return f"{Decimal(basis) / 100:.2f}%"


def _parse_iso_date(value, label):
    if isinstance(value, bool) or not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}(?:[T ].*)?$", value):
        raise ValueError(f"{label} 须为有效的 ISO 日期（YYYY-MM-DD）。")
    text = value[:10]
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{label} 须为有效的 ISO 日期（YYYY-MM-DD）。") from exc


def _bridge_dates_and_stub(model):
    bridge_obj = model.get("capital_bridge") if isinstance(model.get("capital_bridge"), dict) else {}
    balance_raw = _coalesce(model.get("balance_date"), model.get("balanceDate"), bridge_obj.get("balance_date"))
    as_of_raw = _coalesce(model.get("valuation_as_of"), model.get("valuationAsOf"), bridge_obj.get("valuation_as_of"))
    stub_raw = _coalesce(
        model.get("stub_period_fcf"),
        model.get("stubPeriodFcf"),
        bridge_obj.get("stub_period_fcf"),
        bridge_obj.get("stubPeriodFcf"),
    )
    return balance_raw, as_of_raw, stub_raw


def _stub_period_warnings(model):
    balance_raw, as_of_raw, stub_raw = _bridge_dates_and_stub(model)
    if balance_raw is None or as_of_raw is None:
        return []
    bal_date = _parse_iso_date(balance_raw, "balance_date")
    as_of_date = _parse_iso_date(as_of_raw, "valuation_as_of")
    gap_days = (as_of_date - bal_date).days
    if gap_days > 90 and stub_raw is None:
        return [
            f"资产负债表跨期空窗提示：资产负债表日（{bal_date.isoformat()}）距估值基准日（{as_of_date.isoformat()}）"
            f"已间隔 {gap_days} 天（超过 90 天），且资本桥未提供过渡期现金流估算（stub_period_fcf），"
            "请核实并补充过渡期现金流估算或说明空窗影响。"
        ]
    return []


def _sanity_roic_cap(model):
    raw = model.get("sanityRoicCap")
    if raw is None:
        return Decimal("0.50")
    cap = _d(raw, "sanityRoicCap")
    if cap <= ZERO:
        raise ValueError("sanityRoicCap 须为正数。")
    return cap


def _cashflow_sanity_checks(model, forecast_out, explicit_pv, terminal):
    sanity_cap = _sanity_roic_cap(model)
    nopat_1 = forecast_out[0]["nopat"]
    nopat_last = forecast_out[-1]["nopat"]
    sum_reinvest = sum((row["net_reinvestment"] for row in forecast_out), ZERO)
    inc_roic = (nopat_last - nopat_1) / sum_reinvest if nopat_last > nopat_1 and sum_reinvest > ZERO else None
    op_pv = explicit_pv + terminal["fade_pv"] + terminal["terminal_pv"]
    tv_share = terminal["terminal_pv"] / op_pv if op_pv > ZERO else None

    warnings = []
    if inc_roic is not None and inc_roic > sanity_cap:
        warnings.append(
            f"显式期隐含增量 ROIC 偏高（{_warning_percent(inc_roic)}，阈值 {_warning_percent(sanity_cap)}）："
            "预测末期较首年 NOPAT 增量与显式期净再投资之和的比值偏高，请核实利润增速或再投资假设是否偏乐观。"
        )
    if tv_share is not None and tv_share > Decimal("0.75"):
        warnings.append(
            f"终值占比过高：终值现值占经营现值合计的 {_warning_percent(tv_share)}（超过 75.00%），"
            "估值对永续增速、ROIC 与折现率高度敏感，请核实显式期长度及终值假设。"
        )
    warnings.extend(_stub_period_warnings(model))
    return inc_roic, tv_share, warnings


def _terminal_cashflows(nopat, fcff_ex_maint, *, n, wacc, g, roic, fade_years,
                        maint_capex=ZERO, maint_started=False):
    """Terminal flows before/after extra maintenance, plus optional reinvestment fade.

    A zero fade preserves the capped formula exactly. A positive fade removes
    that permanent cap, but prices each intervening high-reinvestment year.
    The capex caller supplies its existing post-expansion sustainable run rate.
    """
    r_theo = g / roic
    r_end = ONE - fcff_ex_maint / nopat if nopat > ZERO else None
    active_years = fade_years if fade_years and r_end is not None and r_end > r_theo else 0
    fade_forecast = []
    fade_pv = ZERO
    for k in range(1, active_years + 1):
        nopat_k = nopat * (ONE + g) ** k
        r_k = r_end + (r_theo - r_end) * (Decimal(k) / (fade_years + 1))
        ex_maint = nopat_k * (ONE - r_k)
        maint = maint_capex * (ONE + g) ** (k if maint_started else k - 1)
        fcff = ex_maint - maint if maint else ex_maint
        pv = fcff / (ONE + wacc) ** (n + k)
        fade_pv += pv
        fade_forecast.append({
            "year": n + k,
            "nopat": nopat_k,
            "net_reinvestment_rate": r_k,
            "fcff_ex_maint": ex_maint,
            "maint_capex": maint,
            "fcff": fcff,
            "pv": pv,
        })

    # Keep the legacy next-year multiplication order when active_years == 0.
    theoretical = nopat * (ONE + g) ** (active_years + 1) * (ONE - g / roic)
    runrate = fcff_ex_maint * (ONE + g)
    cap_triggered = fade_years == 0 and runrate < theoretical
    base_terminal = min(runrate, theoretical) if fade_years == 0 else theoretical
    terminal_maint = maint_capex * (ONE + g) ** (active_years + 1 if maint_started else active_years)
    terminal_fcff = base_terminal - terminal_maint if terminal_maint else base_terminal
    if terminal_fcff <= ZERO:
        raise ValueError(NONPOSITIVE_TERMINAL_FCFF)
    terminal_pv = terminal_fcff / (wacc - g) / ((ONE + wacc) ** (n + active_years))
    implied_roic = roic
    warnings = []
    if cap_triggered:
        implied_roic = g / r_end if g > ZERO and r_end is not None and r_end > ZERO else None
        implied_text = _warning_percent(implied_roic) if implied_roic is not None else "无法计算"
        warnings.append(
            f"终值已按末年现金流封顶：末年净再投资率 {_warning_percent(r_end)}，"
            f"理论稳态再投资率 {_warning_percent(r_theo)}，隐含永续 ROIC {implied_text}。"
            "请核实是否为永久维护开支，或配置 fadeYears 过渡期。"
        )
    return {
        # Both theoretical/base fields EXCLUDE extra maintenance; terminal_fcff
        # includes it. This keeps capex diagnostics on a like-for-like basis.
        "theoretical_terminal_fcff": theoretical,
        "base_terminal_fcff": base_terminal,
        "terminal_maint": terminal_maint,
        "terminal_fcff": terminal_fcff,
        "terminal_pv": terminal_pv,
        "terminal_cap_triggered": cap_triggered,
        "implied_terminal_roic": implied_roic,
        "warnings": warnings,
        "fade_years": fade_years,
        "fade_pv": fade_pv,
        "fade_forecast": fade_forecast,
    }


def _eval_fcff(model, controls):
    rows = model.get("forecast") or model.get("rows") or []
    margin_mode = _coalesce(model.get("marginMode"), "flat")
    if margin_mode not in ("flat", "parallel_shift"):
        raise ValueError("marginMode 须为 flat 或 parallel_shift。")
    base_steady_margin = (
        _d(_coalesce(model.get("margin"), rows[-1].get("margin")), "model.margin")
        if margin_mode == "parallel_shift" and rows else None
    )
    margin = _d(_coalesce(controls.get("margin"), model.get("margin"), base_steady_margin), "margin")
    delta = margin - base_steady_margin if margin_mode == "parallel_shift" and rows else ZERO
    rev_scale = _d(_coalesce(controls.get("rev_scale"), model.get("rev_scale"), ONE), "rev_scale")
    if rev_scale <= ZERO:
        raise ValueError("营收倍数 rev_scale 须为正。")
    liquid_credit = _d(controls.get("liquid_credit", model.get("liquid_credit", ONE)), "liquid_credit")
    wacc = _d(controls.get("wacc", controls.get("rate", model.get("wacc"))), "wacc")
    g = _d(controls.get("g", model.get("g", ZERO)), "controls.g")
    roic = _d(model["roic"], "model.roic")
    cash_exposure = _d(model.get("cashExposure", ZERO), "model.cashExposure")
    fixed_bridge = _d(model.get("fixedBridge", model.get("bridge", ZERO)), "model.fixedBridge")
    units = _d(model.get("equityUnits", model.get("shares")), "model.equityUnits")
    fx = _d(model.get("fx", ONE), "model.fx")

    if not (wacc > g and g >= ZERO and roic > ZERO and g <= roic):
        raise ValueError("wacc must exceed g, and g must be between 0 and roic")
    if not (units > ZERO and fx > ZERO and len(rows) > 0 and ZERO <= liquid_credit <= ONE):
        raise ValueError("invalid equityUnits, fx, forecast rows, or liquid_credit")

    explicit_pv = ZERO
    nopat = ZERO
    fcff = ZERO
    forecast_out = []
    revenue_selection = any("adjustableRevenue" in row for row in rows)
    scale_reinvestment = _model_flag(model, "scaleReinvestmentWithRev", False)
    refund_losses = _model_flag(model, "taxLossRefund", True)
    for idx, row in enumerate(rows, 1):
        rev = _d(row["revenue"], f"forecast[{idx}].revenue")
        scale_row = not revenue_selection or row.get("adjustableRevenue")
        if scale_row:
            rev *= rev_scale
        if margin_mode == "parallel_shift":
            if row.get("adjustableMargin") is False:
                rate = _d(row["margin"], f"forecast[{idx}].margin")
            else:
                rate = _d(_coalesce(row.get("margin"), base_steady_margin), f"forecast[{idx}].margin") + delta
        else:
            rate = margin if row.get("adjustableMargin") else _d(row["margin"], f"forecast[{idx}].margin")
        tax = _d(row.get("tax", model.get("tax", ZERO)), f"forecast[{idx}].tax")
        reinvest = _d(row.get("netReinvestment", row.get("net_reinvestment", ZERO)), f"forecast[{idx}].netReinvestment")
        if scale_row and scale_reinvestment:
            reinvest *= rev_scale
        nopat = _after_tax(rev * rate, tax, refund_losses)
        fcff = nopat - reinvest
        pv = fcff / ((ONE + wacc) ** idx)
        explicit_pv += pv
        forecast_out.append({
            "year": idx,
            "revenue": rev,
            "margin": rate,
            "nopat": nopat,
            "net_reinvestment": reinvest,
            "fcff": fcff,
            "pv": pv,
        })

    terminal = _terminal_cashflows(nopat, fcff, n=len(rows), wacc=wacc, g=g, roic=roic,
                                  fade_years=_fade_years(model))
    inc_roic, tv_share, sanity_warnings = _cashflow_sanity_checks(model, forecast_out, explicit_pv, terminal)
    bridge = cash_exposure * liquid_credit + fixed_bridge
    equity_value = explicit_pv + terminal["fade_pv"] + terminal["terminal_pv"] + bridge
    value = equity_value / units / fx
    return {
        "archetype": "fcff",
        "value": value,
        "explicit_pv": explicit_pv,
        **terminal,
        "explicit_incremental_roic": inc_roic,
        "terminal_pv_share": tv_share,
        "warnings": [*terminal["warnings"], *sanity_warnings],
        "bridge": bridge,
        "equity_value": equity_value,
        "forecast": forecast_out,
    }


def _eval_capex(model, controls):
    wacc = _d(controls.get("wacc", controls.get("rate")), "controls.wacc")
    g = _d(controls.get("g", model.get("g", ZERO)), "controls.g")
    core_ebit = controls.get("core_ebit", controls.get("firstEbit"))
    extra_capex = _d(controls.get("extra_capex", ZERO), "controls.extra_capex")
    maint_capex = _d(controls.get("maint_capex", controls.get("maintenance", ZERO)), "controls.maint_capex")
    bridge_credit = _d(controls.get("liquid_credit", controls.get("bridge_credit", model.get("liquid_credit", ONE))), "controls.bridge_credit")
    rows = model.get("forecast") or model.get("rows") or []
    roic = _d(model["roic"], "model.roic")
    units = _d(model.get("equityUnits", model.get("shares")), "model.equityUnits")
    fx = _d(model.get("fx", ONE), "model.fx")

    if not (wacc > g and g >= ZERO and roic > ZERO and g <= roic):
        raise ValueError("wacc must exceed g, and g must be between 0 and roic")
    if not (units > ZERO and fx > ZERO and len(rows) > 0 and ZERO <= bridge_credit <= ONE and maint_capex >= ZERO):
        raise ValueError("invalid equityUnits, fx, rows, maint_capex, or bridge_credit")

    ebit_mode = _coalesce(model.get("ebitMode"), "y1_only")
    if ebit_mode not in ("y1_only", "parallel_shift"):
        raise ValueError("ebitMode 须为 y1_only 或 parallel_shift。")
    maint_start = _whole_year(_coalesce(model.get("maintStartYear"), len(rows) + 1), "maintStartYear", 1, len(rows) + 1)
    expansion_roic = _d(_coalesce(controls.get("expansion_roic"), model.get("expansionRoic"), ZERO), "expansionRoic")
    if expansion_roic < ZERO:
        raise ValueError("expansionRoic 须为非负数。")
    expansion_lag = _whole_year(_coalesce(model.get("expansionLag"), 1), "expansionLag", 0)
    expansion_nopat = extra_capex * expansion_roic if extra_capex > ZERO else ZERO
    refund_losses = _model_flag(model, "taxLossRefund", True)

    def base_ebit(row, idx, *, apply_margin=True):
        if "ebit" in row:
            return _d(row["ebit"], f"rows[{idx}].ebit")
        rev = _d(row["revenue"], f"rows[{idx}].revenue")
        rate = controls.get("margin", row.get("margin")) if apply_margin and row.get("adjustableMargin") else row["margin"]
        return rev * _d(rate, f"rows[{idx}].margin")

    parallel = ebit_mode == "parallel_shift"
    ebit_selection = parallel and any("adjustableEbit" in row for row in rows)
    if core_ebit is not None:
        core_ebit = _d(core_ebit, "controls.core_ebit")
    delta = core_ebit - base_ebit(rows[0], 0, apply_margin=False) if parallel and core_ebit is not None else ZERO
    explicit_pv = ZERO
    nopat = ZERO
    fcff = ZERO
    forecast_out = []
    for idx, row in enumerate(rows):
        year = idx + 1
        if parallel:
            ebit = base_ebit(row, idx) + (delta if not ebit_selection or row.get("adjustableEbit") else ZERO)
        else:
            use_core = bool(row["adjustableEbit"]) if "adjustableEbit" in row else idx == 0
            ebit = core_ebit if use_core and core_ebit is not None else base_ebit(row, idx)
        tax = _d(row.get("tax", model.get("tax", ZERO)), f"rows[{idx}].tax")
        use_extra = bool(row["adjustableCapex"]) if "adjustableCapex" in row else (idx == 0)
        base_reinvest = _d(row.get("netReinvestment", row.get("net_reinvestment", ZERO)), f"rows[{idx}].netReinvestment")
        reinvest_ex_maint = base_reinvest + extra_capex if use_extra and extra_capex else base_reinvest
        maint = maint_capex if year >= maint_start else ZERO
        nopat = _after_tax(ebit, tax, refund_losses)
        if year >= 1 + expansion_lag and expansion_nopat:
            nopat += expansion_nopat
        fcff_ex_maint = nopat - reinvest_ex_maint
        fcff = fcff_ex_maint - maint if maint else fcff_ex_maint
        reinvest = reinvest_ex_maint + maint if maint else reinvest_ex_maint
        pv = fcff / ((ONE + wacc) ** year)
        explicit_pv += pv
        forecast_out.append({
            "year": year,
            "ebit": ebit,
            "nopat": nopat,
            "net_reinvestment": reinvest,
            "fcff": fcff,
            "pv": pv,
        })

    if expansion_lag >= len(rows) and expansion_nopat:
        # Terminal value uses the sustainable run rate after the expansion ramps.
        nopat += expansion_nopat
        fcff_ex_maint += expansion_nopat
    terminal = _terminal_cashflows(nopat, fcff_ex_maint, n=len(rows), wacc=wacc, g=g, roic=roic,
                                  fade_years=_fade_years(model), maint_capex=maint_capex,
                                  maint_started=maint_start <= len(rows))
    inc_roic, tv_share, sanity_warnings = _cashflow_sanity_checks(model, forecast_out, explicit_pv, terminal)
    cash_exposure = _d(model.get("cashExposure", ZERO), "model.cashExposure")
    fixed_bridge = _d(model.get("fixedBridge", model.get("bridge", ZERO)), "model.fixedBridge")
    bridge = cash_exposure * bridge_credit + fixed_bridge
    equity_value = explicit_pv + terminal["fade_pv"] + terminal["terminal_pv"] + bridge
    value = equity_value / units / fx
    return {
        "archetype": "capex",
        "value": value,
        "explicit_pv": explicit_pv,
        "maint_capex": maint_capex,
        **terminal,
        "explicit_incremental_roic": inc_roic,
        "terminal_pv_share": tv_share,
        "warnings": [*terminal["warnings"], *sanity_warnings],
        "bridge": bridge,
        "equity_value": equity_value,
        "forecast": forecast_out,
    }


def _eval_roe(model, controls):
    roe = _d(_coalesce(controls.get("roe"), model.get("roe")), "roe")
    haircut = _d(controls.get("bv_haircut", controls.get("haircut", ZERO)), "controls.bv_haircut")
    ke = _d(controls.get("ke", controls.get("wacc", controls.get("rate"))), "controls.ke")
    g = _d(controls.get("g", model.get("g", ZERO)), "controls.g")
    terminal_roe = _d(_coalesce(controls.get("terminal_roe"), controls.get("terminalRoe"), model.get("terminalRoe"), model.get("terminal_roe"), roe), "terminal_roe")
    payout = _coalesce(controls.get("payout_ratio"), controls.get("payoutRatio"), model.get("payoutRatio"), model.get("payout_ratio"))
    if payout is not None:
        payout = _d(payout, "payout_ratio")
        if not ZERO <= payout <= Decimal("1.5"):
            raise ValueError("综合资本返还比例须介于 0% 与 150% 之间。")
    dilution = _d(_coalesce(controls.get("dilution_factor"), controls.get("dilutionFactor"), model.get("dilutionFactor"), model.get("dilution_factor"), ONE), "dilution_factor")
    if not ZERO < dilution <= ONE:
        raise ValueError("稀释因子须大于 0 且不超过 1。")
    bvps = _d(model.get("bvps", model.get("bookValue")), "model.bvps")
    horizon = _whole_year(_coalesce(model.get("horizon"), 5), "horizon", 0)
    units = _d(model.get("equityUnits", model.get("shares", ONE)), "model.equityUnits")
    fx = _d(model.get("fx", ONE), "model.fx")

    if not ke > g >= ZERO:
        raise ValueError("ke must exceed non-negative terminal growth")
    if g > terminal_roe:
        raise ValueError("sustainable growth g cannot exceed sustainable ROE")
    if not (bvps > ZERO and ZERO <= haircut < ONE and units > ZERO and fx > ZERO and horizon >= 0):
        raise ValueError("invalid bvps, bv_haircut, horizon, equityUnits, or fx")

    adj_bv0 = bvps * (ONE - haircut)
    bv_growth = g if payout is None else roe * (ONE - payout)
    if ONE + bv_growth <= ZERO:
        raise ValueError("显式期净资产增长因子 1 + ROE × (1 − 综合资本返还比例) 须为正。")
    explicit_ri = ZERO
    years_out = []
    for t in range(1, horizon + 1):
        bv_start = adj_bv0 * ((ONE + bv_growth) ** (t - 1))
        ri = bv_start * (roe - ke)
        pv = ri / ((ONE + ke) ** t)
        explicit_ri += pv
        years_out.append({"year": t, "bv_start": bv_start, "residual_income": ri, "pv": pv})

    terminal_bv = adj_bv0 * ((ONE + bv_growth) ** horizon)
    terminal_ri = terminal_bv * (terminal_roe - ke)
    terminal_pv = terminal_ri / (ke - g) / ((ONE + ke) ** horizon)
    cash_exposure = _d(model.get("cashExposure", ZERO), "model.cashExposure")
    liquid_credit = _d(controls.get("liquid_credit", model.get("liquid_credit", ONE)), "liquid_credit")
    if not ZERO <= liquid_credit <= ONE:
        raise ValueError("现金计入比例须介于 0% 与 100% 之间。")
    bridge = _d(model.get("fixedBridge", model.get("bridge", ZERO)), "model.fixedBridge")
    if cash_exposure:
        bridge += cash_exposure * liquid_credit
    if (bridge != ZERO or cash_exposure != ZERO) and model.get("equityUnits") is None and model.get("shares") is None:
        raise ValueError("a nonzero total bridge requires shares or equityUnits")
    if "bridgePerShare" in model and any(key in model for key in ("fixedBridge", "bridge", "cashExposure")):
        raise ValueError("provide either bridgePerShare or a total fixedBridge")
    bridge_ps = _d(model["bridgePerShare"], "model.bridgePerShare") if "bridgePerShare" in model else bridge / units
    per_share = adj_bv0 + explicit_ri + terminal_pv + bridge_ps
    if dilution != ONE:
        per_share *= dilution
    # fx = 财报币种 / 报价币种，例如汇丰 USD/HKD = 0.12853。
    value = per_share / fx if fx != ONE else per_share
    stub_warnings = _stub_period_warnings(model)
    return {
        "archetype": "roe",
        "value": value,
        "bvps": bvps,
        "adj_bv0": adj_bv0,
        "terminal_bv": terminal_bv,
        "payout_ratio": payout,
        "dilution_factor": dilution,
        "explicit_ri_pv": explicit_ri,
        "terminal_ri_pv": terminal_pv,
        "bridge": bridge_ps * units,
        "bridge_per_share": bridge_ps,
        "raw_equity": per_share * units,
        "implied_pb_reported": per_share / bvps,
        "implied_pb_adjusted": per_share / adj_bv0,
        "warnings": stub_warnings,
        "years": years_out,
    }


def _eval_epv(model, controls):
    mid_margin = _d(controls.get("mid_margin", controls.get("margin")), "controls.mid_margin")
    cycle_years = _d(controls.get("cycle_years", model.get("cycleYears", ZERO)), "controls.cycle_years")
    maint_capex = _d(
        controls.get("maint_capex", controls.get("maintenance", model.get("maintCapex", ZERO))),
        "controls.maint_capex",
    )
    wacc = _d(controls.get("wacc", controls.get("rate")), "controls.wacc")
    g = _d(controls.get("g", model.get("g", ZERO)), "controls.g")
    bridge_credit = _d(controls.get("liquid_credit", controls.get("bridge_credit", model.get("liquid_credit", ONE))), "controls.bridge_credit")
    horizon = _whole_year(_coalesce(model.get("horizon"), 5), "horizon", 1)
    tax = _d(model.get("tax", ZERO), "model.tax")
    da = _d(model.get("da", ZERO), "model.da")
    normal_nwc = _d(model.get("normalNwc", ZERO), "model.normalNwc")
    cycle_nwc = _d(_coalesce(model.get("cycleNwc"), normal_nwc), "model.cycleNwc")
    cycle_mode = _coalesce(model.get("cycleMode"), "peak_to_mid")
    if cycle_mode not in ("peak_to_mid", "trough_to_mid"):
        raise ValueError("cycleMode 须为 peak_to_mid 或 trough_to_mid。")
    wacc_basis = model.get("waccBasis")
    if wacc_basis not in (None, "real", "nominal"):
        raise ValueError("waccBasis 须为 real 或 nominal。")
    reproduction = model.get("reproductionValuePerShare")
    if reproduction is not None:
        reproduction = _d(reproduction, "reproductionValuePerShare")
        if reproduction <= ZERO:
            raise ValueError("每股重置成本须为正。")
    mid_rev = _d(model["midRevenue"], "model.midRevenue")
    cycle_rev = _d(model.get("cycleRevenue", mid_rev), "model.cycleRevenue")
    cycle_margin = _d(controls.get("cycle_margin", model.get("cycleMargin", mid_margin)), "model.cycleMargin")
    cycle_extra_capex = _d(model.get("cycleExtraCapex", ZERO), "model.cycleExtraCapex")
    units = _d(model.get("equityUnits", model.get("shares")), "model.equityUnits")
    fx = _d(model.get("fx", ONE), "model.fx")

    if g != ZERO or wacc <= ZERO:
        raise ValueError("cycle EPV requires zero terminal growth and positive wacc")
    if not (
        mid_rev > ZERO
        and cycle_rev > ZERO
        and units > ZERO
        and fx > ZERO
        and horizon >= 1
        and ZERO <= cycle_years <= Decimal(horizon)
        and maint_capex >= ZERO
        and ZERO <= bridge_credit <= ONE
    ):
        raise ValueError("invalid midRevenue, cycleYears, maint_capex, equityUnits, or fx")

    refund_losses = _model_flag(model, "taxLossRefund", True)
    cycle_nopat = _after_tax(cycle_rev * cycle_margin, tax, refund_losses)
    mid_nopat = _after_tax(mid_rev * mid_margin, tax, refund_losses)
    cycle_fcff = cycle_nopat + da - maint_capex - cycle_extra_capex - cycle_nwc
    mid_owner_earnings = mid_nopat + da - maint_capex - normal_nwc
    if mid_owner_earnings <= ZERO:
        raise ValueError(NONPOSITIVE_OWNER_EARNINGS)
    explicit_pv = ZERO
    years_out = []
    for t in range(1, horizon + 1):
        w = max(ZERO, min(ONE, cycle_years - Decimal(t - 1)))
        fcff = w * cycle_fcff + (ONE - w) * mid_owner_earnings
        pv = fcff / ((ONE + wacc) ** t)
        explicit_pv += pv
        years_out.append({"year": t, "cycle_weight": w, "fcff": fcff, "pv": pv})

    terminal_epv = mid_owner_earnings / wacc
    terminal_pv = terminal_epv / ((ONE + wacc) ** horizon)
    cash_exposure = _d(model.get("cashExposure", ZERO), "model.cashExposure")
    fixed_bridge = _d(model.get("fixedBridge", model.get("bridge", ZERO)), "model.fixedBridge")
    bridge = cash_exposure * bridge_credit + fixed_bridge
    equity_value = explicit_pv + terminal_pv + bridge
    value = equity_value / units / fx
    epv_warnings = [NOMINAL_ZERO_GROWTH] if wacc_basis == "nominal" else []
    epv_warnings.extend(_stub_period_warnings(model))
    return {
        "archetype": "epv",
        "value": value,
        "cycle_mode": cycle_mode,
        "wacc_basis": wacc_basis,
        "warnings": epv_warnings,
        "reproduction_value_per_share": reproduction,
        "epv_to_reproduction": value / reproduction if reproduction is not None else None,
        "cycle_nopat": cycle_nopat,
        "mid_nopat": mid_nopat,
        "cycle_fcff": cycle_fcff,
        "mid_owner_earnings": mid_owner_earnings,
        "explicit_pv": explicit_pv,
        "terminal_epv": terminal_epv,
        "terminal_pv": terminal_pv,
        "bridge": bridge,
        "equity_value": equity_value,
        "years": years_out,
    }


EVALUATORS = {
    "fcff": _eval_fcff,
    "capex": _eval_capex,
    "roe": _eval_roe,
    "epv": _eval_epv,
}


def evaluate_archetype(archetype, model, controls, *, price=None):
    """Evaluate one of the four company archetypes in 42-digit Decimal precision."""
    kind = normalize_archetype(archetype)
    with localcontext(Context(prec=42)):
        res = EVALUATORS[kind](model, controls)
        val = res["value"]
        res["personal_line_one"] = val * TIER_ONE_RATIO if val > ZERO else None
        if price is not None:
            p = _d(price, "price")
            res["price"] = p
            res["discount"] = (ONE - p / val) if val > ZERO else None
            res["price_minus_value"] = p - val
        return res


def _clip_reverse_interval(kind, model, controls, target_key, low, high):
    """Intersect necessary affine model constraints; leave nonlinear guards to probes.

    Terms track coefficient * target + constant plus a conservative rounding
    envelope over the original interval. Cash-flow constraints include that
    envelope: regrouping Decimal operations must not discard forward-legal points.
    Resolve aliases exactly as the forward evaluators do. Strict boundaries are
    left to probing/legal_edge, rather than shifted by an arbitrary fixed epsilon.
    """
    variable = object()
    c = {**controls, target_key: variable}
    lo, hi = low, high
    max_x = max(low.copy_abs(), high.copy_abs())
    cash_constraints = False

    def term(value):
        return (ONE, ZERO, ZERO) if value is variable else (ZERO, _d(value), ZERO)

    def roundoff(magnitude):
        # One ULP bounds a rounded operation anywhere within this magnitude.
        return ONE.scaleb(magnitude.adjusted() - 41) if magnitude else ZERO

    def magnitude(value):
        with localcontext() as ctx:
            ctx.rounding = ROUND_CEILING
            return value[0].copy_abs() * max_x + value[1].copy_abs() + value[2]

    def add(*terms):
        slope = sum((value[0] for value in terms), ZERO)
        intercept = sum((value[1] for value in terms), ZERO)
        if not cash_constraints:
            return slope, intercept, ZERO
        with localcontext() as ctx:
            ctx.rounding = ROUND_CEILING
            count = Decimal(len(terms))
            error = (sum((value[2] for value in terms), ZERO)
                     + count * roundoff(sum((value[0].copy_abs() for value in terms), ZERO)) * max_x
                     + count * roundoff(sum((value[1].copy_abs() for value in terms), ZERO))
                     + count * roundoff(sum((magnitude(value) for value in terms), ZERO)))
        return slope, intercept, error

    def multiply(left, right):
        # Only one control varies; callers use products affine in that control.
        if left[0] != ZERO and right[0] != ZERO:
            raise AssertionError("non-affine reverse constraint")
        slope = left[0] * right[1] if right[0] == ZERO else right[0] * left[1]
        intercept = left[1] * right[1]
        if not cash_constraints:
            return slope, intercept, ZERO
        with localcontext() as ctx:
            ctx.rounding = ROUND_CEILING
            lm, rm = magnitude(left), magnitude(right)
            error = (lm * right[2] + rm * left[2] + left[2] * right[2]
                     + roundoff(slope.copy_abs()) * max_x + roundoff(intercept.copy_abs())
                     + roundoff(lm * rm))
        return slope, intercept, error

    def scale(value, factor):
        return multiply(value, term(factor))

    def divide(value, denominator):
        slope, intercept = value[0] / denominator, value[1] / denominator
        with localcontext() as ctx:
            ctx.rounding = ROUND_CEILING
            error = (value[2] / denominator.copy_abs()
                     + roundoff(slope.copy_abs()) * max_x + roundoff(intercept.copy_abs())
                     + roundoff(magnitude(value) / denominator.copy_abs()))
        return slope, intercept, error

    def positive(value):
        nonlocal lo, hi
        slope, intercept, error = value
        if cash_constraints:
            with localcontext() as ctx:
                ctx.rounding = ROUND_CEILING
                intercept += error
        # Constant/model-only invalidity remains the forward validator's job.
        if slope != ZERO:
            # Round outwards so division cannot trim the legal side of a guard.
            with localcontext() as ctx:
                ctx.rounding = ROUND_FLOOR if slope > ZERO else ROUND_CEILING
                boundary = -intercept / slope
            if slope > ZERO:
                lo = max(lo, boundary)
            else:
                hi = min(hi, boundary)

    def between(value, lower=None, upper=None):
        if lower is not None:
            positive(add(value, scale(term(lower), -ONE)))
        if upper is not None:
            positive(add(term(upper), scale(value, -ONE)))

    def after_tax(ebit, tax):
        factor = add(term(ONE), scale(term(tax), -ONE))
        if _model_flag(model, "taxLossRefund", True):
            return multiply(ebit, factor)
        endpoints = [ebit[0] * x + ebit[1] for x in (lo, hi)]
        if min(endpoints) - ebit[2] >= ZERO:
            return multiply(ebit, factor)
        if max(endpoints) + ebit[2] <= ZERO:
            return ebit
        # Piecewise cash taxes across zero are not a single affine constraint.
        return None

    g = term(c.get("g", model.get("g", ZERO)))
    if kind == "roe":
        roe = term(_coalesce(c.get("roe"), model.get("roe")))
        ke = term(c.get("ke", c.get("wacc", c.get("rate"))))
        terminal = term(_coalesce(c.get("terminal_roe"), c.get("terminalRoe"),
                                  model.get("terminalRoe"), model.get("terminal_roe"),
                                  c.get("roe"), model.get("roe")))
        between(g, ZERO)
        positive(add(ke, scale(g, -ONE)))
        positive(add(terminal, scale(g, -ONE)))
        between(term(c.get("bv_haircut", c.get("haircut", ZERO))), ZERO, ONE)
        between(term(_coalesce(c.get("dilution_factor"), c.get("dilutionFactor"),
                               model.get("dilutionFactor"), model.get("dilution_factor"), ONE)), ZERO, ONE)
        payout = _coalesce(c.get("payout_ratio"), c.get("payoutRatio"),
                           model.get("payoutRatio"), model.get("payout_ratio"))
        if payout is not None:
            p = term(payout)
            between(p, ZERO, Decimal("1.5"))
            # Only one control varies, so ROE * (1 - payout) is affine.
            growth = (scale(roe, ONE - p[1]) if p[0] == ZERO
                      else add(term(roe[1]), scale(p, -roe[1])))
            positive(add(term(ONE), growth))
    else:
        rate = term(c.get("wacc", c.get("rate", model.get("wacc"))) if kind == "fcff"
                    else c.get("wacc", c.get("rate")))
        if kind == "epv":
            between(g, ZERO, ZERO)
            positive(rate)
            between(term(c.get("cycle_years", model.get("cycleYears", ZERO))), ZERO,
                    _coalesce(model.get("horizon"), 5))
        else:
            between(g, ZERO, _d(model["roic"]))
            positive(add(rate, scale(g, -ONE)))
        if kind in ("capex", "epv"):
            between(term(c.get("maint_capex", c.get("maintenance", model.get("maintCapex", ZERO)
                         if kind == "epv" else ZERO))), ZERO)
        if kind == "capex":
            between(term(_coalesce(c.get("expansion_roic"), model.get("expansionRoic"), ZERO)), ZERO)
        if kind == "fcff":
            between(term(_coalesce(c.get("rev_scale"), model.get("rev_scale"), ONE)), ZERO)

    credit = (c.get("liquid_credit", model.get("liquid_credit", ONE)) if kind in ("fcff", "roe")
              else c.get("liquid_credit", c.get("bridge_credit", model.get("liquid_credit", ONE))))
    between(term(credit), ZERO, ONE)

    # A fade permits negative last-year/run-rate FCFF and has a piecewise,
    # nonlinear terminal guard. Keep parameter clipping above, but leave these
    # cash-flow guards to layered probes instead of trimming forward-legal roots.
    legacy_terminal = kind not in ("fcff", "capex") or _fade_years(model) == 0
    # No explicit-period cash flow is required to be positive.
    cash_constraints = True
    if kind == "fcff" and legacy_terminal and target_key in ("margin", "rev_scale"):
        rows = model.get("forecast") or model.get("rows") or []
        if rows:
            row = rows[-1]
            rev = term(row["revenue"])
            selected = not any("adjustableRevenue" in r for r in rows) or row.get("adjustableRevenue")
            rev_scale = term(_coalesce(c.get("rev_scale"), model.get("rev_scale"), ONE))
            if selected:
                rev = scale(rev_scale, rev[1])
            margin_mode = _coalesce(model.get("marginMode"), "flat")
            if margin_mode == "parallel_shift":
                base_steady = _d(_coalesce(model.get("margin"), rows[-1].get("margin")), "model.margin")
                if row.get("adjustableMargin") is False:
                    margin = term(row["margin"])
                else:
                    row_base = _d(_coalesce(row.get("margin"), base_steady), f"forecast[{len(rows)}].margin")
                    margin_ctrl = term(_coalesce(c.get("margin"), model.get("margin"), base_steady))
                    margin = add(margin_ctrl, term(row_base - base_steady))
            else:
                margin = term(c.get("margin", model.get("margin")) if row.get("adjustableMargin") else row["margin"])
            ebit = multiply(rev, margin)
            nopat = after_tax(ebit, _d(row.get("tax", model.get("tax", ZERO))))
            reinvest = term(row.get("netReinvestment", row.get("net_reinvestment", ZERO)))
            if selected and _model_flag(model, "scaleReinvestmentWithRev", False):
                reinvest = scale(rev_scale, reinvest[1])
            if nopat is not None:
                positive(nopat)
                positive(add(nopat, scale(reinvest, -ONE)))
    elif kind == "capex" and legacy_terminal and target_key in ("core_ebit", "firstEbit", "margin", "maint_capex", "maintenance", "expansion_roic"):
        rows = model.get("forecast") or model.get("rows") or []
        if rows and _d(model["roic"]) > ZERO:
            def base_ebit(row, adjustable=True):
                if "ebit" in row:
                    return term(row["ebit"])
                margin = c.get("margin", row.get("margin")) if adjustable and row.get("adjustableMargin") else row["margin"]
                return scale(term(margin), _d(row["revenue"]))

            row = rows[-1]
            core = c.get("core_ebit", c.get("firstEbit"))
            mode = _coalesce(model.get("ebitMode"), "y1_only")
            if mode == "y1_only":
                use_core = bool(row["adjustableEbit"]) if "adjustableEbit" in row else len(rows) == 1
                ebit = term(core) if use_core and core is not None else base_ebit(row)
            else:
                ebit = base_ebit(row)
                selected = not any("adjustableEbit" in r for r in rows) or row.get("adjustableEbit")
                if mode == "parallel_shift" and selected and core is not None:
                    ebit = add(ebit, term(core), scale(base_ebit(rows[0], False), -ONE))
            nopat = after_tax(ebit, _d(row.get("tax", model.get("tax", ZERO))))
            if nopat is not None:
                extra = _d(c.get("extra_capex", ZERO))
                if extra > ZERO:
                    expansion = term(_coalesce(c.get("expansion_roic"), model.get("expansionRoic"), ZERO))
                    nopat = add(nopat, scale(expansion, extra))
                reinvest = term(row.get("netReinvestment", row.get("net_reinvestment", ZERO)))
                use_extra = bool(row["adjustableCapex"]) if "adjustableCapex" in row else len(rows) == 1
                if use_extra:
                    reinvest = add(reinvest, term(extra))
                growth = add(term(ONE), g)
                roic_factor = add(term(ONE), scale(divide(g, _d(model["roic"])), -ONE))
                maint = term(c.get("maint_capex", c.get("maintenance", ZERO)))
                start = _coalesce(model.get("maintStartYear"), len(rows) + 1)
                terminal_maint = multiply(maint, growth) if _d(start) <= len(rows) else maint
                positive(add(multiply(add(nopat, scale(reinvest, -ONE)), growth), scale(terminal_maint, -ONE)))
                positive(add(multiply(multiply(nopat, growth), roic_factor), scale(terminal_maint, -ONE)))
    elif kind == "epv" and target_key in ("mid_margin", "margin", "maint_capex", "maintenance"):
        ebit = scale(term(c.get("mid_margin", c.get("margin"))), _d(model["midRevenue"]))
        nopat = after_tax(ebit, _d(model.get("tax", ZERO)))
        if nopat is not None:
            maint = term(c.get("maint_capex", c.get("maintenance", model.get("maintCapex", ZERO))))
            positive(add(nopat, term(model.get("da", ZERO)), scale(maint, -ONE),
                         scale(term(model.get("normalNwc", ZERO)), -ONE)))

    if lo >= hi:
        raise ValueError(f"{target_key} 按模型约束在原范围 [{low}, {high}] 内不存在可行区间："
                         f"解析裁剪后 [{lo}, {hi}]（下界不小于上界）。")
    return lo, hi


def _implied_anchors(kind, model, base_controls, verified):
    forecast = verified.get("forecast") or []
    if not forecast or kind not in ("capex", "fcff"):
        return None
    base_forecast = None
    try:
        base_forecast = EVALUATORS[kind](model, base_controls).get("forecast")
    except (ValueError, KeyError, TypeError):
        base_forecast = None

    first, last = forecast[0], forecast[-1]
    if kind == "capex":
        y1_ebit, y5_ebit = first["ebit"], last["ebit"]
        base_y1 = base_forecast[0]["ebit"] if base_forecast else None
        base_y5 = base_forecast[-1]["ebit"] if base_forecast else None
        if base_y1 is None or base_y5 is None:
            rows = model.get("forecast") or model.get("rows") or []
            if rows and "ebit" in rows[0] and "ebit" in rows[-1]:
                base_y1 = _d(rows[0]["ebit"], "rows[0].ebit")
                base_y5 = _d(rows[-1]["ebit"], "rows[-1].ebit")
        anchors = {"y1_ebit": y1_ebit, "y5_ebit": y5_ebit}
        if base_y1 is not None and base_y5 is not None:
            d1, d5 = y1_ebit - base_y1, y5_ebit - base_y5
            anchors.update({
                "base_y1_ebit": base_y1,
                "base_y5_ebit": base_y5,
                "y1_vs_base": d1,
                "y5_vs_base": d5,
                "summary": (
                    f"Y1 EBIT {y1_ebit:.2f}（较基期 {base_y1:.2f} 变动 {d1:+.2f}），"
                    f"Y5 EBIT {y5_ebit:.2f}（较基期 {base_y5:.2f} 变动 {d5:+.2f}）"
                ),
            })
        else:
            anchors["summary"] = f"Y1 EBIT {y1_ebit:.2f}，Y5 EBIT {y5_ebit:.2f}"
        return anchors

    y1_margin, y5_margin = first["margin"], last["margin"]
    y1_rev, y5_rev = first["revenue"], last["revenue"]
    anchors = {
        "y1_margin": y1_margin,
        "y5_margin": y5_margin,
        "y1_revenue": y1_rev,
        "y5_revenue": y5_rev,
    }
    if base_forecast:
        bm1, bm5 = base_forecast[0]["margin"], base_forecast[-1]["margin"]
        br1, br5 = base_forecast[0]["revenue"], base_forecast[-1]["revenue"]
        anchors.update({
            "base_y1_margin": bm1,
            "base_y5_margin": bm5,
            "base_y1_revenue": br1,
            "base_y5_revenue": br5,
            "summary": (
                f"Y1 利润率 {_warning_percent(y1_margin)}（基期 {_warning_percent(bm1)}）、营收 {y1_rev:.2f}（基期 {br1:.2f}）；"
                f"Y5 利润率 {_warning_percent(y5_margin)}（基期 {_warning_percent(bm5)}）、营收 {y5_rev:.2f}（基期 {br5:.2f}）"
            ),
        })
    else:
        anchors["summary"] = (
            f"Y1 利润率 {_warning_percent(y1_margin)}、营收 {y1_rev:.2f}；"
            f"Y5 利润率 {_warning_percent(y5_margin)}、营收 {y5_rev:.2f}"
        )
    return anchors


def reverse_solve(
    archetype,
    model,
    base_controls,
    *,
    target_key,
    price,
    low,
    high,
    iterations=130,
    tolerance=Decimal("1e-24"),
):
    """Solve for target_key in [low, high] to match price, then verify forward round-trip."""
    kind = normalize_archetype(archetype)
    with localcontext(Context(prec=42)):
        target_price = _d(price, "price")
        lo = _d(low, "low")
        hi = _d(high, "high")
        if lo >= hi:
            raise ValueError("reverse_solve requires low < high")
        lo, hi = _clip_reverse_interval(kind, model, base_controls, target_key, lo, hi)

        def eval_at(x):
            c = {**base_controls, target_key: x}
            return EVALUATORS[kind](model, c)["value"]

        first_error = None
        probe_cache = {}

        def probe(x):
            nonlocal first_error
            if x not in probe_cache:
                try:
                    probe_cache[x] = eval_at(x)
                except ValueError as exc:
                    if first_error is None:
                        first_error = exc
                    probe_cache[x] = None
            return probe_cache[x]

        def legal_edge(invalid, valid, value):
            # Retain the legal side of the transition even at a strict inequality.
            for _ in range(96):
                mid = (invalid + valid) / 2
                if mid == invalid or mid == valid:
                    break
                candidate = probe(mid)
                if candidate is None:
                    invalid = mid
                else:
                    valid, value = mid, candidate
            return valid, value

        points = [lo + (hi - lo) * i / 31 for i in range(31)] + [hi]
        for level in range(3):
            samples = [probe(point) for point in points]
            if any(value is not None for value in samples):
                break
            if level < 2:
                # Nested quarter subdivisions: 32 -> 125 -> 497 unique points.
                # Existing probes, including invalid ones, are never re-evaluated.
                points = [point for left, right in zip(points, points[1:])
                          for point in (left, *(left + (right - left) * j / 4 for j in (1, 2, 3)))] + [hi]
        if all(value is None for value in samples):
            raise ValueError(
                f"{target_key} 在解析裁剪后的区间 [{lo}, {hi}] 实际采样 {len(probe_cache)} 个点均无可行估值：{first_error}。"
                "这仅为采样探测结果，可能是搜索区间过宽漏掉了极窄可行区，或该区间内确实无解，"
                "建议缩小 [low, high] 后重试。"
            )
        feasible_bounds = []
        start = 0
        while start < len(samples):
            if samples[start] is None:
                start += 1
                continue
            end = start
            while end + 1 < len(samples) and samples[end + 1] is not None:
                end += 1
            left = (points[start], samples[start])
            right = (points[end], samples[end])
            if start:
                left = legal_edge(points[start - 1], *left)
            if end + 1 < len(samples):
                right = legal_edge(points[end + 1], *right)
            feasible_bounds.append((left, right))
            start = end + 1

        flat_target = False
        for (a, v_lo), (b, v_hi) in feasible_bounds:
            if min(v_lo, v_hi) <= target_price <= max(v_lo, v_hi):
                if v_lo != v_hi:
                    break
                flat_target = True
        else:
            if flat_target:
                raise ValueError(f"{target_key} cannot be identified from price: the two bounds give the same valuation")
            value_ranges = [f"[{min(vlo, vhi)}, {max(vlo, vhi)}]"
                            for (_, vlo), (_, vhi) in feasible_bounds]
            raise ValueError(f"target price {target_price} is outside boundary values {', '.join(value_ranges)} "
                             f"for {target_key} in [{lo}, {hi}]")

        increasing = v_hi > v_lo
        for _ in range(iterations):
            mid = (a + b) / Decimal("2")
            v_mid = eval_at(mid)
            if (v_mid >= target_price) if increasing else (v_mid <= target_price):
                b = mid
            else:
                a = mid
        solved = (a + b) / Decimal("2")
        solved_controls = {**base_controls, target_key: solved}
        verified = evaluate_archetype(kind, model, solved_controls, price=target_price)
        error = verified["value"] - target_price
        if abs(error) > tolerance:
            raise ValueError(f"reverse_solve did not converge within {tolerance}: error={error}")
        result = {
            "archetype": kind,
            "target_key": target_key,
            "solved_value": solved,
            "target_price": target_price,
            "recovered_price": verified["value"],
            "roundtrip_error": error,
            "controls": solved_controls,
            "evaluation": verified,
        }
        anchors = _implied_anchors(kind, model, base_controls, verified)
        if anchors is not None:
            result["implied_anchors"] = anchors
        return result


def attribute_spread(archetype, model, low_controls, high_controls, factor_keys=None, factor_labels=None):
    """Average marginal contributions along feasible paths between legal endpoints."""
    kind = normalize_archetype(archetype)
    with localcontext(Context(prec=42)):
        if factor_keys is None:
            all_keys = list(dict.fromkeys([*low_controls.keys(), *high_controls.keys()]))
            factor_keys = [k for k in all_keys if _d(low_controls[k], k) != _d(high_controls[k], k)]
        else:
            factor_keys = list(factor_keys)
        if not factor_keys:
            raise ValueError("attribute_spread requires at least one differing factor")
        if len(factor_keys) > 6:
            raise ValueError("attribute_spread supports at most 6 factors")

        factors = frozenset(factor_keys)
        lo_val = EVALUATORS[kind](model, low_controls)["value"]
        hi_val = EVALUATORS[kind](model, {**low_controls, **{k: high_controls[k] for k in factors}})["value"]
        spread = hi_val - lo_val
        cache = {frozenset(): lo_val, factors: hi_val}
        invalid = set()

        def value_for(active):
            if active not in cache and active not in invalid:
                c = {**low_controls, **{k: high_controls[k] for k in active}}
                try:
                    cache[active] = EVALUATORS[kind](model, c)["value"]
                except ValueError:
                    invalid.add(active)
            return cache.get(active)

        totals = dict.fromkeys(factor_keys, ZERO)
        feasible_paths = 0
        for order in permutations(factor_keys):
            active = frozenset()
            path = [lo_val]
            for k in order:
                active = active | {k}
                path.append(value_for(active))
            if None in path:
                continue
            feasible_paths += 1
            for k, prev, curr in zip(order, path, path[1:]):
                totals[k] += curr - prev

        # If each one-factor order hits an invalid state, only the joint move is observable.
        contributions = {k: amount / feasible_paths for k, amount in totals.items()} if feasible_paths else {}
        joint_contribution = spread if not feasible_paths else ZERO
        reconciled_sum = sum(contributions.values(), joint_contribution)
        if abs(reconciled_sum - spread) > Decimal("1e-24"):
            raise ValueError(f"attribution failed to reconcile: {reconciled_sum} vs {spread}")

        factors_out = {}
        for k, amt in contributions.items():
            label = (factor_labels or {}).get(k, k)
            factors_out[label] = {
                "key": k,
                "low_input": _d(low_controls[k], k),
                "high_input": _d(high_controls[k], k),
                "per_share_contribution": amt,
                "share": (amt / spread) if spread != ZERO else None,
            }
        fallback = {}
        if invalid:
            fallback = {
                "method": "feasible_permutations_fallback",
                "skipped_invalid_combinations": len(invalid),
                "feasible_permutations": feasible_paths,
            }
        if not feasible_paths:
            fallback["joint_contribution"] = {"keys": factor_keys, "per_share_contribution": joint_contribution}
        return {
            **fallback,
            "archetype": kind,
            "low_value": lo_val,
            "high_value": hi_val,
            "spread": spread,
            "reconciled_sum": reconciled_sum,
            "factors": factors_out,
        }


def _model_with_spec_dates(spec, *, model=None):
    model = dict(spec["model"] if model is None else model)
    bridge_obj = spec.get("capital_bridge") if isinstance(spec.get("capital_bridge"), dict) else {}
    balance_raw = _coalesce(
        model.get("balance_date"), model.get("balanceDate"),
        spec.get("balance_date"), bridge_obj.get("balance_date"),
    )
    as_of_raw = _coalesce(
        model.get("valuation_as_of"), model.get("valuationAsOf"),
        spec.get("valuation_as_of"), bridge_obj.get("valuation_as_of"),
    )
    stub_raw = _coalesce(
        model.get("stub_period_fcf"), model.get("stubPeriodFcf"),
        spec.get("stub_period_fcf"), bridge_obj.get("stub_period_fcf"), bridge_obj.get("stubPeriodFcf"),
    )
    if balance_raw is not None and "balance_date" not in model and "balanceDate" not in model:
        model["balance_date"] = balance_raw
    if as_of_raw is not None and "valuation_as_of" not in model and "valuationAsOf" not in model:
        model["valuation_as_of"] = as_of_raw
    if stub_raw is not None and "stub_period_fcf" not in model and "stubPeriodFcf" not in model:
        model["stub_period_fcf"] = stub_raw
    return model


def evaluate_archetype_case(spec, name, *, model=None):
    """Evaluate a named scenario with its own full model when one is supplied."""
    case_model = (spec.get("case_models") or {}).get(name)
    if case_model is not None or model is None:
        model = _model_with_spec_dates(spec, model=case_model)
    return evaluate_archetype(spec["archetype"], model, spec["case_controls"][name], price=spec["price"])


def run_archetype_analysis(spec):
    """Run a complete archetype analysis: reference, reverse solves, investor views, and attributions."""
    kind = normalize_archetype(spec["archetype"])
    price = _d(spec["price"], "price")
    model = _model_with_spec_dates(spec)
    out = {
        "archetype": kind,
        "security": spec.get("security", ""),
        "price": price,
    }
    if "reference_controls" in spec:
        out["reference"] = evaluate_archetype(kind, model, spec["reference_controls"], price=price)
    if "case_controls" in spec:
        out["cases"] = {
            name: evaluate_archetype_case(spec, name, model=model)
            for name in spec["case_controls"]
        }
    if "reverse_cases" in spec:
        out["reverse_valuation"] = [
            reverse_solve(
                kind,
                _model_with_spec_dates(spec, model=spec['reverse_model_overrides'][rc['target_key']])
                if rc['target_key'] in spec.get('reverse_model_overrides', {}) else model,
                rc["base_controls"],
                target_key=rc["target_key"],
                price=rc.get("price", price),
                low=rc["low"],
                high=rc["high"],
            )
            for rc in spec["reverse_cases"]
        ]
    if "views" in spec:
        views_out = []
        for view in spec["views"]:
            endpoints = [
                {
                    "controls": ctrl,
                    **evaluate_archetype(kind, model, ctrl, price=price),
                }
                for ctrl in view["endpoints"]
            ]
            views_out.append({
                "id": view["id"],
                "label": view["label"],
                "condition": view.get("condition", ""),
                "endpoints": endpoints,
            })
        out["views"] = views_out
    if "attributions" in spec:
        out["attributions"] = [
            attribute_spread(
                kind,
                model,
                attr["low_controls"],
                attr["high_controls"],
                factor_keys=attr.get("factor_keys"),
                factor_labels=attr.get("factor_labels"),
            )
            for attr in spec["attributions"]
        ]
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Input JSON specification path")
    parser.add_argument("--output", type=Path, help="Optional output JSON path")
    args = parser.parse_args(argv)
    spec = json.loads(args.input.read_text(encoding="utf-8"))
    result = run_archetype_analysis(spec)
    text = json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
