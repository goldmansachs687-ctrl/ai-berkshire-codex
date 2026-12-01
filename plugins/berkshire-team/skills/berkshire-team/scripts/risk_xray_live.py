"""Prepare the read-only HTML inputs for the browser's exact risk simulator."""

from collections.abc import Mapping
from decimal import Decimal
import json
from pathlib import Path

from risk_xray import SECTOR_LABELS


ASSET = Path(__file__).with_name("risk_xray_live")
SCENARIOS = ("bear", "first_tier", "base", "bull")
ENGLISH_LABELS = {
    "仓位实时试算": "Live sizing simulator",
    "等待试算": "Ready to simulate",
    "现金随拟议仓位调整。持仓按各情景同时重估，报价和汇率沿用原快照。":
        "Cash adjusts to the proposed weight. Each scenario reprices all holdings using the snapshot quotes and FX.",
    "启用 JavaScript 即可调整仓位并查看压力净值。": "Enable JavaScript to change weights and compare stressed NAV.",
    "试算标的": "Security",
    "拟议仓位范围": "Proposed weight range",
    "拟议仓位 %": "Proposed weight %",
    "当前情景最大回撤": "Worst current scenario",
    "拟议情景最大回撤": "Worst proposed scenario",
    "回撤变化": "Drawdown change",
    "保守情景单票净值贡献": "Selected security contribution in bear case",
    "四情景当前与拟议组合净值": "Current and proposed NAV across four scenarios",
    "当前组合": "Current portfolio",
    "拟议组合": "Proposed portfolio",
    "各情景组合净值与风险贡献": "Scenario NAV and risk contribution",
    "情景": "Scenario",
    "当前组合净值": "Current NAV",
    "拟议组合净值": "Proposed NAV",
    "当前回撤": "Current drawdown",
    "拟议回撤": "Proposed drawdown",
    "单票贡献": "Security contribution",
    "当前 → 拟议": "Current → proposed",
}


def build_live_market(summary, risk, candidates=(), *, fx_rates=None, sector_labels=None):
    """Collect marked holdings, unit-currency scenarios, and explicit rates."""
    positions = summary["positions"]
    base = summary["base_currency"]
    source = candidates.items() if isinstance(candidates, Mapping) else (
        (row["symbol"], row) for row in candidates
    )
    rates = fx_rates or {}
    universe = {}
    for symbol, row in source:
        quote = row.get("quote", row)
        valuation = row.get("valuation", row)
        currency = quote["currency"]
        universe[symbol] = {
            "company": row.get("company", symbol),
            "sector_group": row["sector_group"],
            "price": quote["price"],
            "currency": currency,
            "fx_rate": rates.get(currency, row.get("fx_rate")) if currency != base else 1,
            **{key: valuation[key] for key in SCENARIOS},
        }
    marked = {}
    for symbol, holding in positions.items():
        # The positions are already marked in the portfolio currency. Keep the
        # exact reference prices from the risk engine when they are available.
        fields = ("price", "currency", "market_value", "fx_rate", "sector_group")
        marked[symbol] = {key: holding[key] for key in fields}
        strikes = {
            key: risk["scenarios"][key].get("by_symbol", {}).get(symbol, {}).get("scenario_price")
            for key in SCENARIOS
        }
        available = universe.get(symbol, {})
        if any(value is None for value in strikes.values()):
            if not available or available["currency"] != holding["currency"]:
                raise ValueError(f"{symbol}: live risk requires scenarios in the holding's quote currency")
            strikes = {key: available[key] for key in SCENARIOS}
        universe[symbol] = {
            **available, **strikes, "company": available.get("company", symbol),
            **{key: holding[key] for key in fields if key != "market_value"},
        }
    previous = risk.get("what_if") or {}
    return {
        "base_currency": base,
        "nav": summary["nav"],
        "cash": summary["cash"],
        "single_name_cap_pct": summary["single_name_cap_pct"],
        "sector_caps_pct": summary["sector_caps_pct"],
        "sector_labels": {**SECTOR_LABELS, **(sector_labels or {})},
        "positions": marked,
        "candidates": universe,
        "selected_symbol": previous.get("symbol"),
        "target_pct": previous.get("target_pct"),
    }


def _number_strings(value):
    if isinstance(value, Mapping):
        return {key: _number_strings(item) for key, item in value.items()}
    if type(value) is int or isinstance(value, Decimal) and value.is_finite():
        return str(value)
    return value


def render_live_risk(market, *, language="zh"):
    """Keep the data and all simulator assets within the current document."""
    if not market or not market["candidates"]:
        return ""
    labels = ENGLISH_LABELS if language == "en" else {}
    if labels:
        market = {**market, "language": "en"}

    def label(value):
        return labels.get(value, value)

    payload = json.dumps(_number_strings(market), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # The HTML parser processes script end tags before the JSON parser sees them.
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    style = ASSET.with_suffix(".css").read_text(encoding="utf-8")
    script = ASSET.with_suffix(".js").read_text(encoding="utf-8")
    return (
        f'<section class="risk-live" data-risk-live><style>{style}</style>'
        f'<header class="risk-live-head"><h3>{label("仓位实时试算")}</h3>'
        f'<output class="risk-live-status" data-live-status role="status">{label("等待试算")}</output></header>'
        f'<p class="risk-live-note">{label("现金随拟议仓位调整。持仓按各情景同时重估，报价和汇率沿用原快照。")}</p>'
        f'<noscript><p>{label("启用 JavaScript 即可调整仓位并查看压力净值。")}</p></noscript>'
        '<div class="risk-live-controls" data-live-controls hidden>'
        f'<label>{label("试算标的")}<select data-live-symbol></select></label>'
        f'<label>{label("拟议仓位范围")}<input data-live-slider type="range" min="0" max="18" step="0.01">'
        '<span class="risk-live-range"><span>0%</span><span>18%</span></span></label>'
        f'<label>{label("拟议仓位 %")}<input data-live-target type="number" min="0" max="100" step="any" inputmode="decimal"></label>'
        '</div>'
        '<p class="risk-live-context" data-live-context></p>'
        '<dl class="risk-live-metrics" data-live-metrics hidden>'
        f'<div><dt>{label("当前情景最大回撤")}</dt><dd data-live-before>—</dd></div>'
        f'<div><dt>{label("拟议情景最大回撤")}</dt><dd data-live-after>—</dd></div>'
        f'<div><dt>{label("回撤变化")}</dt><dd data-live-delta>—</dd></div>'
        f'<div><dt>{label("保守情景单票净值贡献")}</dt><dd data-live-contribution>—</dd></div>'
        '</dl>'
        '<div class="risk-live-chart" data-live-visuals hidden>'
        f'<svg data-live-chart viewBox="0 0 680 304" role="img" aria-label="{label("四情景当前与拟议组合净值")}">'
        f'<title>{label("四情景当前与拟议组合净值")}</title></svg>'
        f'<p class="risk-live-legend"><span>{label("当前组合")}</span><span>{label("拟议组合")}</span></p>'
        '</div>'
        f'<div class="risk-live-scroll" data-live-table-wrap hidden tabindex="0" aria-label="{label("各情景组合净值与风险贡献")}">'
        '<table class="risk-live-table"><thead><tr>'
        f'<th scope="col">{label("情景")}</th><th scope="col">{label("当前组合净值")}</th><th scope="col">{label("拟议组合净值")}</th>'
        f'<th scope="col">{label("当前回撤")}</th><th scope="col">{label("拟议回撤")}</th><th scope="col">{label("单票贡献")}<br>{label("当前 → 拟议")}</th>'
        '</tr></thead><tbody data-live-table></tbody></table></div>'
        f'<script data-live-market type="application/json">{payload}</script>'
        f'<script>{script}</script></section>'
    )
