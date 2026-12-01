#!/usr/bin/env python3
"""Single-source-of-truth one-click recomputation for a Berkshire research run.

Sequentially refreshes:
1. Archetype valuations (valuation_archetypes.py -> valuation-results.json / valuation-summary.json)
2. Supplemental valuation methods (valuation_methods.py -> valuation-methods.json)
3. Offline charts & interactive panel (charts.html with latest embedded JS + preset verification)
4. Consolidated stdout summary of scenarios, Tier 1/2 lines, Y1/Y5 anchors, and all triggered warnings.
"""

import argparse
from decimal import Decimal
import html as html_lib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from uuid import uuid4

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from assumption_panel import render_assumption_panel
from consensus_gap import load_consensus_gap, render_consensus_gap
from delivery_dependencies import dependency_name, read_file
from delivery_model import check_model
from evidence_gate import audit
from research_run import save
from valuation_archetypes import (
    _model_with_spec_dates,
    evaluate_archetype,
    normalize_archetype,
    run_archetype_analysis,
)
from valuation_methods import INPUT_FILE as METHODS_INPUT_FILE
from valuation_methods import OUTPUT_FILE as METHODS_OUTPUT_FILE
from valuation_methods import SPEC_CANDIDATES
from valuation_methods import calculate as calculate_methods
from valuation_methods import check_context, risk_reward_from_spec
from valuation_ruler import render_valuation_ruler


ARCHETYPE_OUTPUT_CANDIDATES = ("valuation-results.json", "valuation-summary.json")
LEGACY_MANIFEST = "valuation-manifest.json"
CURRENCY_UNITS = {"HKD": "港元/股", "USD": "美元/股", "CNY": "元/股", "EUR": "欧元/股", "JPY": "日元/股"}


def _json_safe(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def _write_json(path, payload):
    save(path, _json_safe(payload))


def _find_js_runtime():
    node = shutil.which("node") or next(
        (p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if Path(p).exists()),
        None,
    )
    if node:
        return ("node", [node, "-"])
    osa = shutil.which("osascript")
    if osa:
        return ("osascript", [osa, "-l", "JavaScript", "-e"])
    return (None, None)


def _eval_js_batch(evaluator_js, model, controls_list):
    kind, cmd = _find_js_runtime()
    if not kind:
        raise RuntimeError("No JavaScript runtime (node or osascript) available to verify charts.html")
    payload = json.dumps({"model": model, "controlsList": controls_list}, ensure_ascii=False)
    body = (
        evaluator_js
        + "\nconst __input = "
        + payload
        + ";\n"
        "const __evalControls = (preset, controls) => ({\n"
        "  ...(preset && preset.fixedControls ? preset.fixedControls : {}),\n"
        "  ...controls,\n"
        "  ...(preset && preset.fixedExtraCapex != null ? { extra_capex: Number(preset.fixedExtraCapex) } : {}),\n"
        "});\n"
        "const __out = __input.controlsList.map(item => {\n"
        "  try { return {ok: true, res: evaluate(__input.model, __evalControls(item, item.controls))}; }\n"
        "  catch (e) { return {ok: false, err: e.message}; }\n"
        "});\n"
    )
    if kind == "node":
        proc = subprocess.run(cmd, input=body + "process.stdout.write(JSON.stringify(__out));",
                              text=True, capture_output=True, check=True)
        return json.loads(proc.stdout)
    proc = subprocess.run([*cmd, body + "JSON.stringify(__out);"],
                          text=True, capture_output=True, check=True)
    return json.loads(proc.stdout.strip())


def _find_balanced_block(html_text, tag_name, marker):
    start = -1
    for match in re.finditer(rf"<{tag_name}\b[^>]*>", html_text, re.IGNORECASE):
        if marker in match.group(0):
            start = match.start()
            break
    if start < 0:
        return None
    open_re = re.compile(rf"<{tag_name}\b[^>]*>", re.IGNORECASE)
    close_re = re.compile(rf"</{tag_name}\s*>", re.IGNORECASE)
    token_re = re.compile(rf"<{tag_name}\b[^>]*>|</{tag_name}\s*>", re.IGNORECASE)
    depth = 0
    for token in token_re.finditer(html_text, pos=start):
        if open_re.fullmatch(token.group(0)):
            depth += 1
        elif close_re.fullmatch(token.group(0)):
            depth -= 1
            if depth == 0:
                return start, token.end()
    return None


def _extract_panel_and_evaluator(charts_html):
    span = _find_balanced_block(charts_html, "section", "assumption-panel")
    if span is None:
        raise ValueError("charts.html does not contain an assumption-panel section")
    block = charts_html[span[0]:span[1]]
    cfg_match = re.search(
        r'<script\s+type=["\']application/json["\']\s+data-ap=["\']config["\']\s*>(.*?)</script>',
        block,
        re.DOTALL | re.IGNORECASE,
    )
    if not cfg_match:
        raise ValueError("charts.html assumption-panel lacks data-ap=\"config\" JSON")
    config = json.loads(cfg_match.group(1))
    # Extract the exact inline evaluator JS between `"use strict";` and the panel DOM bootstrap.
    script_match = re.search(
        r'<script>\s*\(\(\)\s*=>\s*\{\s*"use strict";\s*(.*?)\s*const panel\s*=',
        block,
        re.DOTALL,
    )
    if not script_match:
        raise ValueError("charts.html assumption-panel lacks inline evaluator script")
    return span, config, script_match.group(1)


def _numeric_equal(a, b, tol=1e-6):
    return abs(float(a) - float(b)) <= tol


def _eval_controls_dict(preset):
    merged = {}
    if isinstance(preset.get("fixedControls"), dict):
        merged.update(preset["fixedControls"])
    merged.update(preset["controls"])
    if preset.get("fixedExtraCapex") is not None:
        merged["extra_capex"] = preset["fixedExtraCapex"]
    return merged


def _evaluate_preset(kind, model, preset, price):
    controls = _eval_controls_dict(preset)
    path = controls.pop("scenarioPath", None)
    if path is not None:
        model = model.get("case_models", {}).get(path)
        if model is None:
            raise ValueError(f"Unknown scenarioPath {path} for preset {preset['label']}")
    return evaluate_archetype(kind, model, controls, price=price)


def _chart_model(spec, old_model=None):
    model = _model_with_spec_dates(spec)
    paths = {
        **spec.get("case_models", {}),
        **{f"reverse_{key}": value for key, value in spec.get("reverse_model_overrides", {}).items()},
    }
    if paths:
        model["case_models"] = {
            **(old_model or {}).get("case_models", {}),
            **{name: _model_with_spec_dates(spec, model=path) for name, path in paths.items()},
        }
    return model


def _reverse_solved_value(rc):
    return rc.get("solved_value", rc.get("implied_value"))


def _reverse_controls(rc):
    return rc.get("controls") or rc.get("base_controls") or {}


def _is_reverse_preset(preset):
    if preset.get("is_reverse"):
        return True
    if not preset.get("exact"):
        return False
    label = (preset.get("label", "") + preset.get("group", "") + preset.get("variant", "")).lower()
    return any(tok in label for tok in ("隐含", "反推", "反解", "implied", "reverse"))


def _reverse_target_hint(preset):
    label = (preset.get("label", "") + preset.get("group", "") + preset.get("variant", "")).lower()
    if "营收" in label or "rev_scale" in label:
        return "rev_scale"
    if "利润率" in label or "margin" in label:
        return "margin"
    if "营业利润" in label or "ebit" in label:
        return "core_ebit"
    if "维护" in label or "maint" in label:
        return "maint_capex"
    if "roe" in label:
        return "roe"
    return None


def _match_reverse_case(preset, reverse_cases):
    if not reverse_cases:
        return None
    if len(reverse_cases) == 1:
        return reverse_cases[0]
    p_ctrls = _eval_controls_dict(preset)
    target_hint = _reverse_target_hint(preset)
    candidates = [
        rc for rc in reverse_cases
        if _reverse_solved_value(rc) is not None and rc.get("target_key") in preset.get("controls", {})
    ]
    if target_hint:
        hinted = [rc for rc in candidates if rc.get("target_key") == target_hint]
        if hinted:
            candidates = hinted
    for rc in candidates:
        target = rc.get("target_key")
        base_c = _reverse_controls(rc)
        if all(k not in p_ctrls or _numeric_equal(p_ctrls[k], base_c[k], tol=1e-3)
               for k in base_c if k != target):
            return rc
    return candidates[0] if candidates else reverse_cases[0]


def _pick_case_value(arch_result, keywords):
    cases = arch_result.get("cases") or {}
    for key, entry in cases.items():
        if any(kw in key.lower() for kw in keywords) and isinstance(entry, dict) and "value" in entry:
            return float(entry["value"])
    return None


def _update_panel_config(config, spec, arch_result):
    updated = dict(config)
    if spec is None or arch_result is None:
        return updated

    kind = normalize_archetype(spec["archetype"])
    model = _chart_model(spec, config["model"])
    price = float(Decimal(str(spec["price"])))
    updated["archetype"] = kind
    updated["model"] = _json_safe(model)
    updated["price"] = price

    rev_list = arch_result.get("reverse_valuation") or []
    old_expected = []
    new_presets = []
    for preset in updated["presets"]:
        p = dict(preset)
        old_expected.append(float(p["expectedValue"]))
        p["controls"] = dict(p["controls"])
        path = p.get("fixedControls", {}).get("scenarioPath")
        if path in spec.get("case_models", {}):
            case_controls = spec["case_controls"][path]
            p["fixedControls"] = {**p["fixedControls"], **{
                key: value for key, value in case_controls.items() if key not in p["controls"]
            }}
            for key in p["controls"].keys() & case_controls.keys():
                p["controls"][key] = float(Decimal(str(case_controls[key])))
            if p.get("fixedExtraCapex") is not None and "extra_capex" in case_controls:
                p["fixedExtraCapex"] = float(Decimal(str(case_controls["extra_capex"])))
        if _is_reverse_preset(p) and (path is None or path == f"reverse_{_reverse_target_hint(p)}"):
            matched_rv = _match_reverse_case(p, rev_list)
            solved_v = _reverse_solved_value(matched_rv) if matched_rv else None
            if matched_rv and solved_v is not None:
                target_key = matched_rv["target_key"]
                rv_ctrls = _reverse_controls(matched_rv)
                for k, v in rv_ctrls.items():
                    if k in p["controls"] and k != target_key:
                        p["controls"][k] = float(Decimal(str(v)))
                if target_key in p["controls"]:
                    p["controls"][target_key] = float(Decimal(str(solved_v)))
                if p.get("fixedExtraCapex") is not None and "extra_capex" in rv_ctrls:
                    p["fixedExtraCapex"] = float(Decimal(str(rv_ctrls["extra_capex"])))
        calc = _evaluate_preset(kind, model, p, spec["price"])
        p["expectedValue"] = float(calc["value"])
        new_presets.append(p)
    updated["presets"] = new_presets

    # Refresh floor: prefer explicit conservative case when matched, else preset closest to old floor.
    old_floor = float(config["floor"])
    cons_val = _pick_case_value(arch_result, ("conservative", "bear", "pessimistic", "保守", "悲观"))
    if cons_val is not None:
        updated["floor"] = cons_val
    elif old_expected:
        best_idx = min(range(len(old_expected)), key=lambda i: abs(old_expected[i] - old_floor))
        if abs(old_expected[best_idx] - old_floor) <= max(0.05, abs(old_floor) * 0.02):
            updated["floor"] = new_presets[best_idx]["expectedValue"]

    # Ensure slider bounds accommodate updated exact presets without altering normal slider ticks.
    for ctrl in updated["controls"]:
        key = ctrl["key"]
        for p in new_presets:
            if p.get("exact") or p.get("reference"):
                val = float(p["controls"][key])
                if val < float(ctrl["min"]):
                    ctrl["min"] = val
                if val > float(ctrl["max"]):
                    ctrl["max"] = val
    return updated


def _extract_ruler_points(charts_html):
    span = _find_balanced_block(charts_html, "div", "data-valuation-ruler")
    if span is None:
        return None, []
    block = charts_html[span[0]:span[1]]
    rows = []
    row_re = re.compile(
        r'<div\s+class="vr-row"[^>]*data-value="([^"]*)"([^>]*)>\s*<span\s+class="vr-label">(.*?)</span>',
        re.DOTALL,
    )
    for match in row_re.finditer(block):
        raw_val, attrs, raw_label = match.group(1), match.group(2), match.group(3)
        if "data-vr-personal" in attrs or not raw_val:
            continue
        rows.append((html_lib.unescape(raw_label).strip(), float(raw_val)))
    return span, rows


def _pick_new_base_value(new_config, arch_result):
    val = _pick_case_value(arch_result or {}, ("base", "neutral", "基准", "中性"))
    if val is not None:
        return val
    ref = (arch_result or {}).get("reference")
    if isinstance(ref, dict) and "value" in ref:
        return float(ref["value"])
    return next(
        (
            float(p["expectedValue"])
            for p in new_config.get("presets", [])
            if not _is_reverse_preset(p)
            and any(k in (p.get("group", "") + p.get("variant", "") + p.get("label", "")).lower()
                    for k in ("基准", "中性", "base", "neutral"))
        ),
        float(new_config["presets"][0]["expectedValue"]) if new_config.get("presets") else None,
    )


def _remap_ruler_points(old_points, old_config, new_config, arch_result):
    old_presets = old_config.get("presets", [])
    new_presets = new_config.get("presets", [])
    new_base_val = _pick_new_base_value(new_config, arch_result)
    remapped = []
    for idx, (label, old_val) in enumerate(old_points):
        if idx == 0:
            remapped.append((label, float(new_config["price"])))
            continue
        # Match by preset label / group / variant first, then tier1, floor, scenario keywords, or closest preset.
        matched_val = None
        for op, np in zip(old_presets, new_presets):
            candidates = {op.get("label", ""), op.get("variant", ""), op.get("group", "")} - {""}
            if label in candidates or any(c and c in label for c in candidates):
                if abs(float(op["expectedValue"]) - old_val) <= max(0.05, abs(old_val) * 0.02):
                    matched_val = float(np["expectedValue"])
                    break
        if matched_val is None and new_base_val is not None and any(
            k in label.lower() for k in ("第一档", "一档", "tier1")
        ):
            matched_val = 0.8 * new_base_val
        if matched_val is None and abs(old_val - float(old_config["floor"])) <= 0.02:
            matched_val = float(new_config["floor"])
        if matched_val is None and arch_result:
            for key_group, kw in (
                (("conservative", "bear", "pessimistic"), ("保守", "悲观", "conservative", "bear", "二档")),
                (("base", "neutral", "reference", "central"), ("基准", "中性", "研究基准", "base", "neutral", "核心")),
                (("bull", "optimistic", "upside"), ("乐观", "顺利", "bull", "optimistic", "upside")),
            ):
                if any(k in label.lower() for k in kw):
                    candidate = _pick_case_value(arch_result, key_group)
                    if candidate is None and key_group[0] == "base":
                        candidate = new_base_val
                    if candidate is not None:
                        matched_val = candidate
                        break
        if matched_val is None and old_presets:
            best_idx = min(range(len(old_presets)), key=lambda i: abs(float(old_presets[i]["expectedValue"]) - old_val))
            if abs(float(old_presets[best_idx]["expectedValue"]) - old_val) <= 0.02:
                matched_val = float(new_presets[best_idx]["expectedValue"])
        remapped.append((label, matched_val if matched_val is not None else old_val))
    return remapped


def _replace_surface_marks(charts_html, new_config):
    base_val = next(
        (float(p["expectedValue"]) for p in new_config["presets"] if not p.get("exact") and (
            "基准" in (p.get("group", "") + p.get("variant", "") + p.get("label", ""))
            or "中性" in (p.get("group", "") + p.get("variant", "") + p.get("label", ""))
            or "base" in (p.get("group", "") + p.get("variant", "") + p.get("label", "")).lower()
        )),
        float(new_config["presets"][0]["expectedValue"]),
    )
    floor_val = float(new_config["floor"])
    price = float(new_config["price"])
    tier1 = base_val * 0.8
    unit = new_config.get("priceUnit", "元/股")
    text = (
        f'收盘 {price:.2f} {unit} · 基准 {base_val:.2f} · '
        f'一档（基准八折）{tier1:.2f} · 二档（保守）{floor_val:.2f}'
    )
    return re.sub(
        r'(<p\s+class=["\']surface-marks["\'][^>]*>)(.*?)(</p>)',
        lambda m: m.group(1) + html_lib.escape(text) + m.group(3),
        charts_html,
        count=1,
        flags=re.DOTALL,
    )


def _default_controls_for_archetype(kind, model, sample_controls):
    wacc_val = float(sample_controls.get("wacc", sample_controls.get("ke", model.get("wacc", 0.10))))
    if kind == "fcff":
        m_val = float(sample_controls.get("margin", model.get("margin", 0.25)))
        g_val = float(sample_controls.get("g", model.get("g", 0.03)))
        liq_val = float(sample_controls.get("liquid_credit", model.get("liquid_credit", 1.0)))
        specs = [
            dict(key="margin", label="稳态营业利润率", note="末年或平行坡道基准营业利润率",
                 min=round(min(0.02, m_val * 0.4), 4), max=round(max(0.60, m_val * 1.5), 4),
                 step=0.005, scale=100, digits=1, unit="%"),
            dict(key="liquid_credit", label="非经营现金折价系数", note="现金与短期投资计入资本桥的比例",
                 min=0.0, max=1.0, step=0.1, scale=100, digits=0, unit="%"),
            dict(key="wacc", label="加权平均资本成本", note="贴现率 WACC",
                 min=max(0.04, round(wacc_val - 0.04, 3)), max=round(wacc_val + 0.06, 3),
                 step=0.005, scale=100, digits=1, unit="%"),
            dict(key="g", label="永续增长率", note="终值永续名义增速 g",
                 min=0.0, max=min(round(wacc_val - 0.01, 3), max(0.05, g_val + 0.02)),
                 step=0.005, scale=100, digits=1, unit="%"),
        ]
    elif kind == "capex":
        ebit_val = float(sample_controls.get("core_ebit", 10.0))
        maint_val = float(sample_controls.get("maint_capex", 0.0))
        bc_val = float(sample_controls.get("bridge_credit", sample_controls.get("liquid_credit", 1.0)))
        ebit_span = max(abs(ebit_val) * 0.6, 10.0)
        maint_max = max(maint_val * 2.5, abs(ebit_val) * 0.5, 10.0)
        specs = [
            dict(key="core_ebit", label="主业核心营业利润", note="主业稳态税前营业利润 EBIT",
                 min=round(max(0.0, ebit_val - ebit_span), 2), max=round(ebit_val + ebit_span, 2),
                 step=round(max(ebit_span / 50.0, 0.01), 2), scale=1, digits=2, unit=""),
            dict(key="maint_capex", label="终值额外维护开支", note="稳态期每年需扣除的额外维护性资本开支",
                 min=0.0, max=round(maint_max, 2),
                 step=round(max(maint_max / 100.0, 0.01), 2), scale=1, digits=2, unit=""),
            dict(key="bridge_credit", label="现金计入系数", note="净现金按比例计入股权价值",
                 min=0.0, max=1.0, step=0.1, scale=100, digits=0, unit="%"),
            dict(key="wacc", label="加权平均资本成本", note="贴现率 WACC",
                 min=max(0.04, round(wacc_val - 0.04, 3)), max=round(wacc_val + 0.06, 3),
                 step=0.005, scale=100, digits=1, unit="%"),
        ]
    elif kind == "roe":
        roe_val = float(sample_controls.get("roe", 0.12))
        hc_val = float(sample_controls.get("bv_haircut", 0.0))
        specs = [
            dict(key="roe", label="可持续净资产收益率", note="显式期平均 ROE",
                 min=round(min(0.0, roe_val - 0.08), 3), max=round(max(0.25, roe_val + 0.08), 3),
                 step=0.005, scale=100, digits=1, unit="%"),
            dict(key="bv_haircut", label="期初净资产减值折让", note="一次性资产重估或坏账扣减比例",
                 min=0.0, max=round(max(0.50, hc_val + 0.2), 2), step=0.01, scale=100, digits=0, unit="%"),
            dict(key="ke", label="股权要求回报率", note="折现率 Ke",
                 min=max(0.05, round(wacc_val - 0.04, 3)), max=round(wacc_val + 0.05, 3),
                 step=0.005, scale=100, digits=1, unit="%"),
            dict(key="g", label="永续增长率", note="终值净资产增速 g",
                 min=0.0, max=max(0.05, float(sample_controls.get("g", 0.03))),
                 step=0.005, scale=100, digits=1, unit="%"),
        ]
    else:
        mid_m = float(sample_controls.get("mid_margin", 0.15))
        cy_val = float(sample_controls.get("cycle_years", 2.0))
        mc_val = float(sample_controls.get("maint_capex", 10.0))
        specs = [
            dict(key="mid_margin", label="跨周期中枢营业利润率", note="正常化年份平均利润率",
                 min=round(min(-0.10, mid_m - 0.15), 3), max=round(max(0.35, mid_m + 0.15), 3),
                 step=0.005, scale=100, digits=1, unit="%"),
            dict(key="cycle_years", label="当前景气持续年数", note="周期切换至中枢利润率前的时间",
                 min=0.0, max=max(5.0, cy_val + 2.0), step=0.5, scale=1, digits=1, unit=" 年"),
            dict(key="maint_capex", label="常态维持资本开支", note="跨周期维持产能所需年化投入",
                 min=0.0, max=max(mc_val * 2.0, 20.0), step=0.5, scale=1, digits=1, unit=""),
            dict(key="wacc", label="加权平均资本成本", note="折现率 WACC",
                 min=max(0.04, round(wacc_val - 0.04, 3)), max=round(wacc_val + 0.06, 3),
                 step=0.005, scale=100, digits=1, unit="%"),
        ]
    return specs


def _coerce_float_controls(ctrl, keys):
    out = {}
    for k in keys:
        if k in ctrl:
            out[k] = float(Decimal(str(ctrl[k])))
    return out


def _synthesize_charts_html(spec, arch_result, methods_result):
    kind = normalize_archetype(spec["archetype"])
    model = _chart_model(spec)
    price = float(Decimal(str(spec["price"])))
    quote_ccy = (methods_result or {}).get("quote_currency") or (methods_result or {}).get("currency")
    price_unit = spec.get("price_unit") or CURRENCY_UNITS.get(quote_ccy, "元/股")
    security = spec.get("security", "研究标的")

    raw_samples = {}
    if "reference_controls" in spec:
        raw_samples["参考情景"] = dict(spec["reference_controls"])
    for k, v in (spec.get("case_controls") or {}).items():
        raw_samples[k] = dict(v)
    if not raw_samples and spec.get("views"):
        for view in spec["views"]:
            for idx, ep in enumerate(view.get("endpoints", [])):
                raw_samples[f"{view['label']}#{idx + 1}"] = dict(ep)
    if not raw_samples:
        raise ValueError("Cannot synthesize charts.html without reference_controls, case_controls, or views")

    first_ctrl = next(iter(raw_samples.values()))
    controls_spec = _default_controls_for_archetype(kind, model, first_ctrl)
    slider_keys = [c["key"] for c in controls_spec]

    presets = []
    for name, ctrl in raw_samples.items():
        case_model = model.get("case_models", {}).get(name)
        calc = evaluate_archetype(kind, case_model or model, ctrl, price=spec["price"])
        slider_vals = {}
        fixed_vals = {}
        for k, v in ctrl.items():
            fval = float(Decimal(str(v)))
            if k in slider_keys:
                slider_vals[k] = fval
            else:
                fixed_vals[k] = fval
        for sk in slider_keys:
            if sk not in slider_vals:
                slider_vals[sk] = float(first_ctrl.get(sk, model.get(sk, 0.0)))
        if case_model is not None:
            fixed_vals["scenarioPath"] = name
        preset = {
            "label": name,
            "controls": slider_vals,
            "expectedValue": float(calc["value"]),
            "exact": True,
        }
        if fixed_vals:
            preset["fixedControls"] = fixed_vals
        presets.append(preset)

    for idx, rc in enumerate(arch_result.get("reverse_valuation") or []):
        solved_v = _reverse_solved_value(rc)
        if solved_v is None:
            continue
        target_key = rc["target_key"]
        if target_key not in slider_keys:
            continue
        ctrl = {**_reverse_controls(rc), target_key: solved_v}
        reverse_path = f"reverse_{target_key}"
        reverse_model = model.get("case_models", {}).get(reverse_path)
        calc = evaluate_archetype(kind, reverse_model or model, ctrl, price=spec["price"])
        slider_vals = {sk: float(Decimal(str(ctrl.get(sk, first_ctrl.get(sk, 0.0))))) for sk in slider_keys}
        fixed_vals = {k: float(Decimal(str(v))) for k, v in ctrl.items() if k not in slider_keys}
        if reverse_model is not None:
            fixed_vals["scenarioPath"] = reverse_path
        preset = {
            "label": f"市场隐含({target_key})" if idx == 0 else f"市场隐含#{idx + 1}({target_key})",
            "controls": slider_vals,
            "expectedValue": float(calc["value"]),
            "exact": True,
            "is_reverse": True,
        }
        if fixed_vals:
            preset["fixedControls"] = fixed_vals
        presets.append(preset)

    for c in controls_spec:
        k = c["key"]
        vals = [p["controls"][k] for p in presets]
        c["min"] = min(float(c["min"]), min(vals))
        c["max"] = max(float(c["max"]), max(vals))
        if c["max"] <= c["min"]:
            c["max"] = c["min"] + max(abs(c["min"]) * 0.5, 1.0)

    floor = _pick_case_value(arch_result, ("conservative", "bear", "pessimistic", "保守", "悲观"))
    if floor is None:
        floor = min(p["expectedValue"] for p in presets)

    panel_cfg = {
        "id": "personal-valuation",
        "archetype": kind,
        "introduction": f"{security} 离线个人假设试算面板，供读者对照正文三情景与二档线自行验证。",
        "price": price,
        "floor": floor,
        "priceUnit": price_unit,
        "evidenceNote": "当前参数与 valuation-spec / valuation-methods 一致。",
        "modelNote": "由 recompute_all.py 根据本轮原型参数与最新求值器自动生成。",
        "model": _json_safe(model),
        "controls": controls_spec,
        "presets": presets,
    }
    ruler_points = [("当前股价", price)] + [(p["label"], p["expectedValue"]) for p in presets if not p.get("exact")]
    if len(ruler_points) == 1:
        ruler_points.append(("保守参考", floor))
    panel_html = render_assumption_panel(panel_cfg)
    ruler_html = render_valuation_ruler(ruler_points, unit=price_unit, panel_id="personal-valuation")
    return (
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head><meta charset=\"utf-8\">"
        f"<title>{html_lib.escape(security)} 估值图表与试算面板</title>"
        "<style>body{font-family:system-ui,-apple-system,sans-serif;max-width:960px;margin:24px auto;padding:0 16px;background:#faf8f3;color:#163c31}</style>"
        f"</head>\n<body>\n<h1>{html_lib.escape(security)} 估值图表</h1>\n"
        f"{panel_html}\n<section class=\"block\"><h2>估值标尺</h2>\n{ruler_html}\n</section>\n</body>\n</html>\n",
        panel_cfg,
    )


def _merge_chart_consensus(html, consensus_gap):
    fragment = render_consensus_gap(consensus_gap)
    span = _find_balanced_block(html, "section", "data-consensus-gap")
    if span is not None:
        start, end = span
        if not fragment and html[end:end + 1] == "\n":
            end += 1
        return html[:start] + fragment + html[end:]
    if fragment:
        closing_body = re.search(r"</body\s*>", html, re.IGNORECASE)
        end = closing_body.start() if closing_body else len(html)
        return html[:end] + fragment + "\n" + html[end:]
    return html


def _write_chart(path, text):
    temporary = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _refresh_consensus_only(charts_path, consensus_gap, original_html=None):
    if original_html is None:
        if consensus_gap is None:
            return None
        original_html = (
            '<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
            '<title>预期差对照</title></head><body></body></html>\n'
        )
    updated_html = _merge_chart_consensus(original_html, consensus_gap)
    if updated_html == original_html:
        return None
    _write_chart(charts_path, updated_html)
    return {}


def _refresh_charts(run_dir, spec, arch_result, methods_result, consensus_gap):
    charts_path = run_dir / "charts.html"
    if not charts_path.exists():
        if spec is None or arch_result is None:
            return _refresh_consensus_only(charts_path, consensus_gap)
        html_text, panel_cfg = _synthesize_charts_html(spec, arch_result, methods_result)
        _, _, embedded_js = _extract_panel_and_evaluator(html_text)
        max_err, js_warnings = _verify_charts_presets(panel_cfg, embedded_js)
        _write_chart(charts_path, _merge_chart_consensus(html_text, consensus_gap))
        return {"panel_config": panel_cfg, "max_error": max_err, "js_warnings": js_warnings}

    original_html = charts_path.read_text(encoding="utf-8")
    if spec is None and _find_balanced_block(original_html, "section", "assumption-panel") is None:
        return _refresh_consensus_only(charts_path, consensus_gap, original_html)
    span, old_config, _ = _extract_panel_and_evaluator(original_html)
    new_config = _update_panel_config(old_config, spec, arch_result)
    new_panel_html = render_assumption_panel(new_config)
    updated_html = original_html[:span[0]] + new_panel_html + original_html[span[1]:]

    ruler_span, old_points = _extract_ruler_points(updated_html)
    if ruler_span and old_points:
        remapped = _remap_ruler_points(old_points, old_config, new_config, arch_result)
        new_ruler_html = render_valuation_ruler(
            remapped,
            unit=new_config["priceUnit"],
            panel_id=new_config.get("id", "personal-valuation"),
        )
        updated_html = updated_html[:ruler_span[0]] + new_ruler_html + updated_html[ruler_span[1]:]

    updated_html = _replace_surface_marks(updated_html, new_config)
    updated_html = _merge_chart_consensus(updated_html, consensus_gap)

    _, verified_cfg, embedded_js = _extract_panel_and_evaluator(updated_html)
    max_err, js_warnings = _verify_charts_presets(verified_cfg, embedded_js)
    _write_chart(charts_path, updated_html)

    return {"panel_config": verified_cfg, "max_error": max_err, "js_warnings": js_warnings}


def _verify_charts_presets(panel_cfg, embedded_js):
    presets = panel_cfg.get("presets", [])
    if not presets:
        return 0.0, []
    batch = _eval_js_batch(embedded_js, panel_cfg["model"], presets)
    max_error = 0.0
    js_warnings = []
    kind = panel_cfg.get("archetype", "fcff")
    model = panel_cfg["model"]
    price = panel_cfg["price"]
    for preset, item in zip(presets, batch):
        if not item.get("ok"):
            raise RuntimeError(f"charts.html JS failed on preset {preset['label']}: {item.get('err')}")
        js_val = float(item["res"]["value"])
        expected_val = float(preset["expectedValue"])
        err = abs(js_val - expected_val)
        py_res = _evaluate_preset(kind, model, preset, price)
        py_err = abs(js_val - float(py_res["value"]))
        err = max(err, py_err)
        if err > max_error:
            max_error = err
        if err > 1e-6:
            raise RuntimeError(
                f"Preset roundtrip mismatch on {preset['label']}: "
                f"js={js_val}, expected={expected_val}, py={py_res['value']}, err={err}"
            )
        if _is_reverse_preset(preset):
            rev_err = abs(js_val - float(price))
            max_error = max(max_error, rev_err)
            if rev_err > 1e-6:
                raise RuntimeError(
                    f"Reverse preset {preset['label']} did not reproduce price {price}: js={js_val}, err={rev_err}"
                )
        for label, amount in item["res"].get("detail", []):
            if "提示" in label:
                js_warnings.append(f"[{preset['label']}] {label}: {amount}")
    return max_error, js_warnings


def _refresh_summary_artifacts(run_dir, spec, arch_result):
    wrote = []
    kind = arch_result["archetype"]
    model = _model_with_spec_dates(spec)
    price = spec["price"]

    results_path = run_dir / "valuation-results.json"
    summary_path = run_dir / "valuation-summary.json"
    existing_summary = None
    if summary_path.exists():
        existing_summary = json.loads(summary_path.read_text(encoding="utf-8"))

    # Refresh any custom `cases` / `wacc_growth_sensitivity` blocks carried by existing summary artifacts.
    enriched_summary = dict(arch_result)
    if existing_summary is not None:
        if "cases" not in enriched_summary and isinstance(existing_summary.get("cases"), dict):
            rebuilt_cases = {}
            for cname, centry in existing_summary["cases"].items():
                if isinstance(centry, dict) and isinstance(centry.get("controls"), dict):
                    rebuilt = evaluate_archetype(kind, model, centry["controls"], price=price)
                    rebuilt["controls"] = centry["controls"]
                    rebuilt_cases[cname] = rebuilt
                else:
                    rebuilt_cases[cname] = centry
            enriched_summary["cases"] = rebuilt_cases
        if isinstance(existing_summary.get("wacc_growth_sensitivity"), (dict, list)):
            enriched_summary["wacc_growth_sensitivity"] = _refresh_wacc_grid(
                existing_summary["wacc_growth_sensitivity"], kind, model, spec, price,
            )

    if results_path.exists() or not summary_path.exists():
        _write_json(results_path, arch_result)
        wrote.append(results_path.name)
    if summary_path.exists():
        _write_json(summary_path, enriched_summary)
        wrote.append(summary_path.name)
    return wrote, enriched_summary


def _refresh_wacc_grid(grid, kind, model, spec, price):
    base_controls = spec.get("reference_controls")
    if not base_controls and spec.get("case_controls"):
        for k, v in spec["case_controls"].items():
            if any(token in k.lower() for token in ("base", "neutral", "基准", "中性")):
                base_controls = v
                break
        if not base_controls:
            base_controls = next(iter(spec["case_controls"].values()))
    if not base_controls:
        return grid

    def refresh_rows(row_list):
        rebuilt = []
        for row in row_list:
            if not isinstance(row, dict):
                rebuilt.append(row)
                continue
            r = dict(row)
            wacc = r.get("wacc")
            g = r.get("g")
            if wacc is not None and g is not None:
                ctrl = {**base_controls, "wacc": wacc, "g": g}
                r["value"] = evaluate_archetype(kind, model, ctrl, price=price)["value"]
            elif isinstance(r.get("values"), dict):
                vals = {}
                for gk in r["values"]:
                    ctrl = {**base_controls, "wacc": wacc, "g": gk}
                    vals[gk] = evaluate_archetype(kind, model, ctrl, price=price)["value"]
                r["values"] = vals
            rebuilt.append(r)
        return rebuilt

    if isinstance(grid, list):
        return refresh_rows(grid)
    out = dict(grid)
    if isinstance(grid.get("rows"), list):
        out["rows"] = refresh_rows(grid["rows"])
    return out


def _collect_all_warnings(arch_summary, methods_result, chart_info):
    warnings = []
    if arch_summary:
        ref = arch_summary.get("reference")
        if isinstance(ref, dict):
            for w in ref.get("warnings") or []:
                warnings.append(f"[reference] {w}")
        for cname, cdata in (arch_summary.get("cases") or {}).items():
            if isinstance(cdata, dict):
                for w in cdata.get("warnings") or []:
                    warnings.append(f"[case:{cname}] {w}")
        for idx, rv in enumerate(arch_summary.get("reverse_valuation") or []):
            rv_warnings = rv.get("warnings") or (rv.get("evaluation") or {}).get("warnings") or []
            for w in rv_warnings:
                warnings.append(f"[reverse#{idx + 1}] {w}")
        for view in arch_summary.get("views") or []:
            for ep_idx, ep in enumerate(view.get("endpoints") or []):
                for w in ep.get("warnings") or []:
                    warnings.append(f"[view:{view.get('id', ep_idx)}] {w}")
    if methods_result:
        for w in methods_result.get("warnings") or []:
            warnings.append(f"[methods] {w}")
        for mname, mres in (methods_result.get("methods") or {}).items():
            if not isinstance(mres, dict):
                continue
            for w in mres.get("warnings") or []:
                warnings.append(f"[methods.{mname}] {w}")
            vals = mres.get("values")
            if isinstance(vals, dict):
                for w in vals.get("warnings") or []:
                    warnings.append(f"[methods.{mname}] {w}")
    if chart_info:
        for w in chart_info.get("js_warnings") or []:
            warnings.append(f"[charts.html] {w}")
    return list(dict.fromkeys(warnings))


def _format_discount_note(price, value):
    p = Decimal(str(price))
    v = Decimal(str(value))
    if v <= 0:
        return f"价值非正，折价不适用（现价 - 估值 = {p - v:+.2f}）"
    disc = (Decimal("1") - p / v) * Decimal("100")
    note = f"{disc:+.2f}%"
    if p / v > Decimal("2"):
        note += f"（现价约为该估值的 {p / v:.1f} 倍）"
    return note


def _print_summary(run_dir, arch_summary, methods_result, chart_info, written_files, all_warnings):
    print(f"=== 一键重算完成：{run_dir} ===")
    print(f"已更新产物: {', '.join(written_files)}")
    if arch_summary:
        price = arch_summary["price"]
        print(f"原型: {arch_summary['archetype']} | 标的: {arch_summary.get('security', '')} | 现价: {price}")
        cases = arch_summary.get("cases") or {}
        base_val = _pick_case_value(arch_summary, ("base", "neutral", "基准", "中性"))
        cons_val = _pick_case_value(arch_summary, ("conservative", "bear", "pessimistic", "保守", "悲观"))
        if cases:
            print("情景估值:")
            for cname, cdata in cases.items():
                if isinstance(cdata, dict) and "value" in cdata:
                    print(f"  - {cname}: {Decimal(str(cdata['value'])):.4f} | 折价: {_format_discount_note(price, cdata['value'])}")
        elif isinstance(arch_summary.get("reference"), dict):
            ref_v = arch_summary["reference"]["value"]
            print(f"参考基准: {Decimal(str(ref_v)):.4f} | 折价: {_format_discount_note(price, ref_v)}")
            base_val = float(ref_v)
        if base_val is None and chart_info:
            base_val = next(
                (float(p["expectedValue"]) for p in chart_info["panel_config"]["presets"] if not p.get("exact")),
                None,
            )
        if cons_val is None and chart_info:
            cons_val = float(chart_info["panel_config"]["floor"])
        if base_val is not None:
            tier1 = Decimal(str(base_val)) * Decimal("0.8")
            p_dec = Decimal(str(price))
            print(f"一档线（基准八折）: {tier1:.4f} | 现价减一档线: {p_dec - tier1:+.4f}")
        if cons_val is not None:
            cons_dec = Decimal(str(cons_val))
            p_dec = Decimal(str(price))
            if cons_dec > 0:
                print(f"二档线（保守情景）: {cons_dec:.4f} | 现价减二档线: {p_dec - cons_dec:+.4f}")
            else:
                print(f"二档线: 保守估值 {cons_dec:.4f} <= 0 不适用 | 现价减保守估值: {p_dec - cons_dec:+.4f}")
        for idx, rv in enumerate(arch_summary.get("reverse_valuation") or []):
            anchors = rv.get("implied_anchors") or {}
            anchors_text = ", ".join(f"{k}={v}" for k, v in anchors.items())
            print(
                f"反推#{idx + 1} ({rv['target_key']}): 隐含值={_reverse_solved_value(rv)} | "
                f"双锚点: {anchors_text}"
            )
    if methods_result:
        risk_reward = methods_result.get("risk_reward")
        if risk_reward is not None:
            ratio = risk_reward["reward_risk_ratio"]
            ratio_text = "—" if ratio is None else f"{ratio:.2f}"
            print(
                f"赔率（{risk_reward['status']}）: {ratio_text} | "
                f"至顺利 {risk_reward['upside_to_bull_pct']:+.2%} | "
                f"至基准 {risk_reward['upside_to_base_pct']:+.2%} | "
                f"至保守下行 {risk_reward['downside_to_bear_pct']:+.2%}"
            )
        report_ccy = methods_result["currency"]
        quote_ccy = methods_result.get("quote_currency", report_ccy)
        print(f"辅助估值法 ({METHODS_OUTPUT_FILE}, 财报={report_ccy}, 报价={quote_ccy}):")
        for mname, mres in (methods_result.get("methods") or {}).items():
            if not isinstance(mres, dict) or mres.get("status") != "computed":
                continue
            vals = mres.get("values") or {}
            if "per_share_quote_ccy" in vals:
                print(
                    f"  - {mname}: quote={vals['per_share_quote_ccy']} {quote_ccy} | "
                    f"report={vals['per_share_report_ccy']} {report_ccy} "
                    f"(legacy per_share={vals['per_share']} {vals['per_share_currency']})"
                )
            elif mname == "forward_comps":
                for card_name, card in (vals.get("metrics") or {}).items():
                    if card.get("status") == "computed":
                        cv = card["values"]
                        print(
                            f"  - forward_comps.{card_name}: quote={cv.get('per_share_quote_ccy')} {quote_ccy} | "
                            f"report={cv.get('per_share_report_ccy')} {report_ccy}"
                        )
    if chart_info and "max_error" in chart_info:
        print(f"charts.html 预设 JS/Python 回代最大误差: {chart_info['max_error']:.2e} (阈值 <= 1.00e-06)")
    if all_warnings:
        print(f"触发体检告警 ({len(all_warnings)} 项):")
        for w in all_warnings:
            print(f"  ! {w}")
    else:
        print("体检告警: 0 项")


def _recompute_legacy_run(root, run_state, consensus_gap):
    """Recalculate a frozen manifest's arithmetic without executing archived code."""
    manifest = read_file(root, LEGACY_MANIFEST, parse_float=Decimal)[2]
    ledger = read_file(root, "evidence.json", parse_float=Decimal)[2]
    try:
        audit_result = audit(ledger, run=run_state)
        passed_ids = {item["id"] for item in audit_result["pass_items"]}
        checks = check_model(root, manifest, ledger, passed_ids)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{LEGACY_MANIFEST} or evidence.json has an invalid structure: {exc}") from exc

    charts_path = root / "charts.html"
    original_html = charts_path.read_text(encoding="utf-8") if charts_path.exists() else None
    chart_info = _refresh_consensus_only(charts_path, consensus_gap, original_html)
    print(f"=== 历史估值复算完成：{root} ===")
    print(f"按 {LEGACY_MANIFEST} 复算 {len(checks)} 项，保留原模型结果。")
    return {
        "written": ["charts.html"] if chart_info is not None else [],
        "archetype_summary": None,
        "methods": None,
        "charts": chart_info,
        "warnings": [],
        "legacy_checks": checks,
    }


def recompute_run(run_dir):
    """Run all deterministic valuation computations and offline chart checks in one pass."""
    root = Path(run_dir).resolve()
    spec_path = next((root / name for name in SPEC_CANDIDATES if (root / name).exists()), None)
    methods_path = root / METHODS_INPUT_FILE
    legacy_only = spec_path is None and not methods_path.exists()
    if legacy_only and not (root / LEGACY_MANIFEST).is_file():
        raise FileNotFoundError(
            f"{root} 缺少 {', '.join((*SPEC_CANDIDATES, METHODS_INPUT_FILE, LEGACY_MANIFEST))}"
        )

    consensus_gap = load_consensus_gap(root)
    run_state = None
    run_path = root / "run.json"
    if run_path.exists() and (legacy_only or methods_path.exists() or consensus_gap is not None):
        _, _, run_state = read_file(root, "run.json")
        run_state = dict(run_state)
        run_state.setdefault("run_id", root.name)
        symbol = run_state.get("symbol")
        if consensus_gap is not None and isinstance(symbol, str) and symbol:
            if consensus_gap["symbol"].casefold() != symbol.strip().casefold():
                raise ValueError("consensus_gap.json symbol must match run.json")

    if legacy_only:
        return _recompute_legacy_run(root, run_state, consensus_gap)

    written_files = []
    spec = None
    arch_result = None
    arch_summary = None
    if spec_path is not None:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        arch_result = run_archetype_analysis(spec)
        wrote_arch, arch_summary = _refresh_summary_artifacts(root, spec, arch_result)
        written_files.extend(wrote_arch)

    methods_result = None
    if methods_path.exists():
        if run_state is not None:
            _, _, methods_payload = read_file(root, METHODS_INPUT_FILE, parse_float=Decimal)
            check_context(methods_payload, run_state)
        else:
            methods_payload = json.loads(methods_path.read_text(encoding="utf-8"), parse_float=Decimal)
        risk_reward = risk_reward_from_spec(spec, cases=(arch_result or {}).get("cases"))
        methods_result = calculate_methods(methods_payload, risk_reward=risk_reward)
        out_name = dependency_name(root, METHODS_OUTPUT_FILE) if run_state is not None else METHODS_OUTPUT_FILE
        _write_json(root / out_name, methods_result)
        written_files.append(out_name)

    chart_info = _refresh_charts(root, spec, arch_summary, methods_result, consensus_gap)
    if chart_info is not None:
        written_files.append("charts.html")

    all_warnings = _collect_all_warnings(arch_summary, methods_result, chart_info)
    _print_summary(root, arch_summary, methods_result, chart_info, written_files, all_warnings)
    return {
        "written": written_files,
        "archetype_summary": arch_summary,
        "methods": methods_result,
        "charts": chart_info,
        "warnings": all_warnings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path, help="Research run directory")
    args = parser.parse_args(argv)
    try:
        recompute_run(args.run)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"recompute_all: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
