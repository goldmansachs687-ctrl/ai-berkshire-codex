"""Company study valuations in reporting units, then converted once per quoted share."""

from datetime import date
from decimal import Context, Decimal, InvalidOperation, localcontext
from itertools import permutations
from pathlib import Path
from engines.valuation_archetypes import evaluate_archetype


HERE = Path(__file__).resolve().parent
ENGINES = HERE / "engines"

ZERO = Decimal(0)
ONE = Decimal(1)
GROUPS = {
    "maintenance": {"extra_capex", "maint_capex", "maintenance", "maintStartYear", "expansionRoic", "expansion_roic", "expansionLag"},
    "terminal": {"g", "roic", "terminal_roe", "terminalRoe", "terminalCostRate", "fadeYears", "uncappedTerminal"},
    "capital_bridge": {"cashExposure", "bridge", "fixedBridge", "liquid_credit", "bridge_credit", "bv_haircut", "bridgePerShare", "dilution_factor"},
    "discount_rate": {"wacc", "rate", "ke"},
}
ORDER = ("operating_path", "maintenance", "terminal", "capital_bridge", "discount_rate")


def number(value):
    if isinstance(value, bool):
        raise ValueError("Expected a finite numeric model input")
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("Expected a finite numeric model input") from error
    if not result.is_finite():
        raise ValueError("Expected a finite numeric model input")
    return result


def public(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (tuple, list)):
        return [public(v) for v in value]
    if isinstance(value, dict):
        return {k: public(v) for k, v in value.items()}
    return value


def check_controls(spec, values):
    for control in spec.get("controls", []):
        key = control["key"]
        if key in values and not number(control["min"]) <= number(values[key]) <= number(control["max"]):
            raise ValueError(f"{key} is outside this study's input bounds")


def inputs(case, controls=None, scenario="base"):
    spec = case["valuation"]
    check_controls(spec, controls or {})
    if scenario not in spec["case_controls"]:
        raise ValueError(f"Unknown valuation scenario: {scenario}")
    model = spec.get("case_models", {}).get(scenario, spec["model"])
    values = {**spec["reference_controls"], **spec.get("case_controls", {}).get(scenario, {}), **(controls or {})}
    return model, values


def anchors(rows):
    if len(rows) < 5:
        raise ValueError("Company studies need at least five explicit years for Y1/Y5 anchors")
    return {"y1": rows[0], "y5": rows[4]}


def alerts(case, model, controls, result):
    found = []
    roic = result.get("explicit_incremental_roic")
    if roic is not None and roic > number(model.get("sanityRoicCap", ".50")):
        found.append({"code": "roic", "value": roic})
    if result.get("terminal_pv_share") is not None and result["terminal_pv_share"] > Decimal(".75"):
        warning = {"code": "terminal_share", "value": result["terminal_pv_share"], "years": len(result["forecast"])}
        rate = next((r for r in case["valuation"].get("controls", []) if r["key"] == "wacc"), None)
        if rate:
            for name in ("min", "max"):
                try:
                    alt = calculate(case, model, {**controls, "wacc": rate[name]}, diagnostics=False)
                except ValueError:
                    continue
                warning[name + "_wacc"] = number(rate[name])
                warning[name + "_wacc_value"] = alt["value"]
        found.append(warning)
    if result.get("terminal_cap_triggered"):
        found.append({"code": "terminal_cap"})
    bal = model.get("balance_date", model.get("balanceDate"))
    asof = model.get("valuation_as_of", model.get("valuationAsOf", case["quote"]["date"]))
    if bal and asof and model.get("stub_period_fcf", model.get("stubPeriodFcf")) is None:
        days = (date.fromisoformat(asof[:10]) - date.fromisoformat(bal[:10])).days
        if days > 90:
            found.append({"code": "stale_balance", "value": days})
    if case["archetype"] == "epv" and model.get("waccBasis") == "nominal":
        found.append({"code": "nominal_epv"})
    for segment in case["valuation"]["methods"].get("sotp", {}).get("segments", []):
        if number(segment["enterprise_value"]) < 0:
            found.append({"code": "negative_segment", "id": segment["id"], "value": number(segment["enterprise_value"])})
    return found


def calculate(case, model, controls, *, diagnostics=True):
    """Reconcile the published FCFF convention, including a fractional stub if specified."""
    kind = case["archetype"]
    if kind == "roe" and model.get("lifeInsurer"):
        basis = model.get("bookBasis")
        if basis == "evps":
            model = {**model, "bvps": number(model["evps"])}
        elif basis == "bvps_plus_after_tax_csm":
            model = {**model, "bvps": number(model["bvps"]) + number(model["afterTaxCsmPerShare"])}
        else:
            raise ValueError("Life insurers require EVPS or BVPS plus after-tax CSM")
    native = evaluate_archetype(kind, model, controls)
    fx = number(model.get("fx", 1))
    units = number(model.get("equityUnits", model.get("shares", 1)))
    rows = native.get("forecast", native.get("years"))
    result = {"forecast": rows, "fade_pv": native.get("fade_pv", ZERO), "stub_pv": ZERO,
              "bridge": native["bridge"], "value": native["value"]}
    if kind == "roe":
        result.update(explicit_pv=native["explicit_ri_pv"], terminal_pv=native["terminal_ri_pv"],
                      adj_bv0=native["adj_bv0"], dilution_factor=native["dilution_factor"],
                      equity_value=native["raw_equity"], operating_value=None)
        for row in rows:
            row["roe"] = number(controls.get("roe", model.get("roe")))
    else:
        result.update(explicit_pv=native["explicit_pv"], terminal_pv=native["terminal_pv"],
                      terminal_fcff=native.get("terminal_fcff", native.get("mid_owner_earnings")),
                      explicit_incremental_roic=native.get("explicit_incremental_roic"),
                      terminal_cap_triggered=native.get("terminal_cap_triggered", False))
        # Native Decimal and binary evaluations can differ by a few trillionths
        # on the exact steady-state line. Keep the capped cash, but classify
        # economically indistinguishable caps identically in the two interfaces.
        if result["terminal_cap_triggered"]:
            theory, used = native["theoretical_terminal_fcff"], native["base_terminal_fcff"]
            result["terminal_cap_triggered"] = theory - used > Decimal("1e-12") * max(abs(theory), abs(used))
        if kind == "fcff":
            for row in rows:
                row["ebit"] = row["revenue"] * row["margin"]
        if kind == "epv":
            result["reproduction_value_per_share"] = native["reproduction_value_per_share"]
            result["mid_owner_earnings"] = native["mid_owner_earnings"]
            mid = number(controls.get("mid_margin", controls.get("margin")))
            cyc = number(controls.get("cycle_margin", model.get("cycleMargin", mid)))
            for row in rows:
                weight = row["cycle_weight"]
                rev = weight * number(model.get("cycleRevenue", model["midRevenue"])) + (1 - weight) * number(model["midRevenue"])
                ebit = weight * number(model.get("cycleRevenue", model["midRevenue"])) * cyc + (1 - weight) * number(model["midRevenue"]) * mid
                nopat = weight * native["cycle_nopat"] + (1 - weight) * native["mid_nopat"]
                row.update(revenue=rev, margin=ebit / rev, ebit=ebit, nopat=nopat, net_reinvestment=nopat - row["fcff"])
        if any(k in model for k in ("discountOffset", "stubCash", "terminalCostRate", "uncappedTerminal")):
            if kind != "fcff" or result["fade_pv"]:
                raise ValueError("Stub and recurring terminal costs require an explicit FCFF path")
            wacc = number(controls.get("wacc", model.get("wacc")))
            growth = number(controls.get("g", model.get("g", 0)))
            offset = number(model.get("discountOffset", 0))
            if not 0 <= offset <= 1:
                raise ValueError("The fractional stub must be between zero and one year")
            stub_discount = (1 + wacc) ** offset
            for row in rows:
                row["pv"] /= stub_discount
            result["stub_pv"] = number(model.get("stubCash", 0)) / stub_discount
            result["explicit_pv"] = sum(row["pv"] for row in rows) + result["stub_pv"]
            last = rows[-1]
            cash = native["theoretical_terminal_fcff"] if model.get("uncappedTerminal") else native["terminal_fcff"]
            if model.get("uncappedTerminal"):
                result["terminal_cap_triggered"] = False
            cash -= last["revenue"] * (1 + growth) * number(model.get("terminalCostRate", 0))
            if cash <= 0:
                raise ValueError("Sustainable cash after recurring support must be positive")
            result.update(terminal_fcff=cash, terminal_pv=cash / (wacc - growth) / (1 + wacc) ** (len(rows) + offset))
        result["operating_value"] = result["explicit_pv"] + result["fade_pv"] + result["terminal_pv"]
        result["equity_value"] = result["operating_value"] + result["bridge"]
        result["value"] = result["equity_value"] / units / fx
        if kind in ("fcff", "capex", "epv"):
            op = result["operating_value"]
            result["terminal_pv_share"] = result["terminal_pv"] / op if op > 0 else None
    result["anchors"] = anchors(rows)
    result["warnings"] = alerts(case, model, controls, result) if diagnostics else []
    return result


def reverse_case(case, index=0, controls=None, scenario=None, *, overrides=None):
    """Solve one registered row on the historical or selected scenario path.

    The row's fixed assumptions take precedence over the investor's inputs.
    The older controls argument and the overrides keyword describe the same edits.
    """
    if controls is not None and overrides is not None:
        raise ValueError("Pass edits as either controls or overrides")
    edits = overrides if overrides is not None else (controls or {})
    spec = case["valuation"]
    request = spec["reverse_cases"][index]
    if scenario is None:
        check_controls(spec, edits)
        selected_model = spec["model"]
        selected_controls = {**spec["reference_controls"], **edits}
    else:
        selected_model, selected_controls = inputs(case, edits, scenario)
    model = {**selected_model, **request.get("model", {})}
    key = request["key"]
    fixed = {k: v for k, v in {**selected_controls, **request.get("controls", {})}.items() if k != key}
    fixed_controls = {k: number(v) for k, v in fixed.items()}
    price = number(case["quote"]["value"])
    low, high = (number(request[k]) for k in ("low", "high"))
    if low >= high:
        raise ValueError(f"Invalid reverse bounds for {key}")

    def try_at(x):
        try:
            return calculate(case, model, {**fixed, key: x}, diagnostics=False)
        except ValueError:
            return None

    # Economic bounds can extend beyond the positive-terminal-cash domain.
    # Find the feasible edge, retain its price, and never extrapolate a root.
    a, b = low, high
    left, right = try_at(a), try_at(b)
    if left is None or right is None:
        samples = (low + (high - low) * i / 64 for i in range(65))
        inside = next((x for x in samples if try_at(x) is not None), None)
        if inside is None:
            return {"key": key, "status": "infeasible", "low": low, "high": high, "fixed_controls": fixed_controls}
        def edge(invalid, valid):
            for _ in range(55):
                mid = (valid + invalid) / 2
                if try_at(mid) is None:
                    invalid = mid
                else:
                    valid = mid
            return valid
        a = edge(a, inside) if left is None else a
        b = edge(b, inside) if right is None else b
        left, right = try_at(a), try_at(b)
    result = {"key": key, "fixed_controls": fixed_controls, "low": a, "high": b, "low_price": left["value"], "high_price": right["value"],
              "low_anchors": left["anchors"], "high_anchors": right["anchors"]}
    lv, rv = left["value"], right["value"]
    if price < min(lv, rv) or price > max(lv, rv) or lv == rv:
        nearest_bound, nearest = (a, left) if abs(lv - price) <= abs(rv - price) else (b, right)
        return {**result, "status": "outside", "anchors": nearest["anchors"], "nearest_bound": nearest_bound,
                "nearest_price": nearest["value"], "boundary_gap": nearest["value"] - price}
    for _ in range(100):
        mid = (a + b) / 2
        if (calculate(case, model, {**fixed, key: mid}, diagnostics=False)["value"] < price) == (rv > lv):
            a = mid
        else:
            b = mid
    solved = (a + b) / 2
    solved_controls = {**fixed, key: solved}
    check = calculate(case, model, solved_controls, diagnostics=False)
    return {**result, "status": "solved", "controls": solved_controls, "solved_value": solved,
            "recovered_price": check["value"], "roundtrip_error": check["value"] - price, "anchors": check["anchors"]}


def factor_of(key):
    return next((group for group, keys in GROUPS.items() if key in keys), "operating_path")


def attribution(case):
    low = inputs(case, scenario="conservative")
    high = inputs(case, scenario="upside")
    low_value = calculate(case, *low, diagnostics=False)["value"]
    high_value = calculate(case, *high, diagnostics=False)["value"]
    changes = {}
    for slot, (start, end) in enumerate(zip(low, high)):
        for key in sorted(start.keys() | end.keys()):
            if start.get(key) != end.get(key):
                changes.setdefault(factor_of(key), []).append((slot, key))
    groups = [key for key in ORDER if key in changes]
    cache = {}
    def intermediate(active):
        if active not in cache:
            merged = [row.copy() for row in low]
            for group in active:
                for slot, key in changes[group]:
                    if key in high[slot]:
                        merged[slot][key] = high[slot][key]
                    else:
                        merged[slot].pop(key, None)
            try:
                cache[active] = calculate(case, *merged, diagnostics=False)["value"]
            except ValueError:
                cache[active] = None
        return cache[active]
    factors = []
    for ordering in permutations(groups):
        active = frozenset()
        prev = low_value
        factors = []
        for group in ordering:
            active = active | {group}
            value = intermediate(active)
            if value is None:
                break
            factors.append({"key": group, "amount": value - prev})
            prev = value
        else:
            break
    else:
        factors = [{"key": "joint", "amount": high_value-low_value}]
    return {"low_value": low_value, "high_value": high_value, "spread": high_value-low_value, "factors": factors}


def method_values(case, controls=None, scenario="base", changes=None):
    """Each auxiliary method keeps its own disclosed earnings basis and capital bridge."""
    model, assumptions = inputs(case, controls, scenario)
    fx = number(model.get("fx", 1))
    price = number(case["quote"]["value"])
    result = {"dcf": calculate(case, model, assumptions) if case["archetype"] != "roe" else {"unavailable": True}}
    for key in ("epv", "sotp", "forward", "pe"):
        row = {**case["valuation"]["methods"][key], **(changes or {}).get(key, {})}
        if row.get("unavailable"):
            result[key] = {"unavailable": True, "value": None}
            continue
        def n(field, default=None):
            return number(row.get(field, default))
        if key == "pe":
            shares = n("diluted_shares")
            if shares <= 0:
                raise ValueError("Diluted shares must be positive")
            eps = n("net_income") / shares / fx
            mult = n("pe_multiple") if row.get("pe_multiple") is not None else None
            if mult is not None and mult <= 0:
                raise ValueError("P/E must be positive")
            result[key] = {"eps": eps, "implied_pe": price / eps if eps > 0 else None, "pe_multiple": mult,
                           "value": eps * mult if eps > 0 and mult is not None else None}
            continue
        bridge, shares = n("capital_bridge"), n("shares")
        if shares <= 0:
            raise ValueError("Shares must be positive")
        if key == "epv":
            reductions = [n(k, 0) for k in ("maintenance_capex", "maintenance_nwc_investment", "maintenance_lease_cost", "sbc_adjustment")]
            if min(n("depreciation_amortization"), *reductions) < 0:
                raise ValueError("Depreciation and maintenance costs must be nonnegative")
            owner = n("normalized_nopat") + n("depreciation_amortization") - sum(reductions)
            if n("wacc") <= 0:
                raise ValueError("EPV requires positive WACC")
            if owner <= 0:
                result[key] = {"unavailable": True, "owner_earnings": owner, "value": None}
                continue
            ev = owner / n("wacc")
            result[key] = {"owner_earnings": owner, "wacc": n("wacc")}
        elif key == "sotp":
            revised = row.get("segment_values", {})
            if revised.keys() - {item["id"] for item in row["segments"]}:
                raise ValueError("Unknown SOTP segment")
            segments = [{"id": item["id"], "enterprise_value": number(revised.get(item["id"], item["enterprise_value"]))}
                        for item in row["segments"]]
            if len({item["id"] for item in segments}) != len(segments) or len(segments) < 2:
                raise ValueError("SOTP requires distinct identified parts")
            overhead = n("unallocated_cost_pv", 0)
            if overhead < 0:
                raise ValueError("Unallocated cost must be nonnegative")
            ev = sum(item["enterprise_value"] for item in segments) - overhead
            result[key] = {"segments": segments, "overhead": overhead,
                           "warnings": [{"code": "negative_segment", "id": s["id"], "value": s["enterprise_value"]}
                                        for s in segments if s["enterprise_value"] < 0]}
        else:
            market_ev = price * shares * fx - bridge
            result[key] = {"market_ev": market_ev, "bridge": bridge, "shares": shares}
            for metric, price_key in (("ebit","value"), ("fcff","fcff_value")):
                target = n(metric) if row.get(metric) is not None else None
                multiple = "ev_" + metric + "_multiple"
                mult = n(multiple) if row.get(multiple) is not None else None
                if mult is not None and mult <= 0:
                    raise ValueError("An enterprise multiple must be positive")
                valid = target is not None and target > 0
                result[key].update({metric: target, multiple: mult, "implied_ev_" + metric: market_ev / target if valid else None,
                                    price_key: (target * mult + bridge) / shares / fx if valid and mult is not None else None})
            continue
        equity = ev + bridge
        result[key].update(operating_value=ev, bridge=bridge, equity_value=equity, value=equity / shares / fx)
        if key == "epv" and row.get("book_equity") is not None:
            result[key]["book_per_share"] = n("book_equity") / shares / fx
    return result


def snapshot(case):
    with localcontext(Context(prec=42)):
        spec = case["valuation"]
        reference = calculate(case, spec["model"], spec["reference_controls"])
        cases = {name: calculate(case, *inputs(case, scenario=name)) for name in ("conservative", "base", "upside")}
        for name, original in spec.get("expected_cases", {}).items():
            if abs(cases[name]["value"] - number(original)) > Decimal("1e-7"):
                raise ValueError(f"{case['symbol']} {name}: model differs from the documented reference value")
        if number(case["quote"]["value"]) <= 0:
            raise ValueError("A historical reverse valuation requires a positive quote")
        reverses = [reverse_case(case, i) for i in range(len(spec["reverse_cases"]))]
        return public(dict(reference=reference, cases=cases, reverse=reverses, attribution=attribution(case),
                           methods=method_values(case), warnings=reference["warnings"]))


def browser_engine():
    sources = ",\n".join(
        kind + ": " + (ENGINES / f"assumption_panel_{kind}.js").read_text(encoding="utf-8")
        for kind in ("fcff", "capex", "roe", "epv")
    )
    return (HERE / "cases/study-model.js").read_text(encoding="utf-8").replace("/* ARCHETYPE_EVALUATORS */", sources)
