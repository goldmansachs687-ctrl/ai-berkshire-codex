"""Replay, value, and report a local simulated portfolio without market or trading APIs."""

import argparse
from collections.abc import Mapping
from datetime import datetime
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
import hashlib
from html import escape
from io import StringIO
import json
import os
from pathlib import Path, PurePosixPath
import re
from shutil import copy2
from stat import S_IMODE
import sys
from tempfile import TemporaryDirectory

from risk_xray import SECTOR_LABELS, format_html_money, sector_label


DISCLAIMER = "实际交易与仓位由投资者决定"
GENESIS_HASH = "0" * 64
DECIMAL_CONTEXT = Context(prec=50, rounding=ROUND_HALF_EVEN)
ZERO = Decimal(0)
HUNDRED = Decimal(100)
REQUIRED_ENTRY_FIELDS = (
    "entry_id", "timestamp", "symbol", "sector_group", "action", "price", "currency",
    "target_pct", "conviction_tier", "thesis_ref", "rationale", "prev_hash", "entry_hash",
)
ACTIONS = {"OPEN", "ADD", "TRIM", "CLOSE"}
TIERS = {"L0", "L1", "L2", "L3"}


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value.strip()


def _currency(value, field):
    value = _text(value, field)
    if re.fullmatch("[A-Z]{3}", value) is None:
        raise ValueError(f"{field} must use three uppercase currency letters")
    return value


def _symbol(value):
    value = _text(value, "symbol").upper()
    if re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,31}", value) is None:
        raise ValueError("invalid symbol")
    if value.endswith(".HK") and value[:-3].isdigit():
        return f"{int(value[:-3]):04d}.HK"
    return value


def _decimal(value, field):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise ValueError(f"{field} must be a Decimal, integer, or decimal string")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not amount.is_finite():
        raise ValueError(f"{field} must be a finite decimal")
    return amount


def _positive(value, field):
    amount = _decimal(value, field)
    if amount <= ZERO:
        raise ValueError(f"{field} must be positive")
    return amount


def _percentage(value, field, upper=HUNDRED):
    amount = _decimal(value, field)
    if not ZERO <= amount <= upper:
        raise ValueError(f"{field} must be between 0 and {upper}")
    return amount


def _object(value, field):
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be an object")
    return value


def _sha256(value, field):
    if not isinstance(value, str) or re.fullmatch("[a-f0-9]{64}", value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def _canonical_json(value):
    """Canonical JSON for chain hashing; JSON numbers and strings remain distinct."""
    if isinstance(value, Decimal):
        amount = _decimal(value, "JSON number")
        return "0" if amount.is_zero() else str(amount)
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings")
        return "{" + ",".join(
            _canonical_json(key) + ":" + _canonical_json(value[key]) for key in sorted(value)
        ) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_canonical_json(item) for item in value) + "]"
    if value is None or isinstance(value, (str, int, bool)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    raise ValueError("unsupported JSON value; use Decimal or decimal strings for numbers")


def _entry_digest(entry):
    payload = {key: value for key, value in entry.items() if key != "entry_hash"}
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def seal_entry(entry, prev_hash=GENESIS_HASH):
    """Return a copy with chain fields. This helper never writes a ledger."""
    sealed = dict(_object(entry, "ledger entry"))
    sealed["prev_hash"] = _sha256(prev_hash, "prev_hash")
    sealed["entry_hash"] = _entry_digest(sealed)
    return sealed


def encode_entry(entry):
    """Return the sealed entry as one JSONL record, including its newline."""
    entry = _object(entry, "ledger entry")
    if _sha256(entry.get("entry_hash"), "entry_hash") != _entry_digest(entry):
        raise ValueError("ledger entry has an entry_hash mismatch")
    return _canonical_json(entry) + "\n"


def verify_entries(entries, *, expected_head=None):
    """Verify every link and digest and return the verified head hash."""
    head = GENESIS_HASH
    for index, entry in enumerate(entries, start=1):
        _object(entry, f"ledger row {index}")
        prev_hash = _sha256(entry.get("prev_hash"), f"row {index} prev_hash")
        own_hash = _sha256(entry.get("entry_hash"), f"row {index} entry_hash")
        if prev_hash != head:
            raise ValueError(f"ledger row {index} has a broken prev_hash link")
        if own_hash != _entry_digest(entry):
            raise ValueError(f"ledger row {index} has an entry_hash mismatch")
        head = own_hash
    if expected_head is not None and head != _sha256(expected_head, "expected_head"):
        raise ValueError("ledger head does not match expected_head")
    return head


def validate_mandate(mandate):
    mandate = _object(mandate, "mandate")
    basis = _currency(mandate.get("base_currency"), "base_currency")
    caps = _object(mandate.get("sector_caps_pct"), "sector_caps_pct")
    if not caps:
        raise ValueError("sector_caps_pct must include at least one sector")
    sector_caps = {
        _text(group, "sector_group"): _percentage(limit, f"sector cap {group}")
        for group, limit in caps.items()
    }
    if len(sector_caps) != len(caps) or any(limit <= ZERO for limit in sector_caps.values()):
        raise ValueError("sector names must be distinct and caps must be positive")
    benchmark = mandate.get("benchmark")
    if benchmark is not None:
        benchmark = _text(benchmark, "benchmark")
    single_cap = _positive(mandate.get("single_name_cap_pct"), "single_name_cap_pct")
    if single_cap > Decimal(18):
        raise ValueError("single_name_cap_pct exceeds the 18% hard cap")
    symbol_map = {}
    for symbol, group in _object(mandate.get("symbol_sectors", {}), "symbol_sectors").items():
        canonical_symbol = _symbol(symbol)
        group = _text(group, "sector_group")
        if canonical_symbol in symbol_map or group not in sector_caps:
            raise ValueError(f"invalid or duplicate symbol_sectors mapping for {symbol}")
        symbol_map[canonical_symbol] = group
    return {
        "base_currency": basis, "initial_nav": _positive(mandate.get("initial_nav"), "initial_nav"),
        "benchmark": benchmark, "single_name_cap_pct": single_cap, "sector_caps_pct": sector_caps,
        "symbol_sectors": symbol_map,
    }


def _timestamp(value):
    raw = _text(value, "timestamp")
    if "T" not in raw:
        raise ValueError("timestamp must be an ISO 8601 date-time with timezone")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamp must be an ISO 8601 date-time with timezone") from exc
    if parsed.utcoffset() is None:
        raise ValueError("timestamp must be an ISO 8601 date-time with timezone")
    return parsed


def _sector(mandate, symbol, proposed):
    group = _text(proposed, "sector_group")
    if group not in mandate["sector_caps_pct"]:
        raise ValueError(f"unknown sector_group {group}")
    mapped = mandate["symbol_sectors"]
    if mapped and mapped.get(symbol) != group:
        raise ValueError(f"{symbol} is not assigned to {group} in the mandate")
    return group


def _entry_fields(entry, mandate, *, unsigned=False):
    fields = REQUIRED_ENTRY_FIELDS[:-2] if unsigned else REQUIRED_ENTRY_FIELDS
    for field in fields:
        if field not in entry:
            raise ValueError(f"ledger entry missing {field}")
    symbol = _symbol(entry["symbol"])
    action = _text(entry["action"], "action")
    tier = _text(entry["conviction_tier"], "conviction_tier")
    if action not in ACTIONS or tier not in TIERS:
        raise ValueError("invalid action or conviction_tier")
    ref = PurePosixPath(_text(entry["thesis_ref"], "thesis_ref"))
    # Relative paths may include .. to reach the sibling company research folders.
    if ref.is_absolute() or ref.name not in {"ic-memo.md", "report.md"} or "\\" in str(ref):
        raise ValueError("thesis_ref must be a relative path to ic-memo.md or report.md")
    return {
        "entry_id": _text(entry["entry_id"], "entry_id"), "timestamp": _timestamp(entry["timestamp"]),
        "symbol": symbol, "sector_group": _sector(mandate, symbol, entry["sector_group"]),
        "action": action, "price": _positive(entry["price"], "price"),
        "currency": _currency(entry["currency"], "currency"),
        "target_pct": _percentage(entry["target_pct"], "target_pct", mandate["single_name_cap_pct"]),
        "conviction_tier": tier, "thesis_ref": str(ref), "rationale": _text(entry["rationale"], "rationale"),
    }


def _fx_table(rates, basis):
    table = {}
    for raw_currency, value in _object(rates if rates is not None else {}, "fx_rates").items():
        currency = _currency(raw_currency, "FX currency")
        if currency in table:
            raise ValueError(f"duplicate FX rate for {currency}")
        table[currency] = _positive(value, f"FX rate for {currency}")
    if table.get(basis, Decimal(1)) != 1:
        raise ValueError("base currency FX rate must equal 1")
    return table


def _rate(currency, basis, rates, override=None):
    if override is not None:
        rate = _positive(override, f"FX rate for {currency}")
        if currency == basis and rate != 1:
            raise ValueError("base currency FX rate must equal 1")
        return rate
    if currency == basis:
        return Decimal(1)
    if currency not in rates:
        raise ValueError(f"explicit FX rate required for {currency} to {basis}")
    return rates[currency]


def _remark(position, price, rate):
    if price == position["price"] and rate == position["fx_rate"]:
        return position
    return {
        **position, "price": price, "fx_rate": rate,
        "market_value": position["quantity"] * price * rate,
    }


def _apply_entry_marks(raw_marks, positions, symbol, basis):
    marks = {}
    for raw_symbol, mark in _object(raw_marks, "marks").items():
        ticker = _symbol(raw_symbol)
        if ticker in marks:
            raise ValueError(f"duplicate recorded mark for {ticker}")
        marks[ticker] = _object(mark, f"marks.{ticker}")
    if set(marks) != positions.keys() - {symbol}:
        raise ValueError("marks must cover exactly the other open holdings")
    for ticker, mark in marks.items():
        position = positions[ticker]
        currency = _currency(mark.get("currency"), f"marks.{ticker}.currency")
        if currency != position["currency"]:
            raise ValueError(f"recorded mark currency mismatch for {ticker}")
        price = _positive(mark.get("price"), f"marks.{ticker}.price")
        rate = _rate(currency, basis, {}, mark.get("fx_rate"))
        positions[ticker] = _remark(position, price, rate)


def _replay(mandate, entries, rates):
    positions, closed_pnl, identities = {}, {}, {}
    cash = mandate["initial_nav"]
    historical_fx_fallback = set()
    previous_timestamp = None
    seen_ids = set()
    for raw in entries:
        entry = _entry_fields(raw, mandate)
        entry_id, timestamp = entry["entry_id"], entry["timestamp"]
        if entry_id in seen_ids or previous_timestamp is not None and timestamp < previous_timestamp:
            raise ValueError(f"duplicate entry_id or out-of-order timestamp at {entry_id}")
        seen_ids.add(entry_id)
        previous_timestamp = timestamp
        symbol, group, currency = (entry[field] for field in ("symbol", "sector_group", "currency"))
        identity = (group, currency)
        if identities.setdefault(symbol, identity) != identity:
            raise ValueError(f"currency or sector_group changed for {symbol}")

        if "marks" in raw:
            _apply_entry_marks(raw["marks"], positions, symbol, mandate["base_currency"])
        price, target_pct, action = (entry[field] for field in ("price", "target_pct", "action"))
        event_fx = raw.get("fx_rate")
        if currency != mandate["base_currency"] and event_fx is None:
            historical_fx_fallback.add(symbol)
        rate = _rate(currency, mandate["base_currency"], rates, event_fx)
        prior = positions.get(symbol)
        if prior is not None:
            prior = _remark(prior, price, rate)
            positions[symbol] = prior
        prior_value = prior["market_value"] if prior else ZERO
        marked_positions = sorted(positions.items())
        nav = cash + sum((p["market_value"] for _, p in marked_positions), ZERO)
        desired = nav * target_pct / HUNDRED
        valid_action = {
            "OPEN": prior is None and desired > ZERO,
            "ADD": prior is not None and desired > prior_value,
            "TRIM": prior is not None and ZERO < desired < prior_value,
            "CLOSE": prior is not None and desired == ZERO,
        }
        if not valid_action[action]:
            raise ValueError(f"{entry_id} {action} does not match current and target weights")

        remaining_sector = sum(
            (p["market_value"] for ticker, p in marked_positions if ticker != symbol and p["sector_group"] == group),
            ZERO,
        )
        if (remaining_sector + desired) * HUNDRED > nav * mandate["sector_caps_pct"][group]:
            raise ValueError(f"{entry_id} would exceed the {group} sector cap")
        transfer = desired - prior_value
        if transfer > cash:
            raise ValueError(f"{entry_id} needs more cash than available")
        cash -= transfer

        basis = prior["cost_basis"] if prior else ZERO
        if transfer < ZERO:
            remaining_basis = basis * desired / prior_value
            closed_pnl[symbol] = closed_pnl.get(symbol, ZERO) - transfer - (basis - remaining_basis)
            basis = remaining_basis
        else:
            basis += transfer

        if desired == ZERO:
            del positions[symbol]
            continue
        positions[symbol] = {
            "symbol": symbol, "sector_group": group, "currency": currency,
            "price": price, "fx_rate": rate, "quantity": desired / (price * rate),
            "market_value": desired, "cost_basis": basis,
        }
    return cash, positions, closed_pnl, identities, sorted(historical_fx_fallback)


def _mark_positions(positions, quotes, basis, rates):
    if quotes is None:
        return positions
    quote_map = _normalized_quotes(quotes)
    marked = {}
    for symbol, position in positions.items():
        if symbol not in quote_map:
            raise ValueError(f"latest quote missing for {symbol}")
        price = _quote_price(quote_map[symbol], position["currency"], symbol)
        rate = _rate(position["currency"], basis, rates)
        marked[symbol] = _remark(position, price, rate)
    return marked


def _normalized_quotes(quotes):
    quote_map = {}
    for raw_symbol, quote in _object(quotes, "quotes").items():
        symbol = _symbol(raw_symbol)
        if symbol in quote_map:
            raise ValueError(f"duplicate quote for {symbol}")
        quote_map[symbol] = quote
    return quote_map


def _quote_price(quote, currency, symbol):
    if isinstance(quote, Mapping):
        if _currency(quote.get("currency"), "quote currency") != currency:
            raise ValueError(f"latest quote currency mismatch for {symbol}")
        quote = quote.get("price")
    return _positive(quote, f"latest quote for {symbol}")


def _attribution(positions, closed_pnl, identities, sectors):
    by_symbol = {}
    by_sector = {
        group: {"realized_pnl": ZERO, "unrealized_pnl": ZERO, "pnl": ZERO}
        for group in sectors
    }
    for symbol, (group, _) in sorted(identities.items()):
        position = positions.get(symbol)
        realized = closed_pnl.get(symbol, ZERO)
        unrealized = position["market_value"] - position["cost_basis"] if position else ZERO
        amounts = {"realized_pnl": realized, "unrealized_pnl": unrealized, "pnl": realized + unrealized}
        by_symbol[symbol] = {"sector_group": group, **amounts}
        for field, amount in amounts.items():
            by_sector[group][field] += amount
    return by_symbol, by_sector


def _conviction_inputs(exposure, cap):
    return {
        "sector_exposure_pct": exposure, "sector_cap_pct": cap, "portfolio_mandate": True,
    }


def summarize_portfolio(mandate, entries, quotes=None, fx_rates=None, *, expected_head=None):
    """Return Decimal NAV, positions, limits, and attribution from a verified chain."""
    with localcontext(DECIMAL_CONTEXT):
        config = validate_mandate(mandate)
        entries = tuple(entries)
        head = verify_entries(entries, expected_head=expected_head)
        basis = config["base_currency"]
        rates = _fx_table(fx_rates, basis)
        cash, positions, realized, identities, historical_fx_fallback = _replay(config, entries, rates)
        positions = dict(sorted(_mark_positions(positions, quotes, basis, rates).items()))
        nav = cash + sum((p["market_value"] for p in positions.values()), ZERO)
        positions = {
            symbol: {**p, "weight_pct": p["market_value"] * HUNDRED / nav}
            for symbol, p in positions.items()
        }
        caps = config["sector_caps_pct"]
        exposure = {
            group: sum(
                (p["market_value"] for p in positions.values() if p["sector_group"] == group), ZERO,
            ) * HUNDRED / nav
            for group in caps
        }
        by_symbol, by_sector = _attribution(positions, realized, identities, caps)
        pnl = nav - config["initial_nav"]
        return {
            **config, "entry_count": len(entries), "head_hash": head, "nav": nav, "cash": cash,
            "cash_pct": cash * HUNDRED / nav, "pnl": pnl,
            "return_pct": pnl * HUNDRED / config["initial_nav"], "positions": positions,
            "sector_exposures_pct": exposure, "pnl_by_symbol": by_symbol, "pnl_by_sector": by_sector,
            "conviction_inputs": {group: _conviction_inputs(exposure[group], cap) for group, cap in caps.items()},
            "breaches": {
                "single_name": [s for s, p in positions.items() if p["weight_pct"] > config["single_name_cap_pct"]],
                "sector": [group for group, cap in caps.items() if exposure[group] > cap],
            },
            "marks": "caller_quotes" if quotes is not None else "last_ledger_marks",
            "historical_fx_fallback_symbols": historical_fx_fallback,
            "disclaimer": DISCLAIMER,
        }


def projected_sector_limits(summary, symbol, target_pct, sector_group=None):
    """Return post-trade sector percentages for evaluate_conviction_tier()."""
    with localcontext(DECIMAL_CONTEXT):
        symbol = _symbol(symbol)
        previous = summary["positions"].get(symbol)
        mapped = previous["sector_group"] if previous else summary["symbol_sectors"].get(symbol)
        group = _sector(summary, symbol, sector_group or mapped)
        if mapped is not None and group != mapped:
            raise ValueError(f"sector_group mismatch for {symbol}")
        target = _percentage(target_pct, "target_pct", summary["single_name_cap_pct"])
        others = sum(
            (p["market_value"] for ticker, p in summary["positions"].items()
             if ticker != symbol and p["sector_group"] == group), ZERO,
        )
        exposure = others * HUNDRED / summary["nav"] + target
        if exposure > HUNDRED:
            raise ValueError("projected sector exposure exceeds 100%")
        return _conviction_inputs(exposure, summary["sector_caps_pct"][group])


def _display(value, digits=2):
    if isinstance(value, Decimal):
        with localcontext(DECIMAL_CONTEXT):
            return f"{value:,.{digits}f}"
    return str(value)


def _dashboard_sections(summary):
    return [
        (
            "账户", ("本位币", "初始净值", "当前净值", "现金", "现金占比 %", "累计收益 %", "对照基准"),
            [(
                summary["base_currency"], summary["initial_nav"], summary["nav"], summary["cash"],
                summary["cash_pct"], summary["return_pct"], summary["benchmark"] or "待确认",
            )],
        ),
        (
            "持仓", ("证券", "赛道", "报价币种", "每股报价", "本位币市值", "权重 %"),
            [
                (p["symbol"], p["sector_group"], p["currency"], p["price"], p["market_value"], p["weight_pct"])
                for p in summary["positions"].values()
            ],
        ),
        (
            "赛道与归因", ("赛道", "当前暴露 %", "上限 %", "已实现盈亏", "未实现盈亏", "盈亏合计"),
            [
                (group, summary["sector_exposures_pct"][group], cap, *_pnl_values(summary["pnl_by_sector"][group]))
                for group, cap in summary["sector_caps_pct"].items()
            ],
        ),
        (
            "分标的归因", ("证券", "赛道", "已实现盈亏", "未实现盈亏", "盈亏合计"),
            [(symbol, p["sector_group"], *_pnl_values(p)) for symbol, p in summary["pnl_by_symbol"].items()],
        ),
    ]


def _pnl_values(attribution):
    return tuple(attribution[key] for key in ("realized_pnl", "unrealized_pnl", "pnl"))


def _dashboard_status(summary, *, html=False):
    mark = "调用方报价" if summary["marks"] == "caller_quotes" else "账本最后已知报价"
    single = ", ".join(summary["breaches"]["single_name"]) or "无"
    sectors = summary["breaches"]["sector"]
    sector = ", ".join(map(sector_label, sectors) if html else sectors) or "无"
    status = f"模拟记录 {summary['entry_count']} 条。报价依据 {mark}。越限单票 {single}。越限赛道 {sector}。"
    if summary.get("sandbox"):
        status = "沙盒演练。" + status
    if summary["historical_fx_fallback_symbols"]:
        affected = ", ".join(summary["historical_fx_fallback_symbols"])
        status += f"{affected} 的部分记录缺当时汇率，按输入的固定汇率回放。持仓数量和历史盈亏随该假设变化。"
    return status


def _md_text(value):
    text = escape(_display(value), quote=False).replace("\n", " ").replace("\r", " ")
    return text.translate({ord(c): f"&#{ord(c)};" for c in "|[]`*_\\"})


def render_dashboard_markdown(summary, risk_markdown=""):
    blocks = ["# 模拟组合看板", DISCLAIMER + "。", _md_text(_dashboard_status(summary))]
    for title, headers, rows in _dashboard_sections(summary):
        table = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        table.extend("| " + " | ".join(map(_md_text, row)) + " |" for row in rows)
        blocks.extend((f"## {title}", "\n".join(table) if rows else "暂无持仓记录。"))
    blocks.append(risk_markdown or "## Risk X-Ray\n\n待提供持仓对应的估值快照。")
    return "\n\n".join(blocks) + "\n"


DASHBOARD_CSS = """
    :root {
        color-scheme: light;
        --navy: #122139; --ink: #1a2c44; --muted: #566476; --paper: #f7f5ef;
        --panel: #fffefa; --line: #dadfe4; --accent: #006c61;
        font: 15px/1.55 system-ui, -apple-system, "PingFang SC", sans-serif;
        font-variant-numeric: tabular-nums;
    }
    * {box-sizing: border-box}
    body {margin: 0; background: var(--paper); color: var(--ink)}
    .dashboard-wrap {max-width: 1320px; margin: 0 auto; padding: 0 clamp(1rem, 4vw, 3rem)}
    .dashboard-main {display: grid; gap: 1.15rem; padding-block: 1.4rem 2rem}
    .dashboard-head {background: var(--navy); color: #f8fbff; padding: 1.5rem 0 2rem}
    .dashboard-head nav {display: flex; flex-wrap: wrap; gap: .5rem 1.35rem}
    .dashboard-head nav a {color: #d0e0f2; text-underline-offset: .2em}
    .dashboard-head h1 {font-size: clamp(1.85rem, 4vw, 2.75rem); margin: .7rem 0 .3rem; line-height: 1.2}
    .dashboard-head p {color: #d0e0f2; max-width: 82ch; margin: 0}
    .dashboard-kpis {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 1px; background: var(--line); border: 1px solid var(--line); border-radius: .7rem;
        overflow: hidden; margin: 0}
    .dashboard-kpis>div {min-width: 0; padding: 1.1rem 1.25rem; background: var(--panel)}
    .dashboard-kpis dt {font-size: .84rem; font-weight: 650; color: var(--muted)}
    .dashboard-kpis dd {font-size: clamp(1.1rem, 3vw, 1.65rem); font-weight: 750; margin: .12rem 0 0;
        overflow-wrap: anywhere}
    .dashboard-panel {min-width: 0; padding: 1.15rem 1.25rem; background: var(--panel);
        border: 1px solid var(--line); border-radius: .7rem}
    .dashboard-panel h2 {margin: 0 0 .72rem; font-size: 1.18rem; line-height: 1.25}
    .dashboard-panel p {margin: .25rem 0 .5rem}
    .dashboard-table {overflow: auto}
    table {width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums}
    th, td {text-align: left; border-bottom: 1px solid var(--line); padding: .6rem .7rem; vertical-align: top}
    thead th {background: #edf1f5; color: #384e64; white-space: nowrap; font-size: .82rem}
    tbody th {font-weight: 580}
    tbody tr:last-child > * {border-bottom: 0}
    .dashboard-number {text-align: right; white-space: nowrap}
    .dashboard-meter {display: block; width: 6rem; height: .44rem; margin: .32rem 0 0 auto;
        accent-color: var(--accent); appearance: none; border: none; border-radius: 999px; overflow: hidden}
    .dashboard-meter::-webkit-progress-bar {background: #dce6e6}
    .dashboard-meter::-webkit-progress-value {background: var(--accent)}
    .dashboard-meter::-moz-progress-bar {background: var(--accent)}
    .dashboard-meter.is-over {accent-color: #a7352e}
    .dashboard-meter.is-over::-webkit-progress-value {background: #a7352e}
    .dashboard-meter.is-over::-moz-progress-bar {background: #a7352e}
    .dashboard-context {color: var(--muted); font-size: .88rem}
    :focus-visible {outline: 2px solid #007e91; outline-offset: 3px}
    footer {padding-block: 0 1.5rem; color: var(--muted); font-size: .86rem}
    @media (max-width: 680px) {
        .dashboard-kpis {grid-template-columns: 1fr}
        .dashboard-kpis>div {padding: .77rem 1rem}
        .dashboard-panel {padding: .85rem}
    }
"""


def _portfolio_table(headers, rows, numeric_from):
    heading = "".join(f'<th scope="col">{escape(header)}</th>' for header in headers)
    body = []
    numeric = ' class="dashboard-number"'
    for row in rows:
        cells = [f'<th scope="row">{escape(row[0])}</th>']
        cells.extend(
            f'<td{numeric if index >= numeric_from else ""}>{cell}</td>'
            for index, cell in enumerate(row[1:], start=1)
        )
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<div class="dashboard-table" tabindex="0" aria-label="组合数据表">'
        f"<table><thead><tr>{heading}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
        if body else "<p>暂无持仓记录。</p>"
    )


def render_dashboard_html(summary, risk_html=""):
    basis = summary["base_currency"]

    def money(value, currency=basis, *, signed=False):
        return escape(format_html_money(value, currency, signed=signed))

    def pnl(attribution):
        return tuple(money(value, signed=True) for value in _pnl_values(attribution))

    kpis = (
        ("当前净值", money(summary["nav"])), ("现金", money(summary["cash"])),
        ("现金占比", f"{_display(summary['cash_pct'])}%"),
    )
    kpi_html = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in kpis)
    positions = [
        (p["symbol"], escape(sector_label(p["sector_group"])), money(p["price"], p["currency"]),
         money(p["market_value"]), f"{_display(p['weight_pct'])}%")
        for p in summary["positions"].values()
    ]
    budgets = []
    for group, cap in summary["sector_caps_pct"].items():
        exposure = summary["sector_exposures_pct"][group]
        label = sector_label(group)
        over = " is-over" if exposure > cap else ""
        bar = (
            f'{_display(exposure)}%<progress class="dashboard-meter{over}" '
            f'aria-label="{escape(label, quote=True)}预算使用" '
            f'value="{min(exposure, cap)}" max="{cap}"></progress>'
        )
        budgets.append((label, bar, f"{_display(cap)}%", *pnl(summary["pnl_by_sector"][group])))
    contributions = [
        (symbol, escape(sector_label(row["sector_group"])), *pnl(row))
        for symbol, row in summary["pnl_by_symbol"].items()
    ]
    blocks = (
        ("portfolio-positions", "持仓", ("证券", "赛道", "每股报价", "本位币市值", "权重"), positions, 2),
        ("portfolio-sectors", "赛道预算与归因", ("赛道", "当前暴露", "上限", "已实现盈亏", "未实现盈亏", "盈亏合计"), budgets, 1),
        ("portfolio-attribution", "分标的归因", ("证券", "赛道", "已实现盈亏", "未实现盈亏", "盈亏合计"), contributions, 2),
    )
    sections = "".join(
        f'<section class="dashboard-panel" id="{anchor}"><h2>{title}</h2>'
        f"{_portfolio_table(headers, rows, numeric_from)}</section>"
        for anchor, title, headers, rows, numeric_from in blocks
    )
    if not risk_html:
        risk_html = '<section id="risk-xray"><h2>Risk X-Ray</h2><p>待提供持仓对应的估值快照。</p></section>'
    benchmark = escape(summary["benchmark"] or "待确认")
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" '
        'content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">'
        f"<title>模拟组合看板</title><style>{DASHBOARD_CSS}</style></head><body>"
        '<header class="dashboard-head"><div class="dashboard-wrap">'
        '<nav aria-label="组合看板栏目"><a href="#portfolio-positions">持仓</a>'
        '<a href="#portfolio-sectors">赛道预算</a><a href="#risk-xray">Risk X-Ray</a></nav>'
        f'<h1>模拟组合看板</h1><p>{escape(_dashboard_status(summary, html=True))}</p></div></header>'
        f'<main class="dashboard-wrap dashboard-main"><dl class="dashboard-kpis" aria-label="组合摘要">{kpi_html}</dl>'
        f'<p class="dashboard-context">初始净值 {money(summary["initial_nav"])} · 累计收益 '
        f'{_display(summary["return_pct"])}% · 对照基准 {benchmark}</p>'
        f'{sections}<div class="dashboard-panel">{risk_html}</div></main>'
        f'<footer class="dashboard-wrap">{DISCLAIMER}。</footer></body></html>\n'
    )


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"non-finite JSON constant {value}")


def load_json_text(text):
    """Read JSON without IEEE-754 rounding or duplicate-key ambiguity."""
    return json.loads(
        text, parse_float=Decimal, parse_constant=_invalid_constant, object_pairs_hook=_unique_keys,
    )


def _read_json(path):
    return load_json_text(Path(path).read_text(encoding="utf-8"))


def read_entries(path):
    with Path(path).open(encoding="utf-8") as stream:
        return _read_entry_lines(stream)


def _read_entry_lines(stream):
    entries = []
    for index, line in enumerate(stream, start=1):
        try:
            entries.append(_object(load_json_text(line), f"ledger row {index}"))
        except ValueError as exc:
            raise ValueError(f"ledger row {index}: {exc}") from exc
    return entries


def _prepare_record(entry, summary, quotes, fx_rates):
    record = dict(_object(entry, "unsigned ledger entry"))
    if {"prev_hash", "entry_hash"} & record.keys():
        raise ValueError("record expects an unsigned entry without prev_hash or entry_hash")
    fields = _entry_fields(record, summary, unsigned=True)
    symbol, currency = fields["symbol"], fields["currency"]
    basis = summary["base_currency"]
    rates = _fx_table(fx_rates, basis)
    record["fx_rate"] = _rate(currency, basis, rates, record.get("fx_rate"))
    if quotes is not None:
        if "marks" in record:
            raise ValueError("supply either explicit entry marks or --quotes for record")
        quote_map = _normalized_quotes(quotes)
        if symbol in quote_map and _quote_price(quote_map[symbol], currency, symbol) != fields["price"]:
            raise ValueError(f"latest quote for {symbol} differs from the proposed execution price")
        others = {ticker: holding for ticker, holding in summary["positions"].items() if ticker != symbol}
        marked = _mark_positions(others, quote_map, basis, rates)
        record["marks"] = {
            ticker: {key: holding[key] for key in ("price", "currency", "fx_rate")}
            for ticker, holding in marked.items()
        }
    return record, fields


def _check_record_conviction(fields, conviction, sector_limits):
    from consensus_gap import evaluate_conviction_tier

    options = dict(_object(conviction, "conviction"))
    required = {"first_tier_price", "second_tier_price", "reward_risk_ratio"}
    optional = {
        "core_facts_verified", "redline_triggered", "confirmed_quarters",
        "required_confirmed_quarters", "cashflow_floor_verified", "currency",
    }
    if missing := sorted(required - options.keys()):
        raise ValueError(f"conviction missing: {', '.join(missing)}")
    if unsupported := sorted(options.keys() - required - optional):
        raise ValueError(f"unsupported conviction fields: {', '.join(unsupported)}")
    if "currency" in options and _currency(options.pop("currency"), "conviction currency") != fields["currency"]:
        raise ValueError("conviction currency differs from the proposed currency")
    evaluation = evaluate_conviction_tier(current_price=fields["price"], **options, **sector_limits)
    proposed = fields["conviction_tier"]
    target = fields["target_pct"]
    if fields["action"] == "CLOSE" and proposed == "L0" and target == ZERO:
        return {**evaluation, "applied_tier": "L0", "applied_target_range_pct": [0, 0], "close_override": True}
    if proposed != evaluation["tier"]:
        raise ValueError(f"conviction tier {proposed} does not match evaluated tier {evaluation['tier']}")
    lower, upper = evaluation["target_range_pct"]
    if not lower <= target <= upper:
        raise ValueError(f"target_pct must be within {lower}%–{upper}% for {proposed}")
    return evaluation


def record_entry(directory, entry, *, quotes=None, fx_rates=None, expected_head=None, conviction=None):
    """Preflight and atomically append one explicitly supplied simulated action."""
    import fcntl

    directory = Path(directory)
    path = directory / "ledger.jsonl"
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if path.is_symlink() or not path.is_file():
            raise ValueError("record requires an initialized, regular ledger.jsonl file")
        original = path.read_bytes()
        entries = _read_entry_lines(StringIO(original.decode("utf-8"), newline=None))
        mandate = _read_json(directory / "mandate.json")
        before = summarize_portfolio(mandate, entries, fx_rates=fx_rates, expected_head=expected_head)
        prepared, fields = _prepare_record(entry, before, quotes, fx_rates)
        sealed = seal_entry(prepared, before["head_hash"])
        after = summarize_portfolio(mandate, [*entries, sealed], fx_rates=fx_rates)
        sector = fields["sector_group"]
        limits = after["conviction_inputs"][sector]
        response = {
            "recorded": True, "entry": sealed, "entry_count": after["entry_count"], "head_hash": after["head_hash"],
            "sector_group": sector, "sector_exposure_after_pct": limits["sector_exposure_pct"],
            "sector_cap_pct": limits["sector_cap_pct"], "disclaimer": DISCLAIMER,
        }
        if conviction is not None:
            response["conviction"] = _check_record_conviction(fields, conviction, limits)

        separator = b"\n" if original and not original.endswith(b"\n") else b""
        with TemporaryDirectory(prefix=".ledger-record-", dir=directory) as temporary:
            staged = Path(temporary) / path.name
            with staged.open("wb") as stream:
                stream.write(original)
                stream.write(separator)
                stream.write(encode_entry(sealed).encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            if path.is_symlink() or path.read_bytes() != original:
                raise ValueError("ledger.jsonl changed during preflight")
            staged.chmod(S_IMODE(path.stat().st_mode))
            staged.replace(path)
        return response
    finally:
        os.close(descriptor)


def _evaluate_file_risk(summary, valuations_path, proposal_path, directory, *, screen_valuations=None):
    from risk_xray import evaluate_risk

    valuations = _read_json(valuations_path) if valuations_path else {}
    if screen_valuations:
        valuations = {**screen_valuations, **_object(valuations, "valuations")}
    proposal = _object(_read_json(proposal_path), "what-if proposal") if proposal_path else None
    valuation_root = valuations_path.parent if valuations_path else directory
    result = evaluate_risk(summary, valuations, proposal, valuation_root=valuation_root)
    if "what_if" in result:
        what_if = result["what_if"]
        exposure_before = summary["sector_exposures_pct"][what_if["sector_group"]]
        exposure_after = what_if["conviction_inputs"]["sector_exposure_pct"]
        with localcontext(DECIMAL_CONTEXT):
            what_if.update(
                sector_exposure_before_pct=exposure_before,
                sector_exposure_after_pct=exposure_after,
                sector_exposure_change_pct=exposure_after - exposure_before,
            )
    return result


def _dashboard_watchlist(path):
    if path is None:
        return (), {}
    exported = _object(_read_json(path), "watchlist data")
    rows = exported.get("watchlist")
    if not isinstance(rows, list):
        raise ValueError("watchlist data must contain a watchlist array")
    valuations = {}
    for candidate in rows:
        row = _object(candidate, "watchlist row")
        symbol = _symbol(row.get("symbol"))
        if symbol in valuations:
            raise ValueError(f"duplicate watchlist entry: {symbol}")
        valuations[symbol] = _object(row.get("valuation"), f"{symbol} valuation")
    return rows, valuations


def write_report_bundle(directory, contents):
    """Publish a set of report files together, rolling back a failed replacement."""
    import fcntl

    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".portfolio-dashboard-", dir=directory) as temporary:
        staging = Path(temporary)
        outputs = {}
        for name, body in contents.items():
            if Path(name).name != name:
                raise ValueError("report output names must be simple filenames")
            staged = staging / name
            staged.write_text(body, encoding="utf-8")
            staged.chmod(0o600)
            outputs[directory / name] = staged

        # All files are ready before locking the directory to publish or restore the set.
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            backups = {}
            for output in outputs:
                if output.is_symlink() or output.is_file():
                    backup = staging / f"{output.name}.previous"
                    copy2(output, backup, follow_symlinks=False)
                    backups[output] = backup
                elif output.exists():
                    raise OSError(f"dashboard output is not a file: {output}")

            published = []
            try:
                for output, staged in outputs.items():
                    staged.replace(output)
                    published.append(output)
            except (OSError, KeyboardInterrupt):
                for output in reversed(published):
                    if output in backups:
                        backups[output].replace(output)
                    else:
                        output.unlink(missing_ok=True)
                raise
        finally:
            os.close(descriptor)


def _write_dashboard(directory, markdown, html):
    write_report_bundle(directory, {"portfolio-dashboard.md": markdown, "portfolio-dashboard.html": html})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=DISCLAIMER)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("verify", "summary", "dashboard", "record", "what-if"):
        sub = subparsers.add_parser(command)
        sub.add_argument("--portfolio-dir", required=True, type=Path)
        sub.add_argument("--quotes", type=Path)
        sub.add_argument("--fx-rates", type=Path)
        sub.add_argument("--expected-head")
        if command == "record":
            sub.add_argument("--entry", required=True, type=Path)
            sub.add_argument("--conviction", type=Path)
        if command in ("dashboard", "what-if"):
            sub.add_argument("--valuations", required=command == "what-if", type=Path)
            sub.add_argument("--what-if", "--proposal", required=command == "what-if", type=Path)
        if command == "dashboard":
            sub.add_argument("--output-dir", type=Path)
            sub.add_argument("--sandbox", action="store_true")
            sub.add_argument("--watchlist-data", type=Path, help="single-file simulator candidate universe")
    args = parser.parse_args(argv)

    try:
        root = args.portfolio_dir
        quotes = _read_json(args.quotes) if args.quotes else None
        fx_rates = _read_json(args.fx_rates) if args.fx_rates else None
        if args.command == "record":
            conviction = _object(_read_json(args.conviction), "conviction") if args.conviction else None
            result = record_entry(
                root, _read_json(args.entry), quotes=quotes, fx_rates=fx_rates,
                expected_head=args.expected_head, conviction=conviction,
            )
            print(json.dumps(result, default=str, ensure_ascii=False, sort_keys=True, indent=2))
            return 0
        summary = summarize_portfolio(
            _read_json(root / "mandate.json"), read_entries(root / "ledger.jsonl"), quotes, fx_rates,
            expected_head=args.expected_head,
        )
        result = summary
        if args.command == "verify":
            result = {key: summary[key] for key in (
                "entry_count", "head_hash", "breaches", "historical_fx_fallback_symbols", "disclaimer",
            )}
            result["verified"] = True
        if args.command == "what-if":
            result = _evaluate_file_risk(summary, args.valuations, args.what_if, root)
        if args.command == "dashboard":
            risk_md = risk_html = ""
            rows, screen_valuations = _dashboard_watchlist(args.watchlist_data)
            if args.valuations or args.what_if or screen_valuations or not summary["positions"]:
                from risk_xray_live import build_live_market
                from risk_xray import render_risk_html, render_risk_markdown

                risk = _evaluate_file_risk(
                    summary, args.valuations, args.what_if, root, screen_valuations=screen_valuations,
                )
                live_market = build_live_market(
                    summary, risk, rows, fx_rates=fx_rates, sector_labels=SECTOR_LABELS,
                ) if rows or summary["positions"] else None
                risk_md = render_risk_markdown(risk)
                risk_html = render_risk_html(risk, live_market=live_market)
            output = args.output_dir or root
            if args.sandbox:
                summary["sandbox"] = True
            _write_dashboard(
                output, render_dashboard_markdown(summary, risk_md), render_dashboard_html(summary, risk_html),
            )
            result = {
                "markdown": str(output / "portfolio-dashboard.md"), "html": str(output / "portfolio-dashboard.html"),
                "disclaimer": DISCLAIMER,
            }
        print(json.dumps(result, default=str, ensure_ascii=False, sort_keys=True, indent=2))
        return 0
    except (ValueError, OSError, ArithmeticError) as exc:
        print(f"模拟组合校验失败。{exc}", file=sys.stderr)
        if args.command in ("record", "what-if"):
            print(DISCLAIMER + "。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
