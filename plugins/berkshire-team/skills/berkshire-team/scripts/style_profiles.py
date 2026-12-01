"""Offline reference profiles and validation for optional tactical research data."""

from datetime import date
from decimal import Context, Decimal, Inexact, localcontext

from audit_core import number


DEFAULT_STYLE = "berkshire_core"
_PROFILES = {
    DEFAULT_STYLE: {
        "label": "伯克希尔基准",
        "archetypes": ("fcff", "capex", "roe", "epv"),
        "weight_factors": (),
    },
    "quality_compounder": {
        "label": "复利质量",
        "archetypes": ("fcff", "roe"),
        "weight_factors": ("reinvestment_runway", "fcf_conversion"),
    },
    "garp_expectation": {
        "label": "成长预期差",
        "archetypes": ("capex", "fcff"),
        "weight_factors": ("reverse_dcf_gap", "capex_payback", "catalyst_delivery"),
    },
    "cyclical_special": {
        "label": "周期与困境反转",
        "archetypes": ("epv", "capex"),
        "weight_factors": ("balance_sheet_floor", "replacement_cost", "inventory_margin_inflection"),
    },
}
MACRO_FIELDS = (
    "rate_fx_sensitivity",
    "realized_vol_max_dd",
    "portfolio_correlation_note",
    "crowding_short_interest",
)


def get_style_profile(style=DEFAULT_STYLE):
    """Return the named profile. Profile weights never alter a strategic model."""
    if not isinstance(style, str) or style not in _PROFILES:
        raise ValueError(f"unknown style profile: {style!r}")
    return {"style": style, **_PROFILES[style]}


def suggest_style_profiles(archetype):
    """Return the core and the compatible optional lenses for an archetype."""
    if archetype not in _PROFILES[DEFAULT_STYLE]["archetypes"]:
        raise ValueError(f"unknown economic archetype: {archetype!r}")
    return tuple(style for style, profile in _PROFILES.items() if archetype in profile["archetypes"])


def _decimal(value, label, lower=None, upper=None):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise ValueError(f"{label} must be a Decimal, integer or decimal string")
    try:
        value = number(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be a finite decimal") from exc
    if (lower is not None and value < lower) or (upper is not None and value > upper):
        raise ValueError(f"{label} is out of range")
    return value


def validate_style_weights(style=DEFAULT_STYLE, weights_pct=None):
    """Normalize optional, researcher-supplied weights expressed as percentages."""
    factors = get_style_profile(style)["weight_factors"]
    if weights_pct is None:
        return {}
    if not isinstance(weights_pct, dict):
        raise ValueError("weights_pct must be an object")
    if not weights_pct:
        return {}
    if not factors:
        raise ValueError("berkshire_core has no tactical weights")
    if set(weights_pct) != set(factors):
        raise ValueError(f"{style} weights_pct must cover exactly: {', '.join(factors)}")
    weights = {
        factor: _decimal(weights_pct[factor], f"weights_pct.{factor}", 0, 100)
        for factor in factors
    }
    digits = sum(len(value.as_tuple().digits) for value in weights.values())
    try:
        # A valid sum can be represented exactly within the supplied precision.
        with localcontext(Context(prec=max(28, digits + 4), traps=[Inexact])):
            total = sum(weights.values(), Decimal(0))
    except Inexact as exc:
        raise ValueError("weights_pct must add to 100") from exc
    if total != 100:
        raise ValueError("weights_pct must add to 100")
    return weights


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value.strip()


def _as_of_date(value, label):
    text = _text(value, label)
    try:
        if date.fromisoformat(text).isoformat() == text:
            return text
    except ValueError:
        pass
    raise ValueError(f"{label} must be a valid YYYY-MM-DD date")


def _observation(data, field):
    label = f"macro_quant_check.{field}"
    if not isinstance(data, dict):
        raise ValueError(f"{label} must be an observation object")
    status = data.get("status")
    if status not in ("missing", "available"):
        raise ValueError(f"{label}.status must be available or missing")
    result = {"status": status, "note": _text(data.get("note"), f"{label}.note")}
    if status == "missing":
        if set(data) != {"status", "note"}:
            raise ValueError(f"{label} with missing status must contain only status and note")
        return result

    result["source"] = _text(data.get("source"), f"{label}.source")
    result["as_of_date"] = _as_of_date(data.get("as_of_date"), f"{label}.as_of_date")
    result["basis"] = _text(data.get("basis"), f"{label}.basis")
    if field == "rate_fx_sensitivity":
        for key in ("rate_shock_bp", "rate_impact_pct", "fx_shock_pct", "fx_impact_pct"):
            result[key] = _decimal(data.get(key), f"{label}.{key}")
    elif field == "realized_vol_max_dd":
        result["realized_vol_pct"] = _decimal(data.get("realized_vol_pct"), f"{label}.realized_vol_pct", 0)
        for key in ("realized_vol_percentile", "max_drawdown_pct", "max_drawdown_percentile"):
            result[key] = _decimal(data.get(key), f"{label}.{key}", 0, 100)
    elif field == "portfolio_correlation_note":
        if "correlation" in data:
            result["correlation"] = (
                None if data["correlation"] is None
                else _decimal(data["correlation"], f"{label}.correlation", -1, 1)
            )
    else:
        flag = data.get("crowding_flag")
        if flag not in ("low", "medium", "high", "unknown"):
            raise ValueError(f"{label}.crowding_flag must be low, medium, high or unknown")
        short_interest = data.get("short_interest_pct")
        if flag == "unknown" and short_interest is None:
            raise ValueError(f"{label} has no known observation; use missing status")
        result["crowding_flag"] = flag
        result["short_interest_pct"] = (
            None if short_interest is None else _decimal(short_interest, f"{label}.short_interest_pct", 0)
        )
    unknown = data.keys() - result.keys()
    if unknown:
        raise ValueError(f"{label} contains unknown fields: {', '.join(sorted(map(str, unknown)))}")
    return result


def validate_macro_quant_check(data=None):
    """Validate an optional four-part evidence note, without market-data calls."""
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ValueError("macro_quant_check must be an object or null")
    if set(data) != set(MACRO_FIELDS):
        raise ValueError(f"macro_quant_check must cover exactly: {', '.join(MACRO_FIELDS)}")
    return {field: _observation(data[field], field) for field in MACRO_FIELDS}
