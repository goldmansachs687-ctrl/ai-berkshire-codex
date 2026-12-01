"""Offline, simultaneous per-share scenario shocks for a model portfolio."""

from collections.abc import Mapping
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
import re


SCENARIOS = {
    "bear": "保守值",
    "base": "基准值",
    "bull": "顺利值",
    "first_tier": "一档线",
}
DOWNSIDE_KEYS = ("bear", "first_tier")
DISCLAIMER = "实际交易与仓位由投资者决定"
CASE_KEYS = {
    "bear": ("bear", "conservative"),
    "base": ("base",),
    "bull": ("bull", "upside"),
}
UNIT_FIELDS = {
    "USD": ("per_ads_usd", "per_share_usd"),
    "HKD": ("per_share_hkd",),
    "CNY": ("per_share_cny",),
}
ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)
DECIMAL_CONTEXT = Context(prec=50, rounding=ROUND_HALF_EVEN)


def _decimal(value, label, *, minimum=ZERO, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, str, Decimal)):
        raise ValueError(f"{label} must be a Decimal, integer, or decimal string")
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{label} must be a finite decimal") from exc
    if not result.is_finite() or result < minimum or (maximum is not None and result > maximum):
        raise ValueError(f"{label} is out of range or non-finite")
    return result


def _currency(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError(f"{label} must be a three-letter uppercase currency code")
    return value


def _symbol(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]*", value.upper()):
        raise ValueError("symbol must be a security identifier")
    value = value.upper()
    if value.endswith(".HK") and value[:-3].isdigit():
        return f"{int(value[:-3]):04d}.HK"
    return value


def _matching_cases(block):
    if not isinstance(block, Mapping):
        return None
    cases = {
        scenario: next((block[key] for key in aliases if key in block), None)
        for scenario, aliases in CASE_KEYS.items()
    }
    return cases if all(value is not None for value in cases.values()) else None


def _case_value(row, currency, label):
    if isinstance(row, Mapping):
        if isinstance(row.get("values"), Mapping):
            row = row["values"]
        fields = ("per_share_quote_ccy", *UNIT_FIELDS.get(currency, ()))
        explicit_units = any(key in row for keys in UNIT_FIELDS.values() for key in keys)
        if not explicit_units and row.get("per_share_currency") in (None, currency):
            fields += ("per_share", "value", "price")
        value = next((row[key] for key in fields if row.get(key) is not None), None)
        if value is None:
            raise ValueError(f"{label} has no per-share value in {currency}")
        return _decimal(value, label)
    return _decimal(row, label)


def _normalize_snapshot(model, cases, currency, source):
    values = {name: _case_value(case, currency, name) for name, case in cases.items()}
    if not values["bear"] <= values["base"] <= values["bull"]:
        raise ValueError("scenario prices must satisfy bear <= base <= bull")
    first_tier = model.get("first_tier", model.get("first_price_line"))
    if first_tier is None:
        first_tier = values["base"] * Decimal("0.80")
    return {
        "currency": currency,
        **values,
        "first_tier": _decimal(first_tier, "first_tier"),
        "source": source,
    }


def load_valuation_snapshot(spec):
    """Read the scenario values carried by the synthetic market fixture."""
    if not isinstance(spec, Mapping):
        raise ValueError("valuation snapshot must be an object")
    with localcontext(DECIMAL_CONTEXT):
        cases = _matching_cases(spec)
        if cases is None:
            raise ValueError("inline valuation requires bear, base, and bull")
        return _normalize_snapshot(spec, cases, _currency(spec.get("currency"), "valuation currency"), "inline")


def _impact(change, nav):
    return {"change_amount": change, "change_pct": change * HUNDRED / nav}


def _scenario(positions, snapshots, nav, name):
    by_symbol = {}
    sector_changes = {}
    for symbol, holding in positions.items():
        strike = snapshots[symbol][name]
        # Reprice the base-currency mark at fixed FX. Using the marked value
        # also keeps a no-shock scenario exact for repeating fractional shares.
        price = holding["price"]
        change = holding["market_value"] * (strike - price) / price
        sector = holding["sector_group"]
        by_symbol[symbol] = {"scenario_price": strike, **_impact(change, nav)}
        sector_changes[sector] = sector_changes.get(sector, ZERO) + change
    change = sum(sector_changes.values(), ZERO)
    total = _impact(change, nav)
    return {
        "stressed_nav": nav + change,
        **total,
        "drawdown_pct": max(ZERO, -total["change_pct"]),
        "by_symbol": by_symbol,
        "by_sector": {sector: _impact(delta, nav) for sector, delta in sector_changes.items()},
    }


def _summary_positions(summary, base_currency):
    positions = {}
    holdings = summary["positions"]
    if not isinstance(holdings, Mapping):
        raise ValueError("positions must be an object keyed by symbol")
    # Match the ledger's ordering before finite-precision Decimal summation.
    for raw_symbol in sorted(holdings, key=str):
        holding = holdings[raw_symbol]
        symbol = _symbol(raw_symbol)
        if symbol in positions:
            raise ValueError(f"duplicate holding after symbol normalization: {raw_symbol}")
        currency = _currency(holding["currency"], f"{symbol} currency")
        rate = _decimal(holding["fx_rate"], f"{symbol} fx_rate")
        price = _decimal(holding["price"], f"{symbol} price")
        if not rate or not price or (currency == base_currency and rate != ONE):
            raise ValueError(f"invalid current quote or FX conversion for {symbol}")
        positions[symbol] = {
            "sector_group": holding["sector_group"],
            "currency": currency,
            "quantity": _decimal(holding["quantity"], f"{symbol} quantity"),
            "price": price,
            "fx_rate": rate,
            "market_value": _decimal(holding["market_value"], f"{symbol} market_value"),
        }
    return positions


def _what_if_position(proposal, symbol, base_currency, summary):
    currency = _currency(proposal.get("currency"), f"{symbol} currency")
    sector = proposal.get("sector_group")
    if not isinstance(sector, str) or sector not in summary["sector_caps_pct"]:
        raise ValueError(f"unknown sector_group for {symbol}: {sector}")
    mapped = {_symbol(key): value for key, value in summary.get("symbol_sectors", {}).items()}
    if mapped and mapped.get(symbol) != sector:
        raise ValueError(f"{symbol} is not assigned to {sector} in the mandate")
    price = _decimal(proposal.get("price"), f"{symbol} price")
    rate = _decimal(proposal.get("fx_rate", ONE if currency == base_currency else None), f"{symbol} fx_rate")
    if not price or not rate or (currency == base_currency and rate != ONE):
        raise ValueError(f"invalid entry quote or FX conversion for {symbol}")
    return {
        "sector_group": sector, "currency": currency, "price": price, "fx_rate": rate,
        "quantity": ZERO, "market_value": ZERO,
    }


def _what_if(summary, positions, snapshots, alternatives, what_if, nav, cash, base_currency):
    if not isinstance(what_if, Mapping):
        raise ValueError("what_if must be an object")
    symbol = _symbol(what_if.get("symbol"))
    target = _decimal(what_if.get("target_pct"), "target_pct", maximum=HUNDRED)
    holding = positions.get(symbol)
    if holding is None:
        holding = _what_if_position(what_if, symbol, base_currency, summary)
    sector = holding["sector_group"]
    cap = _decimal(summary["sector_caps_pct"][sector], "sector cap", maximum=HUNDRED)
    single_cap = _decimal(summary["single_name_cap_pct"], "single-name cap", maximum=HUNDRED)
    current_value = holding["market_value"]
    target_amount = nav * target / HUNDRED
    cash_after = cash - (target_amount - current_value)
    others = sum(
        (position["market_value"] for key, position in positions.items() if key != symbol
         and position["sector_group"] == sector),
        ZERO,
    )
    exposure = (others + target_amount) * HUNDRED / nav
    reasons = []
    if target > single_cap:
        reasons.append("single_name_cap")
    if (others + target_amount) * HUNDRED > nav * cap:
        reasons.append("sector_cap")
    if cash_after < ZERO:
        reasons.append("insufficient_cash")

    before = {name: _scenario(positions, snapshots, nav, name) for name in DOWNSIDE_KEYS}
    after = None
    change = None
    if cash_after >= ZERO:
        proposed = positions.copy()
        proposed_snapshots = snapshots.copy()
        if target_amount:
            unit_value = holding["price"] * holding["fx_rate"]
            proposed[symbol] = {**holding, "market_value": target_amount, "quantity": target_amount / unit_value}
            if symbol not in proposed_snapshots:
                proposed_snapshots[symbol] = _load_position_valuation(symbol, holding, alternatives)
        else:
            proposed.pop(symbol, None)
        after = {name: _scenario(proposed, proposed_snapshots, nav, name) for name in DOWNSIDE_KEYS}
        change = {
            name: {
                "change_amount": after[name]["change_amount"] - before[name]["change_amount"],
                "drawdown_pct": after[name]["drawdown_pct"] - before[name]["drawdown_pct"],
            }
            for name in DOWNSIDE_KEYS
        }
    return {
        "symbol": symbol,
        "current_pct": current_value * HUNDRED / nav,
        "target_pct": target,
        "cash_after": cash_after,
        "sector_group": sector,
        "allowed": not reasons,
        "block_reasons": reasons,
        "conviction_inputs": {
            "sector_exposure_pct": exposure, "sector_cap_pct": cap, "portfolio_mandate": True,
        },
        "replay_marks": {
            key: {field: position[field] for field in ("price", "currency", "fx_rate")}
            for key, position in positions.items() if key != symbol
        },
        "before": before,
        "after": after,
        "change": change,
    }


def _load_position_valuation(symbol, holding, valuations):
    if symbol not in valuations:
        raise ValueError(f"missing comparable valuation snapshot for {symbol}")
    snapshot = load_valuation_snapshot(valuations[symbol])
    if snapshot["currency"] != holding["currency"]:
        raise ValueError(f"valuation currency for {symbol} must match its quote currency {holding['currency']}")
    return snapshot


def evaluate_risk(summary, valuations, what_if=None):
    """Return signed NAV changes and downside from all securities repricing simultaneously.

    FX and cash are held fixed in scenarios. A What-If rebalances at the
    supplied current quote, without costs, using cash and fractional shares.
    """
    if not isinstance(valuations, Mapping):
        raise ValueError("valuations must be an object keyed by symbol")
    alternatives = {}
    for name, spec in valuations.items():
        symbol = _symbol(name)
        if symbol in alternatives:
            raise ValueError(f"duplicate valuation after symbol normalization: {name}")
        alternatives[symbol] = spec
    with localcontext(DECIMAL_CONTEXT):
        base_currency = _currency(summary["base_currency"], "portfolio base_currency")
        nav = _decimal(summary["nav"], "NAV")
        if nav == ZERO:
            raise ValueError("NAV must be positive")
        cash = _decimal(summary["cash"], "cash")
        positions = _summary_positions(summary, base_currency)
        if cash + sum((holding["market_value"] for holding in positions.values()), ZERO) != nav:
            raise ValueError("portfolio NAV must reconcile to cash and holdings")
        snapshots = {
            symbol: _load_position_valuation(symbol, holding, alternatives)
            for symbol, holding in positions.items()
        }
        result = {
            "base_currency": base_currency,
            "nav": nav,
            "scenarios": {name: _scenario(positions, snapshots, nav, name) for name in SCENARIOS},
            "valuation_sources": {symbol: info["source"] for symbol, info in snapshots.items()},
            "disclaimer": DISCLAIMER,
        }
        if what_if is not None:
            result["what_if"] = _what_if(
                summary, positions, snapshots, alternatives, what_if, nav, cash, base_currency,
            )
        return result
