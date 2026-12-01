"""Validate and display a saved market-consensus comparison without fetching data."""

from datetime import date, datetime
from decimal import Decimal
from html import escape
from pathlib import Path
import re

from audit_core import number
from delivery_dependencies import read_file


INPUT_FILE = "consensus_gap.json"
REQUIRED_FIELDS = ("symbol", "as_of_date", "currency", "consensus_source", "metrics")
METRIC_FIELDS = ("period", "metric_name", "consensus", "our_base", "implied_by_price", "gap_summary")
VALUE_FIELDS = ("consensus", "our_base", "implied_by_price")
TIER_RANGES = {"L0": (0, 0), "L1": (2, 4), "L2": (6, 10), "L3": (12, 18)}
POSITION_DISCLAIMER = "实际交易与仓位由投资者决定"


def _require_fields(data, fields, label):
    if not isinstance(data, dict):
        raise ValueError(f"{label} must be an object")
    missing = [field for field in fields if field not in data]
    if missing:
        raise ValueError(f"{label} missing fields: {', '.join(missing)}")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value.strip()


def _metric_value(value, label):
    if value is None:
        return None
    try:
        return number(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be a finite number, decimal string, or null") from exc


def _iso_day(value, label):
    text = _text(value, label)
    try:
        if date.fromisoformat(text).isoformat() == text:
            return text
    except ValueError:
        pass
    raise ValueError(f"{label} must be a valid YYYY-MM-DD date")


def _finite_number(value, label):
    try:
        return number(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be a finite number or decimal string") from exc


def _positive_number(value, label):
    value = _finite_number(value, label)
    if value <= 0:
        raise ValueError(f"{label} must be positive")
    return value


def _bounded_number(value, label, lower, upper):
    value = _finite_number(value, label)
    if not lower <= value <= upper:
        raise ValueError(f"{label} must be between {lower} and {upper}, inclusive")
    return value


def _validate_sector_cap(value, label, portfolio_mandate):
    if not isinstance(portfolio_mandate, bool):
        raise ValueError("portfolio_mandate must be a boolean")
    if portfolio_mandate:
        cap = _positive_number(value, label)
        if cap > 100:
            raise ValueError(f"{label} must not exceed 100")
        return cap
    return _bounded_number(value, label, 25, 30)


def _validate_reverse_dcf(data):
    label = "reverse_dcf"
    _require_fields(data, (
        "quote_as_of", "quote_price", "discount_rate_pct", "terminal_growth_pct",
        "excess_cash_discount_pct", "stretch_summary",
    ), label)
    timestamp = _text(data["quote_as_of"], f"{label}.quote_as_of")
    try:
        if datetime.fromisoformat(timestamp.replace("Z", "+00:00")).utcoffset() is None:
            raise ValueError("timestamp has no UTC offset")
    except ValueError as exc:
        raise ValueError(f"{label}.quote_as_of must be an ISO 8601 timestamp with a UTC offset") from exc

    discount = _positive_number(data["discount_rate_pct"], f"{label}.discount_rate_pct")
    growth = _finite_number(data["terminal_growth_pct"], f"{label}.terminal_growth_pct")
    if growth >= discount:
        raise ValueError(f"{label}.terminal_growth_pct must be below discount_rate_pct")
    result = {
        "quote_as_of": timestamp,
        "quote_price": _positive_number(data["quote_price"], f"{label}.quote_price"),
        "discount_rate_pct": discount,
        "terminal_growth_pct": growth,
        "excess_cash_discount_pct": _bounded_number(
            data["excess_cash_discount_pct"], f"{label}.excess_cash_discount_pct", 0, 100,
        ),
        "stretch_summary": _text(data["stretch_summary"], f"{label}.stretch_summary"),
    }
    if "quote_currency" in data:
        currency = _text(data["quote_currency"], f"{label}.quote_currency")
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError(f"{label}.quote_currency must be a three-letter uppercase currency code")
        result["quote_currency"] = currency
    if "reproduced_quote" in data:
        result["reproduced_quote"] = _positive_number(
            data["reproduced_quote"], f"{label}.reproduced_quote",
        )
    return result


def _validate_conviction_ladder(data):
    label = "conviction_ladder"
    _require_fields(data, ("tier", "target_range_pct", "upgrade_trigger", "sector_cap_pct"), label)
    tier = _text(data["tier"], f"{label}.tier")
    if tier not in TIER_RANGES:
        raise ValueError(f"{label}.tier must be L0, L1, L2, or L3")
    bounds = data["target_range_pct"]
    if not isinstance(bounds, list) or len(bounds) != 2:
        raise ValueError(f"{label}.target_range_pct must be a two-element array")
    bounds = tuple(_finite_number(value, f"{label}.target_range_pct") for value in bounds)
    if bounds != TIER_RANGES[tier]:
        raise ValueError(f"{label}.target_range_pct must match {tier}: {list(TIER_RANGES[tier])}")
    result = {
        "tier": tier,
        "target_range_pct": list(TIER_RANGES[tier]),
        "upgrade_trigger": _text(data["upgrade_trigger"], f"{label}.upgrade_trigger"),
        "sector_cap_pct": _validate_sector_cap(
            data["sector_cap_pct"], f"{label}.sector_cap_pct", data.get("portfolio_mandate", False),
        ),
    }
    if "portfolio_mandate" in data:
        result["portfolio_mandate"] = data["portfolio_mandate"]
    return result


def evaluate_conviction_tier(
    *, current_price, first_tier_price, second_tier_price, reward_risk_ratio,
    core_facts_verified=False, redline_triggered=False, confirmed_quarters=0,
    required_confirmed_quarters=1, cashflow_floor_verified=False,
    sector_exposure_pct=None, sector_cap_pct=None, portfolio_mandate=False,
):
    """Suggest a research tier from preverified inputs, never a trade instruction.

    Prices share one quote currency. Sector exposure is projected after adding
    the proposed position. Sector percentages use percentage points. Explicit
    portfolio mandates use the cap stated in the mandate.
    """
    price = _positive_number(current_price, "current_price")
    first = _finite_number(first_tier_price, "first_tier_price")
    second = _finite_number(second_tier_price, "second_tier_price")
    odds = _metric_value(reward_risk_ratio, "reward_risk_ratio")
    if odds is not None and odds < 0:
        raise ValueError("reward_risk_ratio must be nonnegative or null")
    for label, flag in (
        ("core_facts_verified", core_facts_verified),
        ("redline_triggered", redline_triggered),
        ("cashflow_floor_verified", cashflow_floor_verified),
        ("portfolio_mandate", portfolio_mandate),
    ):
        if not isinstance(flag, bool):
            raise ValueError(f"{label} must be a boolean")
    if type(confirmed_quarters) is not int or confirmed_quarters < 0:
        raise ValueError("confirmed_quarters must be a nonnegative integer")
    if type(required_confirmed_quarters) is not int or required_confirmed_quarters not in (1, 2):
        raise ValueError("required_confirmed_quarters must be 1 or 2")

    exposure = None if sector_exposure_pct is None else _bounded_number(
        sector_exposure_pct, "sector_exposure_pct", 0, 100,
    )
    cap = None if sector_cap_pct is None else _validate_sector_cap(sector_cap_pct, "sector_cap_pct", portfolio_mandate)
    core_blocked = not core_facts_verified or redline_triggered or price > first
    if core_blocked or (odds is not None and odds < 2):
        tier = "L0"
    elif (
        (price <= second or (odds is not None and odds >= 5))
        and cashflow_floor_verified
        and exposure is not None and cap is not None and exposure <= cap
    ):
        tier = "L3"
    elif odds is None or odds < 3:
        tier = "L0"
    elif confirmed_quarters >= required_confirmed_quarters:
        tier = "L2"
    else:
        tier = "L1"
    return {"tier": tier, "target_range_pct": list(TIER_RANGES[tier]), "disclaimer": POSITION_DISCLAIMER}


def validate_consensus_gap(data):
    """Return normalized chart data, retaining nulls and exact numeric values."""
    _require_fields(data, REQUIRED_FIELDS, INPUT_FILE)
    symbol = _text(data["symbol"], "symbol")
    snapshot_date = _iso_day(data["as_of_date"], "as_of_date")
    currency = _text(data["currency"], "currency")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be a three-letter uppercase currency code")

    source = data["consensus_source"]
    if source is not None:
        source = _text(source, "consensus_source")
    if not isinstance(data["metrics"], list):
        raise ValueError("metrics must be an array")
    metrics = []
    for index, row in enumerate(data["metrics"]):
        label = f"metrics[{index}]"
        _require_fields(row, METRIC_FIELDS, label)
        metric = {
            field: _text(row[field], f"{label}.{field}")
            for field in ("period", "metric_name", "gap_summary", "unit", "basis", "consensus_source")
            if field in row
        }
        if "snapshot_as_of" in row:
            metric["snapshot_as_of"] = _iso_day(row["snapshot_as_of"], f"{label}.snapshot_as_of")
        metric.update({field: _metric_value(row[field], f"{label}.{field}") for field in VALUE_FIELDS})
        if source is None and metric["consensus"] is not None:
            raise ValueError(f"{label}.consensus requires a nonempty consensus_source")
        metrics.append(metric)
    result = {
        "symbol": symbol,
        "as_of_date": snapshot_date,
        "currency": currency,
        "consensus_source": source,
        "metrics": metrics,
    }
    if "reverse_dcf" in data:
        result["reverse_dcf"] = _validate_reverse_dcf(data["reverse_dcf"])
    if "conviction_ladder" in data:
        result["conviction_ladder"] = _validate_conviction_ladder(data["conviction_ladder"])
    return result


def load_consensus_gap(run_dir):
    """Return None for a legacy run with no comparison file."""
    run_dir = Path(run_dir).resolve()
    path = run_dir / INPUT_FILE
    if not path.exists() and not path.is_symlink():
        return None
    _, _, data = read_file(run_dir, INPUT_FILE, parse_float=Decimal)
    try:
        return validate_consensus_gap(data)
    except ValueError as exc:
        raise ValueError(f"{INPUT_FILE}: {exc}") from exc


def _render_reverse_dcf(reverse, metric_currency):
    currency = reverse.get("quote_currency", metric_currency)
    fixed = [
        f"报价 {reverse['quote_price']} {currency}", f"时点 {reverse['quote_as_of']}",
        f"折现率 {reverse['discount_rate_pct']}%", f"永续增速 {reverse['terminal_growth_pct']}%",
        f"富余现金折扣 {reverse['excess_cash_discount_pct']}%",
    ]
    if "reproduced_quote" in reverse:
        fixed.append(f"回代报价 {reverse['reproduced_quote']} {currency}")
    return (
        '<div data-reverse-dcf><h3>反向 DCF</h3>'
        f"<p>{escape(' · '.join(fixed))}</p><p>{escape(reverse['stretch_summary'])}</p></div>"
    )


def _render_conviction_ladder(ladder):
    low, high = ladder["target_range_pct"]
    bounds = f"{low}%" if low == high else f"{low}%–{high}%"
    summary = f"{ladder['tier']} · 研究参考区间 {bounds} · 赛道合并上限 {ladder['sector_cap_pct']}%"
    return (
        '<div data-conviction-ladder><h3>仓位阶梯与加仓触发</h3>'
        f"<p>{escape(summary)}</p><p>升级条件 {escape(ladder['upgrade_trigger'])}</p>"
        f"<p>{POSITION_DISCLAIMER}。</p></div>"
    )


def render_consensus_gap(data):
    """Render a source-labeled offline comparison from validated data."""
    if data is None:
        return ""
    metadata = " · ".join((
        data["symbol"],
        f"快照 {data['as_of_date']}",
        f"金额币种 {data['currency']}",
        f"一致预期来源 {data['consensus_source'] or '未取得'}",
    ))
    rows = []
    for metric in data["metrics"]:
        name = " · ".join(metric[key] for key in ("metric_name", "unit", "basis") if key in metric)
        values = [str(metric[key]) if metric[key] is not None else "—" for key in VALUE_FIELDS]
        period, summary = metric["period"], metric["gap_summary"]
        if "snapshot_as_of" in metric:
            period += f"（{metric['snapshot_as_of']}）"
        source = metric.get("consensus_source")
        if source and source != data["consensus_source"]:
            summary += f" · 快照來源 {source}"
        cells = "".join(f"<td>{escape(cell)}</td>" for cell in (name, *values, summary))
        rows.append(f'<tr><th scope="row">{escape(period)}</th>{cells}</tr>')
    content = "<p>暂无可比指标。</p>"
    if rows:
        headers = "".join(
            f'<th scope="col">{header}</th>'
            for header in ("财期", "指标", "卖方一致预期", "本方基准", "现价隐含", "分歧与缺口")
        )
        content = (
            '<div style="overflow-x:auto"><table>'
            f"<thead><tr>{headers}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
        )
    if "reverse_dcf" in data:
        content += _render_reverse_dcf(data["reverse_dcf"], data["currency"])
    if "conviction_ladder" in data:
        content += _render_conviction_ladder(data["conviction_ladder"])
    return (
        '<section class="block" data-consensus-gap>'
        f"<h2>预期差对照</h2><p>{escape(metadata)}</p>{content}</section>"
    )
