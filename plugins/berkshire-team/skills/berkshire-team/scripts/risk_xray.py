"""Offline, simultaneous per-share scenario shocks for a model portfolio."""

from collections.abc import Mapping
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from html import escape
from pathlib import Path
import re

from delivery_dependencies import read_file


SCENARIOS = {
    "bear": "保守值",
    "base": "基准值",
    "bull": "顺利值",
    "first_tier": "一档线",
}
SECTOR_LABELS = {
    "china_online_consumer": "中国线上消费与商家投放",
    "china_brand_consumer": "中国品牌消费",
    "ai_infrastructure": "AI 基础设施",
    "consumer_frequency": "居民消费频次",
}
DOWNSIDE_KEYS = ("bear", "first_tier")
DISCLAIMER = "实际交易与仓位由投资者决定"
MODEL_FILES = (
    "valuation-methods.json", "model-output.json", "valuation-results.json",
    "model-details.json", "valuation-output.json", "valuation-summary.json",
)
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


def _read_json(path):
    if path.suffix != ".json":
        raise ValueError(f"expected a local JSON model file: {path}")
    model = read_file(path.parent, path.name, parse_float=Decimal)[2]
    if not isinstance(model, Mapping):
        raise ValueError(f"valuation data must be an object: {path}")
    return model


def _matching_cases(block):
    if not isinstance(block, Mapping):
        return None
    cases = {
        scenario: next((block[key] for key in aliases if key in block), None)
        for scenario, aliases in CASE_KEYS.items()
    }
    return cases if all(value is not None for value in cases.values()) else None


def _case_group(model):
    for key in ("cases", "scenarios", "dcf_scenarios"):
        values = _matching_cases(model.get(key))
        if values is not None:
            return values
    values = _matching_cases(model)
    if values is not None:
        return values
    methods = model.get("methods", {})
    if not isinstance(methods, Mapping):
        return None
    case_groups = []
    for method in methods.values():
        if not isinstance(method, Mapping) or method.get("status") != "computed":
            continue
        values = method.get("values")
        if isinstance(values, Mapping):
            for block in (values.get("cases"), values.get("scenarios"), values):
                cases = _matching_cases(block)
                if cases is not None:
                    case_groups.append(cases)
                    break
    if len(case_groups) > 1:
        raise ValueError("multiple valuation methods have scenarios; supply an explicit scenario snapshot")
    return next(iter(case_groups), None)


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


def _model_candidates(directory):
    yield from (directory / name for name in MODEL_FILES)
    manifest = directory / "valuation-manifest.json"
    if manifest.is_file():
        outputs = _read_json(manifest).get("outputs", [])
        if not isinstance(outputs, list):
            raise ValueError(f"manifest outputs must be an array: {manifest}")
        for name in outputs:
            # Run manifests select filenames only; use valuation_file for any other layout.
            if isinstance(name, str) and Path(name).name == name and name not in MODEL_FILES:
                path = directory / name
                if path.suffix == ".json":
                    yield path


def _denominated_currency(model, cases, supplied):
    quote = model.get("quote_currency")
    if quote is None and isinstance(model.get("security"), Mapping):
        quote = model["security"].get("quote_currency")
    if quote is None:
        labels = set()
        for case in cases.values():
            if isinstance(case, Mapping):
                values = case.get("values", case)
                if isinstance(values, Mapping):
                    labels.update(
                        code for code, keys in UNIT_FIELDS.items() if any(key in values for key in keys)
                    )
        # Legacy output often carries values in both report and quote currency.
        # The caller's currency then selects the corresponding per-share field.
        if len(labels) == 1:
            quote = labels.pop()
        elif not labels and model.get("currency") is not None:
            quote = model["currency"]
    if supplied is not None and quote is not None and supplied != quote:
        raise ValueError(f"snapshot currency {quote} does not match requested {supplied}")
    return _currency(quote if quote is not None else supplied, "valuation currency")


def load_valuation_snapshot(spec, *, valuation_root=None, symbol=None):
    """Read one inline scenario triple or a read-only, local model reference.

    Relative paths resolve against valuation_root. Legacy outputs with no
    unambiguous quote denomination require an explicit currency in the spec.
    """
    if not isinstance(spec, Mapping):
        raise ValueError("valuation snapshot must be an object")
    supplied = spec.get("currency")
    if supplied is not None:
        supplied = _currency(supplied, "valuation currency")
    refs = [key for key in ("run_dir", "valuation_file") if key in spec]
    with localcontext(DECIMAL_CONTEXT):
        if not refs:
            cases = _matching_cases(spec)
            if cases is None:
                raise ValueError("inline valuation requires bear, base, and bull")
            return _normalize_snapshot(spec, cases, _currency(supplied, "valuation currency"), "inline")
        if len(refs) != 1 or any(key in spec for key in CASE_KEYS):
            raise ValueError("choose an inline snapshot, run_dir, or valuation_file")
        ref = spec[refs[0]]
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError(f"{refs[0]} must be a local path")
        path = Path(ref)
        if not path.is_absolute():
            path = Path(valuation_root or ".") / path
        is_dir = refs[0] == "run_dir"
        directory = path if is_dir else path.parent
        identity = directory / "run.json"
        if symbol is not None and identity.is_file():
            run_symbol = _read_json(identity).get("symbol")
            if run_symbol is not None and _symbol(run_symbol) != _symbol(symbol):
                raise ValueError(f"run symbol {run_symbol} does not match {symbol}")
        candidates = _model_candidates(path) if is_dir else (path,)
        for candidate in candidates:
            if not candidate.is_file():
                continue
            model = _read_json(candidate)
            cases = _case_group(model)
            if cases is not None:
                actual_symbol = model.get("symbol")
                if symbol is not None and actual_symbol is not None and _symbol(actual_symbol) != _symbol(symbol):
                    raise ValueError(f"model symbol {actual_symbol} does not match {symbol}")
                annotated = {**model, "first_tier": spec["first_tier"]} if "first_tier" in spec else model
                currency = _denominated_currency(model, cases, supplied)
                return _normalize_snapshot(annotated, cases, currency, str(candidate))
        raise ValueError(f"no comparable bear/base/bull scenario set in {path}")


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


def _what_if(summary, positions, snapshots, alternatives, what_if, nav, cash, base_currency, valuation_root):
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
                proposed_snapshots[symbol] = _load_position_valuation(symbol, holding, alternatives, valuation_root)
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


def _load_position_valuation(symbol, holding, valuations, valuation_root):
    if symbol not in valuations:
        raise ValueError(f"missing comparable valuation snapshot for {symbol}")
    snapshot = load_valuation_snapshot(valuations[symbol], valuation_root=valuation_root, symbol=symbol)
    if snapshot["currency"] != holding["currency"]:
        raise ValueError(f"valuation currency for {symbol} must match its quote currency {holding['currency']}")
    return snapshot


def evaluate_risk(summary, valuations, what_if=None, *, valuation_root=None):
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
            symbol: _load_position_valuation(symbol, holding, alternatives, valuation_root)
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
                summary, positions, snapshots, alternatives, what_if, nav, cash, base_currency, valuation_root,
            )
        return result


def sector_label(group):
    return SECTOR_LABELS.get(group, group)


def format_html_money(value, currency, *, signed=False):
    with localcontext(DECIMAL_CONTEXT):
        sign = "+" if signed else ""
        amount = format(value, f"{sign},.2f").replace("-", "−")
    return f"{amount} {currency}"


def _risk_tables(data, *, html=False):
    currency = data["base_currency"]

    def money(value, *, signed=False):
        if html:
            return format_html_money(value, currency, signed=signed)
        return f"{value:+.2f}" if signed else f"{value:.2f}"

    scenarios = []
    contributions = []
    for name, label in SCENARIOS.items():
        case = data["scenarios"][name]
        scenarios.append((label, money(case["stressed_nav"]), money(case["change_amount"], signed=True),
                          f'{case["change_pct"]:+.2f}%', f'{case["drawdown_pct"]:.2f}%'))
        for kind, rows in (("标的", case["by_symbol"]), ("赛道", case["by_sector"])):
            for key, item in rows.items():
                shown_key = sector_label(key) if html and kind == "赛道" else key
                contributions.append((label, kind, shown_key, money(item["change_amount"], signed=True),
                                      f'{item["change_pct"]:+.2f}%'))
    yield "组合情景", ("情景", f"NAV（{currency}）", f"净值变化（{currency}）", "变化率", "回撤"), scenarios
    yield "风险贡献", ("情景", "层级", "标的或赛道", f"净值贡献（{currency}）", "净值贡献率"), contributions


def _what_if_display(data, *, html=False):
    proposal = data.get("what_if")
    if proposal is None:
        return None
    reasons = {
        "single_name_cap": "超过单票上限", "sector_cap": "超过赛道上限", "insufficient_cash": "现金不足",
    }
    decision = "限额检查通过" if proposal["allowed"] else "拦截 · " + "、".join(
        reasons[reason] for reason in proposal["block_reasons"]
    )
    cap_info = proposal["conviction_inputs"]
    group = sector_label(proposal["sector_group"]) if html else proposal["sector_group"]
    detail = (
        f'{proposal["symbol"]} {proposal["current_pct"]:.2f}% → {proposal["target_pct"]:.2f}%'
        f'。{group} 合并暴露 {cap_info["sector_exposure_pct"]:.2f}%'
        f'，上限 {cap_info["sector_cap_pct"]:.2f}%。{decision}。'
    )
    currency = data["base_currency"]

    def money(value):
        return format_html_money(value, currency, signed=True) if html else f"{value:+.2f}"

    rows = []
    for name in DOWNSIDE_KEYS:
        before = proposal["before"][name]
        after = None if proposal["after"] is None else proposal["after"][name]
        rows.append((
            SCENARIOS[name], money(before["change_amount"]), f'{before["drawdown_pct"]:.2f}%',
            "—" if after is None else money(after["change_amount"]),
            "—" if after is None else f'{after["drawdown_pct"]:.2f}%',
            "—" if after is None else f'{proposal["change"][name]["drawdown_pct"]:+.2f}',
        ))
    headers = ("情景", f"调仓前净值变化（{currency}）", "调仓前回撤",
               f"拟议调仓后净值变化（{currency}）", "拟议调仓后回撤", "回撤差（百分点）")
    return detail, headers, rows


def _markdown_text(value):
    text = escape(str(value), quote=False)
    return re.sub(r"([\\`*_{\[\]|])", r"\\\1", text.replace("\r", " ").replace("\n", " "))


def _markdown_table(headers, rows):
    def line(cells):
        return "| " + " | ".join(_markdown_text(cell) for cell in cells) + " |"

    return "\n".join((line(headers), line(["---"] * len(headers)), *(line(row) for row in rows)))


def render_risk_markdown(data):
    """Return Markdown for the offline dashboard."""
    sections = [
        "## Risk X-Ray 组合压力测试",
        "各持仓同时按情景价重估，现金和汇率沿用报价快照。"
        + data["disclaimer"] + "。",
    ]
    with localcontext(DECIMAL_CONTEXT):
        tables, preview = list(_risk_tables(data)), _what_if_display(data)
    for label, headers, rows in tables:
        sections.extend((f"### {label}", _markdown_table(headers, rows) if rows else "组合暂无持仓。"))
    if preview is not None:
        detail, headers, rows = preview
        sections.extend(("### 拟议仓位测算", _markdown_text(detail), _markdown_table(headers, rows)))
    return "\n\n".join(sections)


def _html_table(headers, rows):
    def cells(row, *, header=False):
        if header:
            fields = "".join(f'<th scope="col">{escape(str(item))}</th>' for item in row)
        else:
            fields = []
            for i, item in enumerate(row):
                tag, attrs = ("th", ' scope="row"') if i == 0 else ("td", "")
                value = str(item)
                if re.fullmatch(r"[+−-]?[\d,]+\.\d{2}(?:%| [A-Z]{3})?", value):
                    attrs += ' class="risk-number"'
                    value = value.replace("-", "−")
                fields.append(f"<{tag}{attrs}>{escape(value)}</{tag}>")
            fields = "".join(fields)
        return f"<tr>{fields}</tr>"

    return (
        '<div class="risk-table-scroll" tabindex="0" aria-label="情景数据表"><table><thead>'
        + cells(headers, header=True) + "</thead><tbody>"
        + "".join(cells(row) for row in rows) + "</tbody></table></div>"
    )


def render_risk_html(data, *, live_market=None):
    """Return HTML for the offline dashboard."""
    parts = [
        '<section id="risk-xray" aria-labelledby="risk-xray-heading">'
        '<style>#risk-xray .risk-table-scroll{overflow:auto}#risk-xray .risk-number'
        '{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}'
        '#risk-xray .risk-static>summary{cursor:pointer;padding:.75rem 0;font-weight:650}'
        '#risk-xray .risk-static tbody th{font-weight:500}</style>'
        '<h2 id="risk-xray-heading">Risk X-Ray 组合压力测试</h2>',
        "<p>各持仓同时按情景价重估，现金和汇率沿用报价快照。"
        + escape(data["disclaimer"]) + "。</p>",
    ]
    if live_market is not None:
        from risk_xray_live import render_live_risk

        parts.append(render_live_risk(live_market))
        parts.append('<details class="risk-static"><summary>账本快照情景与归因</summary>')
    with localcontext(DECIMAL_CONTEXT):
        tables = list(_risk_tables(data, html=True))
        preview = _what_if_display(data, html=True) if live_market is None else None
    for label, headers, rows in tables:
        parts.extend((f"<h3>{escape(label)}</h3>", _html_table(headers, rows) if rows else "<p>组合暂无持仓。</p>"))
    if preview is not None:
        detail, headers, rows = preview
        parts.extend(("<h3>拟议仓位测算</h3>", f"<p>{escape(detail)}</p>", _html_table(headers, rows)))
    if live_market is not None:
        parts.append("</details>")
    return "".join(parts) + "</section>"
