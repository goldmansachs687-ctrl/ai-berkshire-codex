"""Render a self-contained, offline personal valuation panel in a company's charts.html."""
import json
import math
from pathlib import Path


ARCHETYPE_EVALUATORS = {
    "fcff": "assumption_panel_fcff.js",
    "cash_cow": "assumption_panel_fcff.js",
    "capex": "assumption_panel_capex.js",
    "dual_engine": "assumption_panel_capex.js",
    "roe": "assumption_panel_roe.js",
    "financial": "assumption_panel_roe.js",
    "epv": "assumption_panel_epv.js",
    "cycle": "assumption_panel_epv.js",
}


def load_evaluator(archetype="fcff"):
    """Return the built-in JS evaluator source for one of the four company archetypes."""
    if not isinstance(archetype, str) or archetype not in ARCHETYPE_EVALUATORS:
        raise ValueError(f"unknown company archetype: {archetype}")
    return (Path(__file__).parent / ARCHETYPE_EVALUATORS[archetype]).read_text(encoding="utf-8")


def _scenario_evaluator(evaluator):
    return evaluator.replace("function evaluate(", "function evaluatePath(", 1) + """
function evaluate(model, controls) {
  const { scenarioPath, ...inputs } = controls;
  const scenario = scenarioPath ? model.case_models[scenarioPath] : model;
  if (!scenario) throw Error("未找到所选情景的经营模型。");
  return evaluatePath(scenario, inputs);
}
"""

def render_assumption_panel(config, evaluator=None):
    """Return one HTML section. Read the sibling templates at build time only.

    Pass introduction, price (positive frozen quote), floor (finite frozen estimate),
    priceUnit, evidenceNote, modelNote, model (company payload), controls and presets,
    plus optional archetype ('fcff', 'capex', 'roe', or 'epv').
    Each control has key, label, note, min/max/step (unscaled numbers), scale (e.g.
    100 for percentages), digits and unit. Supply 3–4 evidence-based controls.
    Each preset has a label, a controls mapping and expectedValue from the canonical
    company calculator at full precision. For multiple endpoints of the same view,
    set a shared group label and a distinct variant label on each preset. Mark the
    optional report reference with reference=True to place it beside the main views.
    Use exact=True for a market-implied preset between slider ticks.
    Exact and reference presets retain their stored values on selection and reset.
    Older single-preset configurations use the preset label as the button label.
    Opening the page verifies every preset. The panel sends a document-level
    berkshire:personal-valuation event with detail {panelId, value}. A cleared
    selection or calculation error sends null; valid results use the unrounded value.

    Built-in company archetypes (selected via config['archetype'] or evaluator name):
    - 'fcff' ('cash_cow'): 5-year revenue & adjustable operating margin + Gordon/ROIC
      capped terminal FCFF + liquid cash credit & fixed bridge.
    - 'capex' ('dual_engine'): core operating profit/EBIT + explicit/terminal extra
      maintenance CapEx + bridge credit + WACC & g (for heavy CapEx / dual-engine firms).
    - 'roe' ('financial'): initial book value (bvps) with one-off asset/bad-debt
      haircut (bv_haircut) + explicit/terminal residual income (ROE vs ke & g).
    - 'epv' ('cycle'): near-term cycle cash flows for cycle_years + through-cycle
      normalized mid-cycle margin & maintenance CapEx capitalized as EPV.

    Other models: pass trusted local JS defining evaluate(model, controls), returning
    {value: number, detail: [[label, formatted amount], ...]}. Match the canonical
    model, including its bridge. Throw Error on invalid inputs. For positive values,
    the discount uses personal value as its denominator and the first price line is
    crossed only strictly below 80% of that value. For nonpositive values, the panel
    shows price minus the unrounded estimate and omits both personal comparisons.
    A positive floor defines an inclusive second price line. Zero and negative
    floors keep the signed monetary difference but cannot define that line.
    """
    controls = config["controls"]
    keys = {control["key"] for control in controls}
    if len(keys) != len(controls) or len(controls) not in (3, 4):
        raise ValueError("expected 3–4 distinct valuation controls")
    for control in controls:
        low, high, step, scale = (float(control[k]) for k in ("min", "max", "step", "scale"))
        if not all(map(math.isfinite, (low, high, step, scale))) or low >= high or step <= 0 or scale <= 0:
            raise ValueError(f"invalid slider range for {control['key']}")
    price, floor = float(config["price"]), float(config["floor"])
    if not math.isfinite(price) or price <= 0:
        raise ValueError("price must be finite and positive")
    if not math.isfinite(floor):
        raise ValueError("floor must be finite")
    config = {**config, "price": price, "floor": floor}
    if not config["presets"]:
        raise ValueError("at least one reference valuation is needed")
    groups = {}
    for preset_index, preset in enumerate(config["presets"]):
        group_label = preset.get("group", preset["label"])
        variant_label = preset.get("variant", preset["label"])
        if not all(isinstance(label, str) and label.strip() for label in (group_label, variant_label)):
            raise ValueError("preset group and variant labels must be nonempty")
        reference = preset.get("reference", False)
        exact = preset.get("exact", False)
        if not isinstance(reference, bool) or not isinstance(exact, bool):
            raise ValueError("reference and exact flags must be boolean")
        # Without explicit grouping, keep each legacy preset independently reachable.
        group_key = (reference, preset.get("group", preset_index))
        group = groups.setdefault(group_key, dict(label=group_label, reference=reference, variants=[]))
        group["variants"].append(dict(label=variant_label, index=preset_index))
        if not math.isfinite(float(preset["expectedValue"])) or set(preset["controls"]) != keys:
            raise ValueError(f"incomplete preset {preset['label']}")
        for control in controls:
            val = float(preset["controls"][control["key"]])
            if not float(control["min"]) <= val <= float(control["max"]):
                raise ValueError(f"preset outside slider range: {preset['label']}")
            if not (exact or reference):
                index = (val - float(control["min"])) / float(control["step"])
                if abs(index - round(index)) > 1e-7:
                    raise ValueError(f"preset falls between slider steps: {preset['label']}")
    config["presetGroups"] = list(groups.values())
    files = Path(__file__).parent
    if evaluator is None:
        evaluator = load_evaluator(config.get("archetype", "fcff"))
        if (config.get("model") or {}).get("case_models"):
            evaluator = _scenario_evaluator(evaluator)
    elif isinstance(evaluator, str) and evaluator in ARCHETYPE_EVALUATORS:
        evaluator = load_evaluator(evaluator)
    elif not isinstance(evaluator, str) or "evaluate" not in evaluator:
        raise ValueError("evaluator must be a known archetype name or JS defining evaluate(model, controls)")
    if "</script" in evaluator.lower():
        raise ValueError("evaluator contains an HTML script end tag")
    payload = json.dumps(config, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    # 'script type=application/json' uses raw text, including when labels contain markup.
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    template = (files / "assumption_panel.html").read_text(encoding="utf-8")
    return template.replace("/* EVALUATOR */", evaluator, 1).replace("<!-- PANEL_JSON -->", payload, 1)
