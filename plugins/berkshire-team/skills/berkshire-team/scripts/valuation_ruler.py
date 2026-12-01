"""Render reference valuations and one live personal value on a shared price scale."""
from html import escape
import math
from pathlib import Path


def render_valuation_ruler(points, *, unit, panel_id="personal-valuation"):
    """Return standalone HTML. Supply (label, unrounded value) pairs, quote first."""
    points = [(str(label), float(value)) for label, value in points]
    if not points or not all(math.isfinite(value) for _, value in points):
        raise ValueError("a valuation ruler needs finite reference values")
    low = min(0, *(value for _, value in points))
    high = max(0, *(value for _, value in points))
    if high == low:
        high = 1
    estimate = (high - low) / 4
    magnitude = 10 ** math.floor(math.log10(estimate))
    step = next(multiple * magnitude for multiple in (1, 2, 2.5, 5, 10)
                if multiple * magnitude >= estimate)
    first, last = math.floor(low / step), math.ceil(high / step)
    low, high = first * step, last * step

    def position(value):
        return f"{100 * (value - low) / (high - low):.9f}%"

    def row(label, value, attributes=""):
        pos = position(value) if value is not None else "0%"
        raw = repr(value) if value is not None else ""
        price = f"{value:,.2f}" if value is not None else ""
        return (f'<div class="vr-row" data-vr-row data-value="{raw}" {attributes} style="--vr-pos:{pos}">'
                f'<span class="vr-label">{escape(label)}</span><span class="vr-track" aria-hidden="true">'
                '<i class="vr-bar"></i><i data-vr-marker></i></span>'
                f'<span class="vr-amount" data-vr-amount>{price}</span></div>')

    rows = [row(label, value, 'data-vr-quote' if i == 0 else '')
            for i, (label, value) in enumerate(points)]
    rows.append(row("个人估值", None, 'data-vr-personal hidden'))
    ticks = [f'<span style="left:{position(i * step)}">{i * step:.6g}</span>'
             for i in range(first, last + 1)]
    return (f'<div class="vr-chart" role="group" aria-label="估值标尺（{escape(unit, quote=True)}）" '
            f'data-valuation-ruler data-panel-id="{escape(panel_id, quote=True)}" '
            f'data-step="{step}" data-min="{low}" data-max="{high}" '
            f'style="--vr-zero:{position(0)};--vr-gap:{100 / (last-first):.9f}%">'
            + ''.join(rows) + '<div class="vr-axis" data-vr-axis aria-hidden="true">'
            + ''.join(ticks) + '</div>' + Path(__file__).with_suffix(".html").read_text(encoding="utf-8") + '</div>')
