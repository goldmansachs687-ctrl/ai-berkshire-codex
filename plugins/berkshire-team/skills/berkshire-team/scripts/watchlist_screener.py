"""Build an offline watchlist and risk terminal from explicitly dated inputs."""

import argparse
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, localcontext
from html import escape
import json
from pathlib import Path
from string import Template
import sys

from consensus_gap import TIER_RANGES, load_consensus_gap
from portfolio_ledger import (
    DECIMAL_CONTEXT, DISCLAIMER, HUNDRED, ZERO, _currency, _object, _positive,
    _symbol, _text, load_json_text, read_entries, summarize_portfolio, validate_mandate, write_report_bundle,
)
from risk_xray import SECTOR_LABELS, evaluate_risk, load_valuation_snapshot, render_risk_html, sector_label
from risk_xray_live import build_live_market
from style_profiles import get_style_profile, suggest_style_profiles


STATUS_LABELS = {"floor_protected": "报价不高于保守值", "no_upside": "无上行空间"}
PRICE_TIER_LABELS = {"second": "二档价格达线", "first": "一档价格达线", "neither": "未达两档"}
DECISION_FIELDS = ("recent_signal", "redline", "reverse_dcf", "source")
RULER_LEVELS = (
    ("bear", "保守值", 12, 34), ("first_tier", "一档线", 21, 43),
    ("base", "基准值", 9, 31), ("bull", "顺利值", 6, 34),
)
TERMINAL_TEMPLATE = Path(__file__).with_name("watchlist_terminal_template.html")


def _read(path):
    return load_json_text(path.read_text(encoding="utf-8"))


def _quote_as_of(raw):
    value = _text(raw, "quote as_of")
    try:
        if len(value) == 10 and date.fromisoformat(value).isoformat() == value:
            return value
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if "T" in value and timestamp.utcoffset() is not None:
            return value
    except ValueError:
        pass
    raise ValueError("quote as_of must be YYYY-MM-DD or an ISO 8601 timestamp with timezone")


def _quote_rows(quotes):
    records = {}
    for key, entry in _object(quotes, "quotes").items():
        symbol = _symbol(key)
        if symbol in records:
            raise ValueError(f"duplicate quote symbol {symbol}")
        entry = _object(entry, f"quotes.{symbol}")
        records[symbol] = {
            **entry,
            "price": _positive(entry.get("price"), f"quotes.{symbol}.price"),
            "currency": _currency(entry.get("currency"), f"quotes.{symbol}.currency"),
            "as_of": _quote_as_of(entry.get("as_of")),
        }
        if "source" in entry:
            records[symbol]["source"] = _text(entry["source"], f"quotes.{symbol}.source")
        if "decision_details" in entry:
            label = f"quotes.{symbol}.decision_details"
            details = _object(entry["decision_details"], label)
            if set(details) - set(DECISION_FIELDS):
                raise ValueError(f"{label} contains unsupported fields")
            records[symbol]["decision_details"] = {
                field: _text(details[field], f"{label}.{field}")
                for field in DECISION_FIELDS if details.get(field) is not None
            }
    if not records:
        raise ValueError("quotes must contain at least one dated security")
    return records


def _run_index(research_root, grouped_symbols):
    index = {symbol: [] for symbol in grouped_symbols}
    if not index:
        return index
    for folder in sorted(research_root.iterdir()):
        path = folder / "run.json"
        if folder.is_symlink() or not path.is_file() or path.is_symlink():
            continue
        state = _read(path)
        symbol = state.get("symbol") if isinstance(state, Mapping) else None
        if not isinstance(symbol, str) or not symbol.strip():
            continue
        canonical = _symbol(symbol)
        if canonical in index:
            index[canonical].append(folder)
    return index


def _resolve_run(root, symbol, override, candidates):
    if override is None:
        if len(candidates) != 1:
            raise ValueError(f"{symbol}: expected one research run, found {len(candidates)}; set run_dir")
        return candidates[0]
    run = (root / _text(override, f"quotes.{symbol}.run_dir")).resolve()
    if run == root or not run.is_relative_to(root):
        raise ValueError(f"{symbol}: run_dir must be inside research root")
    return run


def _style(quote, run):
    archetype = quote.get("archetype", run.get("archetype"))
    suggestions = suggest_style_profiles(archetype) if archetype is not None else ()
    return {**get_style_profile(quote.get("style", "berkshire_core")),
            "archetype": archetype, "suggested_profiles": suggestions}


def _price_metrics(price, valuation):
    bear, base, bull, first = (valuation[key] for key in ("bear", "base", "bull", "first_tier"))
    if price <= bear:
        status, ratio, exact = "floor_protected", None, None
    elif price >= bull:
        status, ratio, exact = "no_upside", ZERO, ZERO
    else:
        status, exact = "normal", (bull - price) / (price - bear)
        ratio = exact.quantize(Decimal("0.01"))
    return {
        "base_discount_pct": (base - price) * HUNDRED / base if base else None,
        "first_tier_distance_pct": (price - first) * HUNDRED / first if first else None,
        "second_tier_distance_pct": (price - bear) * HUNDRED / bear if bear else None,
        "reward_risk_ratio": ratio,
        "unrounded_reward_risk_ratio": exact,
        "odds_status": status,
        "price_tier": "second" if price <= bear else "first" if price < first else "neither",
    }


def _row(root, symbol, quote, group, run, summary):
    metadata = run / "run.json"
    if metadata.is_symlink():
        raise ValueError(f"{symbol}: run.json cannot be a symlink")
    state = _object(_read(metadata), f"{symbol} run metadata")
    if _symbol(state.get("symbol")) != symbol:
        raise ValueError(f"{symbol}: run metadata symbol does not match quote")
    valuation = load_valuation_snapshot({"run_dir": str(run), "currency": quote["currency"]}, symbol=symbol)
    valuation["source"] = Path(valuation["source"]).resolve().relative_to(root).as_posix()
    consensus = load_consensus_gap(run)
    if consensus is not None and _symbol(consensus["symbol"]) != symbol:
        raise ValueError(f"{symbol}: consensus_gap symbol does not match quote")
    conviction = quote.get("conviction_tier")
    if conviction is not None and (not isinstance(conviction, str) or conviction not in TIER_RANGES):
        raise ValueError(f"{symbol}: conviction_tier must be L0 to L3")
    holding = summary["positions"].get(symbol)
    return {
        "symbol": symbol,
        "company": _text(quote.get("label", state.get("company", symbol)), f"{symbol} label"),
        "run_dir": run.relative_to(root).as_posix(),
        "quote": {k: quote[k] for k in ("price", "currency", "as_of", "source") if k in quote},
        "valuation": valuation,
        **_price_metrics(quote["price"], valuation),
        "frozen_conviction_tier": conviction,
        "style_profile": _style(quote, state),
        "sector_group": group,
        "sector_label": sector_label(group),
        "sector_exposure_pct": summary["sector_exposures_pct"][group],
        "sector_cap_pct": summary["sector_caps_pct"][group],
        "portfolio_weight_pct": holding["weight_pct"] if holding else ZERO,
        "consensus_gap": consensus,
        "decision_details": quote.get("decision_details", {}),
    }


def _discount_key(row):
    discount = row["base_discount_pct"]
    return (discount is None, -discount if discount is not None else ZERO, row["symbol"])


def _odds_key(row):
    ratio = row["unrounded_reward_risk_ratio"]
    return (ratio is None, -ratio if ratio is not None else ZERO, *_discount_key(row))


def _basket(group, rows, summary):
    ranked = sorted(rows, key=_odds_key)
    leader = next((row for row in ranked if row["odds_status"] == "normal"), None)
    return {
        "sector_group": group, "label": sector_label(group),
        "sector_exposure_pct": summary["sector_exposures_pct"][group],
        "sector_cap_pct": summary["sector_caps_pct"][group],
        "best_finite_odds_symbol": leader["symbol"] if leader else None,
        "odds_order": [row["symbol"] for row in ranked],
        "base_discount_order": [row["symbol"] for row in sorted(rows, key=_discount_key)],
    }


def scan_watchlist(research_root, mandate, entries, quotes, *, fx_rates=None,
                   portfolio_quotes=None, what_if=None, sandbox=False):
    """Scan selected securities and revalue a read-only portfolio at supplied marks."""
    root = Path(research_root).resolve()
    config = validate_mandate(mandate)
    selected = _quote_rows(quotes)
    marks = selected if portfolio_quotes is None else portfolio_quotes
    summary = summarize_portfolio(config, entries, quotes=marks, fx_rates=fx_rates)
    unwired = set(summary["positions"]) - selected.keys()
    if unwired:
        raise ValueError(f"missing screened valuation for portfolio holdings: {', '.join(sorted(unwired))}")
    index = _run_index(root, [symbol for symbol, quote in selected.items() if "run_dir" not in quote])
    rows, valuations = [], {}
    with localcontext(DECIMAL_CONTEXT):
        for symbol, quote in sorted(selected.items()):
            group = config["symbol_sectors"].get(symbol)
            if group is None:
                raise ValueError(f"{symbol}: no sector mapping in portfolio mandate")
            run = _resolve_run(root, symbol, quote.get("run_dir"), index.get(symbol, ()))
            row = _row(root, symbol, quote, group, run, summary)
            rows.append(row)
            valuations[symbol] = {"run_dir": str(run), "currency": quote["currency"]}
        rows.sort(key=_odds_key)
        sectors = [_basket(group, [row for row in rows if row["sector_group"] == group], summary)
                   for group in config["sector_caps_pct"]]
    risk = evaluate_risk(summary, valuations, what_if)
    risk["valuation_sources"] = {row["symbol"]: row["valuation"]["source"] for row in rows
                                 if row["symbol"] in risk["valuation_sources"]}
    return {
        "schema_version": 1, "sandbox": sandbox, "disclaimer": DISCLAIMER,
        "quotes_at": sorted({row["quote"]["as_of"] for row in rows}),
        "watchlist": rows, "sectors": sectors,
        "portfolio": {key: summary[key] for key in ("base_currency", "nav", "cash", "cash_pct", "entry_count")},
        "risk": risk,
        "live_market": build_live_market(summary, risk, rows, fx_rates=fx_rates, sector_labels=SECTOR_LABELS),
    }


def _number(value, decimals=2, *, signed=False):
    if value is None:
        return "—"
    sign = "+" if signed else ""
    return format(value, f"{sign},.{decimals}f").replace("-", "−")


def _pct(value, *, signed=False):
    return "—" if value is None else _number(value, signed=signed) + "%"


def _ratio(row):
    return STATUS_LABELS[row["odds_status"]] if row["odds_status"] != "normal" else (
        _number(row["reward_risk_ratio"]) + "×"
    )


def _valuation_ruler(row):
    quote, valuation = row["quote"], row["valuation"]
    levels = [valuation[key] for key, _, _, _ in RULER_LEVELS]
    price, currency = quote["price"], quote["currency"]
    lower, upper = min(*levels, price), max(*levels, price)
    extent = upper - lower

    def x(value):
        return f"{14 + (value - lower) * 212 / extent:.3f}" if extent else "120"

    def precise(value):
        return escape(f"{value:,f} {currency}")

    ticks, key = [], []
    for name, label, y1, y2 in RULER_LEVELS:
        level = valuation[name]
        location = x(level)
        ticks.append(
            f'<g class="tick-{name}" aria-label="{label} {precise(level)}">'
            f'<title>{label} {precise(level)}</title>'
            f'<line x1="{location}" x2="{location}" y1="{y1}" y2="{y2}"/></g>'
        )
        key.append(
            f'<div class="tick-{name}"><dt>{label}</dt><dd>{_number(level)}</dd></div>'
        )
    current = x(price)
    title = f"当前股价 {precise(price)}"
    return (
        f'<figure class="valuation-ruler" data-valuation-ruler aria-label="估值标尺 · {escape(currency)}">'
        f'<svg viewBox="0 0 240 50" role="group" aria-label="估值与当前报价位置">'
        '<line class="ruler-track" x1="14" x2="226" y1="27" y2="27"/>'
        f'<line class="ruler-valuation-range" x1="{x(valuation["bear"])}" x2="{x(valuation["bull"])}" '
        'y1="27" y2="27"/>'
        f'{"".join(ticks)}<g class="current-price" tabindex="0" aria-label="{title}"><title>{title}</title>'
        f'<circle class="ruler-cursor" cx="{current}" cy="27" r="5.75"/></g></svg>'
        f'<dl class="ruler-key">{"".join(key)}</dl></figure>'
    )


def _decision_drawer(row, drawer_id):
    detail = row.get("decision_details", {})
    gap = row["consensus_gap"] or {}
    reverse = gap.get("reverse_dcf") or {}
    reverse_lines = []
    if detail.get("reverse_dcf"):
        reverse_lines.append(detail["reverse_dcf"])
    elif reverse:
        reverse_lines.append(
            f"反解报价 {_number(reverse['quote_price'])} {reverse.get('quote_currency', gap['currency'])}"
            f" · 折现率 {_pct(reverse['discount_rate_pct'])} · 永续增长 {_pct(reverse['terminal_growth_pct'])}"
            f"。{reverse['stretch_summary']}"
        )
    for metric in gap.get("metrics", ()):
        if metric["implied_by_price"] is not None:
            reverse_lines.append(
                f"{metric['period']} · {metric['metric_name']} {_number(metric['implied_by_price'])}"
                + (f" {metric['unit']}" if metric.get("unit") else "")
            )
    if not reverse_lines:
        reverse_lines.append("暂无可核对的反向 DCF 摘要。")
    source = f'<p class="decision-source">出处 {escape(detail["source"])}</p>' if detail.get("source") else ""
    symbol = escape(row["symbol"])
    signal = escape(detail.get("recent_signal", "暂无已录入的财报改判信号。"))
    redline = escape(detail.get("redline", "暂无已录入的清仓证伪红线。"))
    reverse_html = "".join(f"<p>{escape(line)}</p>" for line in reverse_lines)
    return (
        f'<tr class="decision-row" id="{drawer_id}"><td colspan="9">'
        f'<details class="decision-drawer"><summary>{symbol} 决策依据</summary>'
        '<div class="decision-grid">'
        f'<section><h3>伯克希尔底座 · 最近财报改判信号</h3><p>{signal}</p></section>'
        f'<section><h3>清仓证伪红线</h3><p>{redline}</p></section>'
        f'<section><h3>反向 DCF · 价格隐含预期</h3>{reverse_html}</section>'
        f'</div>{source}</details></td></tr>'
    )


def _watchlist_rows(data):
    rows = []
    discounts = {row["symbol"]: rank for rank, row in enumerate(sorted(data["watchlist"], key=_discount_key))}
    for rank, row in enumerate(data["watchlist"], start=1):
        quote = row["quote"]
        tier = escape(PRICE_TIER_LABELS[row["price_tier"]])
        conviction = row["frozen_conviction_tier"]
        conviction_badge = (
            f'<span class="badge tier-{conviction.lower()}">{conviction}</span>' if conviction else ""
        )
        name = escape(row["company"])
        drawer = f"decision-{rank}"
        discount = row["base_discount_pct"]
        discount_tone = "discount-positive" if discount and discount > 0 else (
            "discount-negative" if discount and discount < 0 else "discount-neutral"
        )
        ratio_tone = "odds-positive" if row["odds_status"] == "normal" else "odds-neutral"
        cells = [
            f'<th scope="row"><strong class="static-name">{name}</strong>'
            f'<button type="button" class="ticker-toggle" aria-expanded="false" aria-controls="{drawer}" hidden>'
            f'{name}<span class="row-indicator" aria-hidden="true"></span></button>'
            f'<small>{escape(row["symbol"])} · '
            f'{escape(row["sector_label"])}</small></th>',
            f'<td class="quote-cell" data-label="报价" title="{escape(quote.get("source", ""), quote=True)}">'
            f'{_number(quote["price"])} '
            f'{escape(quote["currency"])}<small>{escape(quote["as_of"])}</small></td>',
            f'<td class="number" data-label="基准折价">'
            f'<span class="badge {discount_tone}">{_pct(discount, signed=True)}</span></td>',
            f'<td class="number" data-label="距一档">{_pct(row["first_tier_distance_pct"], signed=True)}</td>',
            f'<td class="number" data-label="距二档">{_pct(row["second_tier_distance_pct"], signed=True)}</td>',
            f'<td class="number" data-label="赔率"><span class="badge {ratio_tone}">{escape(_ratio(row))}</span></td>',
            f'<td data-label="价格档位与风格"><span class="price-tier">{tier}</span> {conviction_badge}'
            f'<small>{escape(row["style_profile"]["label"])}</small></td>',
            f'<td class="ruler-cell" data-label="估值标尺">{_valuation_ruler(row)}</td>',
            f'<td class="number" data-label="组合权重">{_pct(row["portfolio_weight_pct"])}</td>',
        ]
        rows.append(
            f'<tbody data-watchlist-row data-sector="{escape(row["sector_group"], quote=True)}" data-odds="{rank}"'
            f' data-discount="{discounts[row["symbol"]]}"><tr class="ticker-row">'
            + "".join(cells) + "</tr>" + _decision_drawer(row, drawer) + "</tbody>"
        )
    return "".join(rows)


def _basket_cards(data):
    by_symbol = {row["symbol"]: row for row in data["watchlist"]}
    cards = []
    for sector in data["sectors"]:
        odds_rows = [by_symbol[symbol] for symbol in sector["odds_order"]]
        leader = sector["best_finite_odds_symbol"]
        exposure, cap = sector["sector_exposure_pct"], sector["sector_cap_pct"]
        usage = min(HUNDRED, exposure / cap * HUNDRED) if cap else ZERO
        budget = f"{_pct(exposure)} / {_pct(cap)}"
        budget_class = "budget-over" if exposure > cap else "budget-normal"
        display = [
            f'<article class="basket"><h3>{escape(sector["label"])}</h3>',
            f'<p class="budget-reading">赛道预算 <strong>{budget}</strong></p>',
            f'<div class="budget-track {budget_class}" role="meter" aria-label="赛道预算使用进度"'
            f' aria-valuemin="0" aria-valuenow="{usage:.2f}" aria-valuemax="100" aria-valuetext="{budget}">'
            f'<span style="width:{usage:.2f}%"></span></div>',
        ]
        if odds_rows:
            if leader:
                display.append(
                    f'<p class="basket-leader"><span class="badge odds-positive">当前有限赔率最优</span>'
                    f' <strong>{escape(leader)} · {escape(_ratio(by_symbol[leader]))}</strong></p>'
                )
            else:
                display.append('<p>本组暂无正常范围内的有限赔率。</p>')
            display.append('<ul class="pair-rank">')
            for row in odds_rows:
                display.append(f'<li><strong>{escape(row["symbol"])}</strong><span>{escape(_ratio(row))}</span></li>')
            display.append('</ul>')
            discount_rank = ' → '.join(escape(symbol) for symbol in sector["base_discount_order"])
            display.append(f'<p class="muted">基准折价排序 {discount_rank}</p>')
        else:
            display.append('<p>本次报价快照无本组标的。</p>')
        cards.append(''.join(display) + '</article>')
    return ''.join(cards)


def _consensus_details(data):
    elements = []
    for row in data["watchlist"]:
        gap = row["consensus_gap"]
        if gap is None:
            continue
        sources = gap["consensus_source"] or "未取得来源"
        parts = [
            f'<details><summary>{escape(row["symbol"])} · {escape(gap["as_of_date"])} · {escape(gap["currency"])}</summary>',
            f'<p class="muted">{escape(sources)}</p>',
        ]
        if gap["metrics"]:
            parts.append('<div class="table-scroll"><table><thead><tr><th>期间</th><th>指标</th>'
                         '<th>一致预期</th><th>内部基准</th><th>报价隐含</th></tr></thead><tbody>')
            for metric in gap["metrics"]:
                values = [metric["period"], ' · '.join((metric["metric_name"], metric.get("unit", ""))).rstrip(' ·')]
                values.extend(_number(metric[key])
                              for key in ("consensus", "our_base", "implied_by_price"))
                parts.append('<tr>' + ''.join(f'<td>{escape(value)}</td>' for value in values) + '</tr>')
            parts.append('</tbody></table></div>')
        elements.append(''.join(parts) + '</details>')
    return ('<section class="panel" id="consensus" data-consensus-gap><h2>一致预期快照</h2>'
            + ''.join(elements) + '</section>' if elements else '')


def render_terminal(data):
    """Render useful tables without scripts and add filters for an offline browser."""
    template = Template(TERMINAL_TEMPLATE.read_text(encoding="utf-8"))
    portfolio = data["portfolio"]
    options = ''.join(f'<option value="{escape(sector["sector_group"], quote=True)}">'
                      f'{escape(sector["label"])}</option>' for sector in data["sectors"])
    with localcontext(DECIMAL_CONTEXT):
        return template.substitute(
            mode="沙盒演练" if data["sandbox"] else "离线研究",
            as_of=escape(' / '.join(dict.fromkeys(value[:10] for value in data["quotes_at"]))),
            nav=f'{_number(portfolio["nav"])} {escape(portfolio["base_currency"])}',
            cash_pct=_pct(portfolio["cash_pct"]),
            bear_drawdown=_pct(data["risk"]["scenarios"]["bear"]["drawdown_pct"]),
            rows=_watchlist_rows(data),
            row_count=len(data["watchlist"]),
            sector_options=options,
            sector_cards=_basket_cards(data),
            risk_panel=render_risk_html(data["risk"], live_market=data.get("live_market")),
            consensus_panel=_consensus_details(data),
            disclaimer=escape(DISCLAIMER),
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=DISCLAIMER)
    parser.add_argument("--research-root", type=Path, required=True)
    parser.add_argument("--portfolio-dir", type=Path, required=True)
    parser.add_argument("--quotes", type=Path, help="default: portfolio-dir/frozen-quotes.json")
    parser.add_argument("--portfolio-quotes", type=Path, help="override portfolio marks only")
    parser.add_argument("--fx-rates", type=Path)
    parser.add_argument("--what-if", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        root = args.research_root.resolve()
        output = args.output_dir.resolve()
        if output.is_relative_to(root):
            raise ValueError("output-dir cannot write inside research-root")
        portfolio = args.portfolio_dir.resolve()
        data = scan_watchlist(
            root, _read(portfolio / "mandate.json"), read_entries(portfolio / "ledger.jsonl"),
            _read(args.quotes or portfolio / "frozen-quotes.json"),
            fx_rates=_read(args.fx_rates) if args.fx_rates else None,
            portfolio_quotes=_read(args.portfolio_quotes) if args.portfolio_quotes else None,
            what_if=_read(args.what_if) if args.what_if else None,
            sandbox="sandbox" in portfolio.parts or "sandbox" in output.parts,
        )
        contents = {"watchlist-screener.json": json.dumps(data, ensure_ascii=False, indent=2,
                                                           default=str) + "\n",
                    "buy-side-terminal.html": render_terminal(data)}
        write_report_bundle(output, contents)
        print(json.dumps({"securities": len(data["watchlist"]),
                          "files": [str(output / name) for name in contents],
                          "disclaimer": DISCLAIMER}, ensure_ascii=False))
        return 0
    except (ValueError, OSError, ArithmeticError) as exc:
        print(f"晨会扫描失败。{exc}", file=sys.stderr)
        print(DISCLAIMER + "。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
