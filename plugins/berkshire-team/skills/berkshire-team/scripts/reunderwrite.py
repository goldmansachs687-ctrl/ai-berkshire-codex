"""Turn verified quarterly evidence and a local quote into a research decision note."""

import argparse
from decimal import Decimal, localcontext
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from consensus_gap import TIER_RANGES, evaluate_conviction_tier
import portfolio_ledger as ledger
from risk_xray import evaluate_risk, load_valuation_snapshot


STATUS_LABELS = {"clear": "已核未触发", "triggered": "已核触发", "unknown": "待核"}
BLOCK_LABELS = {
    "single_name_cap": "超过单票上限",
    "sector_cap": "超过赛道上限",
    "insufficient_cash": "组合现金不足",
}
EVIDENCE_LABELS = {
    "redline": "证伪红线", "reestimate": "重估信号",
    "core_facts": "核心事实", "upgrade": "升级信号", "cashflow_floor": "现金流或护城河底线",
}


def _quote(data):
    data = ledger._object(data, "quote")
    as_of = data.get("as_of")
    ledger._timestamp(as_of)
    return {
        "price": ledger._positive(data.get("price"), "quote.price"),
        "currency": ledger._currency(data.get("currency"), "quote.currency"),
        "as_of": as_of, "source": ledger._text(data.get("source"), "quote.source"),
    }


def _evidence(data):
    data = ledger._object(data, "evidence")
    refs = {
        key: ledger._text(value, f"evidence.references.{key}")
        for key, value in ledger._object(data.get("references", {}), "evidence.references").items()
    }
    statuses = {}
    for signal in ("redline", "reestimate"):
        field = f"{signal}_status"
        value = data.get(field, "unknown")
        if not isinstance(value, str) or value not in STATUS_LABELS:
            raise ValueError(f"{field} must be clear, triggered, or unknown")
        if value != "unknown" and signal not in refs:
            raise ValueError(f"{field} requires a {signal} evidence reference")
        statuses[field] = value
    flags = {}
    for field, reference in (
        ("core_facts_verified", "core_facts"), ("cashflow_floor_verified", "cashflow_floor"),
    ):
        flag = data.get(field, False)
        if not isinstance(flag, bool):
            raise ValueError(f"{field} must be a boolean")
        if flag and reference not in refs:
            raise ValueError(f"{field} requires a {reference} evidence reference")
        flags[field] = flag
    quarters = data.get("confirmed_quarters", 0)
    minimum = data.get("required_confirmed_quarters", 1)
    if type(quarters) is not int or quarters < 0:
        raise ValueError("confirmed_quarters must be a nonnegative integer")
    if type(minimum) is not int or minimum not in (1, 2):
        raise ValueError("required_confirmed_quarters must be 1 or 2")
    if quarters and "upgrade" not in refs:
        raise ValueError("confirmed_quarters requires an upgrade evidence reference")
    return {
        "period": ledger._text(data.get("period"), "evidence.period"), "references": refs,
        **statuses, **flags, "confirmed_quarters": quarters, "required_confirmed_quarters": minimum,
    }


def _sector(symbol, quote, target, explicit, portfolio):
    if portfolio is not None:
        if explicit is not None:
            raise ValueError("sector is supplied by the portfolio mandate")
        holding = portfolio["positions"].get(symbol)
        group = holding["sector_group"] if holding else portfolio["symbol_sectors"].get(symbol)
        if not group or group not in portfolio["sector_caps_pct"]:
            raise ValueError(f"no portfolio sector group for {symbol}")
        if holding and (holding["currency"], holding["price"]) != (quote["currency"], quote["price"]):
            raise ValueError("held security mark must match the review quote and currency")
        current = portfolio["sector_exposures_pct"][group]
        position = holding["weight_pct"] if holding else Decimal(0)
        cap = portfolio["sector_caps_pct"][group]
        hard_cap = portfolio["single_name_cap_pct"]
    elif explicit is not None:
        terms = ledger._object(explicit, "sector")
        group = ledger._text(terms["group"], "sector.group") if "group" in terms else None
        current = ledger._percentage(terms.get("current_pct"), "sector.current_pct")
        position = ledger._percentage(terms.get("current_position_pct"), "sector.current_position_pct")
        cap = ledger._positive(terms.get("cap_pct"), "sector.cap_pct")
        hard_cap = Decimal(18)
        if position > current or cap > 100:
            raise ValueError("invalid sector exposure, current position, or cap")
    else:
        group = current = position = cap = None
        hard_cap = Decimal(18)
    projected = current if current is None or target is None else current - position + target
    blockers = []
    if target is not None:
        if target > hard_cap:
            blockers.append("single_name_cap")
        if portfolio is not None:
            prior_value = holding["market_value"] if holding else Decimal(0)
            proposed_amount = portfolio["nav"] * target / 100
            others = sum(
                position["market_value"] for key, position in portfolio["positions"].items()
                if key != symbol and position["sector_group"] == group
            )
            proposed_sector = others + proposed_amount
            projected = proposed_sector * 100 / portfolio["nav"]
            if proposed_sector * 100 > portfolio["nav"] * cap:
                blockers.append("sector_cap")
            if proposed_amount - prior_value > portfolio["cash"]:
                blockers.append("insufficient_cash")
        elif projected is not None and projected > cap:
            blockers.append("sector_cap")
    return {
        "group": group, "current_pct": current, "current_position_pct": position, "cap_pct": cap,
        "projected_pct": projected, "block_reasons": blockers,
    }


def _portfolio_risk(symbol, snapshot, target, portfolio, valuations, root):
    if portfolio is None or symbol not in portfolio["positions"]:
        return None, None
    specs = {}
    for key, value in ledger._object(valuations or {}, "portfolio valuations").items():
        canonical = ledger._symbol(key)
        if canonical in specs:
            raise ValueError(f"duplicate portfolio valuation for {canonical}")
        specs[canonical] = value
    specs[symbol] = {key: snapshot[key] for key in ("currency", "bear", "base", "bull", "first_tier")}
    missing = sorted(portfolio["positions"].keys() - specs.keys())
    if missing:
        return None, "缺少持仓估值快照 " + "、".join(missing)
    proposal = {"symbol": symbol, "target_pct": target} if target is not None else None
    return evaluate_risk(portfolio, specs, proposal, valuation_root=root), None


def evaluate_reunderwrite(data, *, portfolio=None, valuations=None, input_root=None, valuation_root=None):
    """Assess a quarterly evidence snapshot without changing any files or trades."""
    data = ledger._object(data, "review input")
    symbol = ledger._symbol(data.get("symbol"))
    old_tier = data.get("old_tier")
    if not isinstance(old_tier, str) or old_tier not in TIER_RANGES:
        raise ValueError("old_tier must be L0, L1, L2, or L3")
    sandbox = data.get("sandbox", False)
    if not isinstance(sandbox, bool):
        raise ValueError("sandbox must be a boolean")
    quote = _quote(data.get("quote"))
    evidence = _evidence(data.get("evidence"))
    model = load_valuation_snapshot(data.get("valuation"), valuation_root=input_root, symbol=symbol)
    if quote["currency"] != model["currency"]:
        raise ValueError("review quote and valuation must use the same currency")
    price = quote["price"]
    redline = evidence["redline_status"] == "triggered"
    target = data.get("proposed_target_pct")
    if target is not None:
        target = ledger._percentage(target, "proposed_target_pct")
    if redline:
        target = Decimal(0)
    with localcontext(ledger.DECIMAL_CONTEXT):
        if price <= model["bear"]:
            odds = None
        elif price >= model["bull"]:
            odds = Decimal(0)
        else:
            odds = (model["bull"] - price) / (price - model["bear"])
        sector = _sector(symbol, quote, target, data.get("sector"), portfolio)
        risk, risk_gap = _portfolio_risk(symbol, model, target, portfolio, valuations, valuation_root)
        if risk and risk.get("what_if"):
            preview = risk["what_if"]
            sector["projected_pct"] = preview["conviction_inputs"]["sector_exposure_pct"]
            sector["block_reasons"] = preview["block_reasons"]
        projected = sector["projected_pct"]
        research = evaluate_conviction_tier(
            current_price=price, first_tier_price=model["first_tier"], second_tier_price=model["bear"],
            reward_risk_ratio=odds, redline_triggered=redline,
            core_facts_verified=evidence["core_facts_verified"] and evidence["redline_status"] == "clear",
            confirmed_quarters=evidence["confirmed_quarters"],
            required_confirmed_quarters=evidence["required_confirmed_quarters"],
            cashflow_floor_verified=evidence["cashflow_floor_verified"],
            sector_exposure_pct=projected if projected is not None and projected <= 100 else None,
            sector_cap_pct=sector["cap_pct"], portfolio_mandate=sector["cap_pct"] is not None,
        )
        tier, (low, high) = research["tier"], research["target_range_pct"]
        reasons = [BLOCK_LABELS[code] for code in sector["block_reasons"]]
        if risk_gap:
            reasons.append(risk_gap)
        proposed_fits = target is not None and low <= target <= high
        in_higher_tier = int(tier[1]) > int(old_tier[1])
        if target and evidence["redline_status"] == "unknown":
            reasons.append("证伪红线待核，暂按 L0 评估加仓资格")
        if target and evidence["reestimate_status"] == "unknown":
            reasons.append("重估信号待核")
        if target and not evidence["core_facts_verified"]:
            reasons.append("核心事实待核")
        if target and not proposed_fits:
            reasons.append("拟议比例与评估阶梯区间不匹配")
        if target and sector["cap_pct"] is None:
            reasons.append("赛道暴露与上限待核")
        signals_confirmed = evidence["confirmed_quarters"] >= evidence["required_confirmed_quarters"]
        eligible = (
            in_higher_tier and proposed_fits and sector["cap_pct"] is not None and not reasons
            and evidence["reestimate_status"] == "clear"
            and (tier == "L1" or signals_confirmed)
            and (sector["current_position_pct"] is None or target > sector["current_position_pct"])
        )
        if redline:
            conclusion = "证伪清仓"
        elif evidence["reestimate_status"] == "triggered":
            conclusion = "触发重估"
        elif eligible:
            conclusion = "触发加仓"
        else:
            conclusion = "维持观察"
    return {
        "symbol": symbol, "quote": quote, "valuation": model, "reward_risk_ratio": odds,
        "evidence": evidence, "old_tier": old_tier, "new_tier": tier,
        "target_range_pct": research["target_range_pct"], "proposed_target_pct": target,
        "sector": sector, "conclusion": conclusion, "proposal_reasons": reasons,
        "risk": risk, "risk_gap": risk_gap, "sandbox": sandbox, "disclaimer": ledger.DISCLAIMER,
    }


def _numeric(value, suffix=""):
    if value is None:
        return "—"
    with localcontext(ledger.DECIMAL_CONTEXT):
        return f"{value:,.2f}{suffix}"


def render_note(data):
    """Render the decision and the downside of its proposed action, if available."""
    text = ledger._md_text
    quote, model, evidence, sector = (data[key] for key in ("quote", "valuation", "evidence", "sector"))
    title = "# 买方季报重估与调仓备忘录"
    if data["sandbox"]:
        title += "｜沙盒演练"
    low, high = data["target_range_pct"]
    lines = [
        title, "", f"**{data['symbol']} · {text(evidence['period'])} · {data['conclusion']}**", "",
        f"研究阶梯 {data['old_tier']} → {data['new_tier']}，评估区间 {low}%–{high}%。"
        f"拟议目标 {_numeric(data['proposed_target_pct'], '%')}。{data['disclaimer']}。", "",
        f"报价 {quote['price']} {quote['currency']}，时点 {text(quote['as_of'])}，来源 {text(quote['source'])}。",
        f"估值输入 {text(model['source'])}。保守值 {_numeric(model['bear'])}、基准值 {_numeric(model['base'])}、"
        f"顺利值 {_numeric(model['bull'])}、一档线 {_numeric(model['first_tier'])}，报价币种 {quote['currency']}。"
        f"赔率 {_numeric(data['reward_risk_ratio'], ' 倍')}。", "",
        "## 证据核对", "",
        f"- 证伪红线 {STATUS_LABELS[evidence['redline_status']]}。重估信号 {STATUS_LABELS[evidence['reestimate_status']]}。",
        f"- 核心事实{'已核' if evidence['core_facts_verified'] else '待核'}，"
        f"连续兑现 {evidence['confirmed_quarters']} 季，门槛 {evidence['required_confirmed_quarters']} 季，"
        f"现金流或护城河底线{'已核' if evidence['cashflow_floor_verified'] else '待核'}。",
    ]
    for key, value in evidence["references"].items():
        lines.append(f"- {text(EVIDENCE_LABELS.get(key, key))}出处 {text(value)}")
    lines.extend((
        "", "## 组合风控与极端回撤", "",
        f"赛道 {text(sector['group'] or '待核')}，当前 {_numeric(sector['current_pct'], '%')}，"
        f"拟议后 {_numeric(sector['projected_pct'], '%')}，上限 {_numeric(sector['cap_pct'], '%')}。",
    ))
    if sector["current_position_pct"] is not None:
        lines.append(f"当前权重快照 {_numeric(sector['current_position_pct'], '%')}。")
    if data["proposal_reasons"]:
        lines.append("拟议条件待解决事项 " + "、".join(map(text, data["proposal_reasons"])) + "。")
    risk = data["risk"]
    if risk is not None:
        preview = risk.get("what_if")
        lines.extend((
            "", f"净值变动单位 {risk['base_currency']}。拟议后数值为相同报价下的沙盒情景。", "",
            "| 情景 | 变动前回撤 | 拟议后回撤 | 回撤变化（百分点） | 变动前净值损益 | 拟议后净值损益 |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ))
        for scenario, name in (("bear", "保守值"), ("first_tier", "一档线")):
            old = risk["scenarios"][scenario]
            new = (preview.get("after") or {}).get(scenario, {}) if preview else {}
            change = (preview.get("change") or {}).get(scenario, {}) if preview else {}
            lines.append(
                f"| {name} | {_numeric(old['drawdown_pct'], '%')} | {_numeric(new.get('drawdown_pct'), '%')} | "
                f"{_numeric(change.get('drawdown_pct'))} | {_numeric(old['change_amount'])} | "
                f"{_numeric(new.get('change_amount'))} |"
            )
    else:
        lines.append(f"组合压力测试待补。{text(data['risk_gap'] or '未提供本标的持仓快照')}。")
    return "\n".join(lines) + "\n"


def _read_json(path):
    return ledger.load_json_text(path.read_text(encoding="utf-8"))


def _summarize_input(args, data):
    if args.portfolio_dir is None:
        if any((args.quotes, args.fx_rates, args.valuations)):
            raise ValueError("portfolio snapshot options require --portfolio-dir")
        return None
    rows = ledger.read_entries(args.portfolio_dir / "ledger.jsonl")
    mandate = _read_json(args.portfolio_dir / "mandate.json")
    rates = _read_json(args.fx_rates) if args.fx_rates else None
    if args.quotes is None:
        return ledger.summarize_portfolio(mandate, rows, fx_rates=rates)
    quotes = ledger._normalized_quotes(_read_json(args.quotes))
    symbol, quote = ledger._symbol(data.get("symbol")), _quote(data.get("quote"))
    if symbol not in quotes:
        quotes[symbol] = quote
    elif ledger._quote_price(quotes[symbol], quote["currency"], symbol) != quote["price"]:
        raise ValueError("portfolio quote does not match the review quote")
    return ledger.summarize_portfolio(mandate, rows, quotes, rates)


def _write_note(path, content):
    if path.suffix.lower() != ".md":
        raise ValueError("--output must be a Markdown path")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as fh:
        temporary = Path(fh.name)
        try:
            fh.write(content)
            fh.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=ledger.DISCLAIMER)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--portfolio-dir", type=Path)
    parser.add_argument("--quotes", type=Path)
    parser.add_argument("--fx-rates", type=Path)
    parser.add_argument("--valuations", type=Path)
    args = parser.parse_args(argv)
    try:
        data = ledger._object(_read_json(args.input), "review input")
        book = _summarize_input(args, data)
        result = evaluate_reunderwrite(
            data, portfolio=book, valuations=_read_json(args.valuations) if args.valuations else None,
            input_root=args.input.parent, valuation_root=args.valuations.parent if args.valuations else None,
        )
        output = render_note(result)
        if args.output:
            _write_note(args.output, output)
        else:
            sys.stdout.write(output)
    except (ValueError, OSError, ArithmeticError) as exc:
        print(f"重估备忘录未生成。{exc}", file=sys.stderr)
        print(ledger.DISCLAIMER + "。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
