"""Build publishable company case pages from explicit public case data."""

from decimal import Decimal, InvalidOperation
from datetime import datetime
import math

from html import escape
import json
import re
from urllib.parse import urlsplit

from study_model import browser_engine, calculate, inputs, snapshot

SLUGS = ("xiaomi", "pop-mart", "pdd", "nvidia", "apple", "microsoft", "alphabet", "amazon", "meta", "tesla")
SOURCE_HOSTS = {
    "www.sec.gov", "www.hkexnews.hk", "www1.hkexnews.hk", "ir.mi.com", "chartexchange.com",
    "investor.pddholdings.com", "investor.nvidia.com", "nvidianews.nvidia.com", "s201.q4cdn.com", "oag.ca.gov", "stockanalysis.com", "www.microsoft.com", "abc.xyz", "longbridge.com",
    "www.apple.com", "investor.apple.com", "content.etnet.com.hk", "warrants.etnet.com.hk", "www.chinamoney.com.cn", "ir.miniso.com",
}
MODELS = {
    "segment": (("revenue", "gross_margin", "expenses"), ("gross_profit", "profit", "breakeven_margin")),
    "cash_capitalization": (("operating_cash", "ppe", "intangibles", "lease", "annual_factor", "discount"),
                            ("period_cash", "annual_cash", "capitalized_cash")),
    "inventory_cash": (("annual_cost", "starting_days", "scenario_days"), ("starting_balance", "scenario_balance", "cash_release")),
    "reverse_fcff": (("revenue", "margin", "growth", "tax", "conversion", "wacc", "terminal_growth", "net_cash", "ads", "fx", "price"),
                     ("per_ads", "implied_margin", "y1_revenue", "y5_revenue", "y1_fcff", "y5_fcff", "terminal_share")),
    "dso": (("revenue", "period_days", "starting_dso", "scenario_dso"),
            ("per_day", "base_receivables", "scenario_receivables", "cash_tied")),
}
HOME = "../../index.html"
LIBRARY = HOME + "#cases"
PDD_PUBLIC_LAB = "https://pdd-valuation-lab.warren-chase.chatgpt.site"


def bilingual(value):
    if isinstance(value, str):
        return escape(value)
    return (
        f'<span class="zh" lang="zh-CN">{escape(value["zh"])}</span>'
        f'<span class="en" lang="en">{escape(value["en"])}</span>'
    )


def words(zh, en):
    return bilingual({"zh": zh, "en": en})


def valid_url(url):
    parsed = urlsplit(url)
    return url == PDD_PUBLIC_LAB or (
        parsed.scheme == "https" and parsed.netloc in SOURCE_HOSTS and bool(parsed.path)
    )


def load_study(directory):
    case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    validate_study(case, directory.name)
    for lab in case["labs"]:
        expected_in, expected_out = MODELS[lab["kind"]]
        inputs = [row["key"] for row in lab["inputs"]]
        outputs = [row["key"] for row in lab["outputs"]]
        if sorted(inputs) != sorted(expected_in) or sorted(outputs) != sorted(expected_out):
            raise ValueError(f"{directory.name}: lab input/output contract mismatch for {lab['kind']}.")
        for row in lab["inputs"]:
            try:
                value, low, high, step = (Decimal(row[key]) for key in ("value", "min", "max", "step"))
                if not all(item.is_finite() for item in (value, low, high, step)) or not low <= value <= high or step <= 0:
                    raise ValueError(f"{directory.name}: malformed control {row['key']}.")
            except InvalidOperation as error:
                raise ValueError(f"{directory.name}: malformed control {row['key']}.") from error
    return case


def sources_of(case):
    rows = case["sources"]
    return rows if isinstance(rows, dict) else {row["id"]: row for row in rows}


def validate_study(case, slug, allowed_links=()):
    sources = sources_of(case)
    if len(sources) != len(case["sources"]) or not all(
        re.fullmatch(r"[a-z][a-z0-9_-]*", key) and (valid_url(row["url"]) or row["url"] in allowed_links)
        for key, row in sources.items()
    ):
        raise ValueError(f"{slug}: unregistered or invalid source")
    for key in ("business", "evidence", "monitor"):
        if not case[key]:
            raise ValueError(f"{slug}: missing {key}")
    registered_urls = {entry["url"] for entry in sources.values()}

    def verify_refs(obj):
        if isinstance(obj, list):
            for item in obj:
                verify_refs(item)
        elif isinstance(obj, dict):
            if "source" in obj and obj["source"] not in sources:
                raise ValueError(f"{slug}: unregistered evidence reference {obj['source']}")
            for field in ("sources", "source_ids"):
                if isinstance(obj.get(field), list) and not all(ref in sources for ref in obj[field]):
                    raise ValueError(f"{slug}: valuation or narrative references an unknown source")
            for item in obj.values():
                verify_refs(item)
        elif isinstance(obj, str) and obj.startswith(("http://", "https://")) and obj not in registered_urls:
            raise ValueError(f"{slug}: external URL missing from source registry")

    for key, content in case.items():
        if key != "sources":
            verify_refs(content)
    quote, spec = case["quote"], case["valuation"]
    if quote["source"] not in sources or not math.isfinite(float(quote["value"])) or float(quote["value"]) <= 0:
        raise ValueError(f"{slug}: invalid price or quote source")
    if datetime.fromisoformat(quote["date"]).tzinfo is None:
        raise ValueError(f"{slug}: quote must include the exchange time zone")
    if quote.get("symbol",case["symbol"]) != case["symbol"]:
        raise ValueError(f"{slug}: price and study refer to different share classes")
    if case["archetype"] not in ("fcff","capex","epv","roe") or len(spec["views"]) not in (3,4):
        raise ValueError(f"{slug}: invalid archetype or investor views")
    if not 3 <= len(spec["controls"]) <= 4 or not spec["reverse_cases"]:
        raise ValueError(f"{slug}: missing operating assumptions or reverse valuation")
    if not all(key in sources for key in spec.get("sources", [])):
        raise ValueError(f"{slug}: missing valuation source")


def fmt(value, digits=2, signed=False):
    if value is None:
        return "—"
    number = float(value)
    if abs(number) < .5 * 10**-digits:
        number = 0
    return format(number, ("+" if signed else "") + f",.{digits}f").replace("-", "−")


def discount(value, quote):
    if value <= 0:
        return words("价值非正，报价减价值为 ", "Nonpositive value; quote less value is ") + fmt(quote-value)
    rate = (1 - quote / value) * 100
    label = fmt(rate, 1, True) + "%"
    if rate < -100:
        multiple = fmt(quote / value, 1)
        return words(f"{label}（现价约为该估值的 {multiple} 倍）", f"{label} (price is about {multiple}× this value)")
    return label


def card_grid(rows, sources):
    result = []
    for row in rows:
        label = row.get("title", row.get("label"))
        body = row.get("body", row.get("note"))
        value = '<strong class="evidence-value">' + bilingual(row["value"]) + '</strong>' if "value" in row else ""
        ref = row.get("source")
        link = f' <a class="source-ref" href="#source-{escape(ref)}">{bilingual(sources[ref]["title"])}</a>' if ref else ""
        result.append(f'<article class="study-card"><h4>{bilingual(label)}</h4>{value}<p>{bilingual(body)}{link}</p></article>')
    return '<div class="study-grid">' + ''.join(result) + '</div>'


METHODS = {"dcf": "DCF", "epv": "EPV", "sotp": "SOTP", "forward": "EV/EBIT · EV/FCFF", "pe": "P/E"}
FACTORS = {"operating_path": ("经营路径", "Operating path"), "maintenance": ("扩建与维护", "Expansion and maintenance"),
           "terminal": ("终值假设", "Terminal assumptions"), "capital_bridge": ("资本桥与稀释", "Equity bridge and dilution"),
           "discount_rate": ("要求回报", "Required return"), "joint": ("合并影响", "Combined effect")}
VARIABLES = {"margin": ("稳态营业利润率","Sustainable operating margin"), "rev_scale": ("营收倍数","Revenue scale"),
    "core_ebit": ("首年核心营业利润","Year-one core EBIT"), "maint_capex": ("每年维护支出","Recurring maintenance spending"),
    "mid_margin": ("跨周期营业利润率","Through-cycle operating margin"), "roe": ("可持续净资产收益率","Sustainable ROE"),
    "wacc":("企业资本成本","WACC"), "liquid_credit":("剩余现金计入比例","Surplus cash credited"),
    "cycle_years":("周期持续年数","Years in cycle"),
    "bv_haircut": ("期初净资产减值率","Opening book-value haircut"), "expansion_roic": ("扩建回报率","Return on expansion")}
PERCENT_KEYS = {"margin","mid_margin","roe","bv_haircut","expansion_roic","wacc","g","ke","liquid_credit","bridge_credit","terminal_roe"}
def assumption(key, value):
    if key in PERCENT_KEYS:
        return fmt(value*100, 2)+"%"
    return fmt(value, 3 if key == "rev_scale" else 2) + ("×" if key == "rev_scale" else "")


def amount_unit(case, language):
    unit = case["valuation"]["amount_unit"]
    if isinstance(unit, dict):
        return unit[language]
    if language == "zh":
        return {"USD bn":"十亿美元","CNY bn":"十亿元人民币","USD billion":"十亿美元","USD million":"百万美元","RMB billion":"十亿元人民币",
                "CNY billion":"十亿元人民币","RMB million":"百万元人民币","CNY million":"百万元人民币"}.get(unit, unit)
    return unit


def quoted_at(case, lang):
    quoted = datetime.fromisoformat(case["quote"]["date"])
    day = quoted.strftime("%Y-%m-%d")
    if quoted.tzinfo is None:
        return day
    offset = quoted.strftime("%z")
    zones = {"+0800": ("香港时间", "HKT"), "-0400": ("美东时间", "EDT"), "-0500": ("美东时间", "EST")}
    zone = zones.get(offset, (offset, offset))[0 if lang == "zh" else 1]
    return f'{day} {quoted:%H:%M} {zone}'


def prose_amount(case, value, lang):
    unit = amount_unit(case, "en")
    if lang == "zh":
        scales = {"USD billion": (10,"亿美元"), "USD bn": (10,"亿美元"), "USD million": (.01,"亿美元"),
                  "CNY bn": (10,"亿元人民币"), "CNY billion": (10,"亿元人民币"), "CNY million": (.01,"亿元人民币")}
        if unit in scales:
            factor, name = scales[unit]
            return fmt(value * factor) + " " + name
    return fmt(value) + " " + amount_unit(case,lang)


def anchor_text(case, pair, lang, variable=None):
    lines = []
    for year in ("y1", "y5"):
        row = pair[year]
        values = []
        if "margin" in row:
            values.append(("营业利润率 " if lang=="zh" else "margin ")+fmt(row["margin"]*100,1)+"%")
        if "revenue" in row and case["archetype"]=="fcff":
            values.append(("营收 " if lang=="zh" else "revenue ")+prose_amount(case,row["revenue"],lang))
        if case["archetype"]=="capex":
            values.append(("营业利润 " if lang=="zh" else "EBIT ")+prose_amount(case,row["ebit"],lang))
        if variable == "maint_capex":
            values.append(("企业自由现金流 " if lang == "zh" else "FCFF ") + prose_amount(case, row["fcff"], lang))
        if "roe" in row:
            values.append("ROE "+fmt(row["roe"]*100,1)+"%")
        if not values:
            values.append(("自由现金流 " if lang=="zh" else "FCFF ")+fmt(row.get("fcff"))+" "+amount_unit(case,lang))
        lines.append(year.upper()+" "+"、".join(values) if lang=="zh" else year.upper()+" "+", ".join(values))
    return ("；" if lang=="zh" else " / ").join(lines)


def quote_readthrough(case, rows):
    """Format an authored opening with the historical close and both model anchors."""
    if "quote_readthrough" not in case:
        return None
    quote = case["quote"]
    day = datetime.fromisoformat(quote["date"])
    currency = quote["currency"]
    price = fmt(quote["value"])
    values = {
        "zh": {"date": f"{day.year} 年 {day.month} 月 {day.day} 日",
               "price": price + " " + {"HKD": "港元", "USD": "美元"}.get(currency, currency)},
        "en": {"date": f"{day:%B} {day.day}, {day.year}",
               "price": {"HKD": "HK$", "USD": "US$"}.get(currency, currency + " ") + price},
    }
    spec = case["valuation"]
    for request, row in zip(spec["reverse_cases"], rows):
        name = request.get("anchor_name")
        if not name:
            continue
        if row["status"] != "solved":
            return None
        controls = {**spec["reference_controls"], **request.get("controls", {})}
        for lang, fields in values.items():
            point = {}
            if "liquid_credit" in controls:
                point["credit"] = f'{100 * float(controls["liquid_credit"]):g}%'
            for year, anchor in row["anchors"].items():
                if "margin" in anchor:
                    point[year + "_margin"] = fmt(100 * anchor["margin"]).rstrip("0").rstrip(".") + "%"
                if "ebit" in anchor:
                    ebit = anchor["ebit"]
                    point[year + "_ebit"] = (f"RMB {fmt(ebit)} billion" if lang == "en" and amount_unit(case, lang) == "CNY bn"
                                             else prose_amount(case, ebit, lang))
            fields[name] = point
    return bilingual({lang: case["quote_readthrough"][lang].format_map(fields) for lang, fields in values.items()})


def reverse_display(case, snap):
    quote=case["quote"]
    rows=snap["reverse"]
    spec = case["valuation"]
    solved = [i for i, row in enumerate(rows) if row["status"] == "solved"]
    outside = [i for i, row in enumerate(rows) if row["status"] == "outside"]
    if solved:
        selected = solved[0]
    elif outside:
        selected = min(outside, key=lambda i: abs(rows[i]["boundary_gap"]))
    else:
        selected = 0
    chosen, request = rows[selected], spec["reverse_cases"][selected]
    text = {}
    for lang in ("zh", "en"):
        zh = lang == "zh"
        when = quoted_at(case, lang) + " · " + quote["currency"] + " " + fmt(quote["value"])
        if chosen["status"] == "infeasible":
            text[lang] = (f"{when} 的历史报价在现有假设下没有可用于反推的现金流路径。" if zh
                          else f"No feasible cash-flow path in the tested ranges can be used to solve the historical quote ({when}).")
            continue
        anchors = anchor_text(case, chosen["anchors"], lang, chosen["key"])
        fixed = []
        for key, value in request.get("controls", {}).items():
            if key == "cycle_years" and float(value) == 0 and case["archetype"] == "epv":
                fixed.append("从首年起就达到跨周期水平" if zh else "operations normalize in year one")
            else:
                title = VARIABLES.get(key, (key, key))[0 if zh else 1]
                fixed.append(f"{title} = {assumption(key, float(value))}")
        condition = ("（" + "，".join(fixed) + "）" if zh else " (" + ", ".join(fixed) + ")") if fixed else ""
        if chosen["status"] == "outside":
            price = quote["currency"] + " " + fmt(chosen["nearest_price"])
            text[lang] = (f"{when} 的历史报价超出所有已测试区间，最接近报价的情形{condition}为每股 {price}，对应 {anchors}。" if zh
                          else f"The historical close ({when}) lies outside all tested ranges, with {price} per share at the closest boundary{condition} and {anchors}.")
            continue
        key = chosen["key"]
        if key == "core_ebit":
            mode = {**spec["model"], **request.get("model", {})}.get("ebitMode", "y1_only")
            duration = ("只调整首年营业利润" if zh else "adjusting year-one EBIT only") if mode == "y1_only" else (
                "各年营业利润按相同金额调整" if zh else "shifting all forecast years' EBIT by the same amount")
            text[lang] = (f"以 {when} 的历史收盘价反推{condition}，{duration}时，{anchors}。" if zh
                          else f"The historical close ({when}) implies {anchors} when {duration}{condition}.")
        else:
            target = (prose_amount(case, chosen["solved_value"], lang) if key == "maint_capex"
                      else assumption(key, chosen["solved_value"]))
            name = VARIABLES[key][0 if zh else 1]
            text[lang] = (f"按 {when} 的历史收盘价反推{condition}，{name}须为 {target}，对应 {anchors}。" if zh
                          else f"The historical close ({when}) implies {name.lower()} of {target}{condition}, with {anchors}.")
    cards=[]
    for idx,row in enumerate(rows):
        key=row["key"]
        label=words(*VARIABLES[key])
        bounds=f'{assumption(key,row["low"])} – {assumption(key,row["high"])}'
        if key in ("core_ebit", "maint_capex"):
            bounds += " " + words(amount_unit(case, "zh"), amount_unit(case, "en"))
        if row["status"]=="solved":
            value=assumption(key,row["solved_value"])
            if key in ("core_ebit", "maint_capex"):
                value += " " + words(amount_unit(case,"zh"), amount_unit(case,"en"))
            detail=words("回代每股价值","Recovered price")+" "+fmt(row["recovered_price"])+" · "+words("与报价相差","Residual")+" "+fmt(row["roundtrip_error"],6,True)
        elif row["status"]=="outside":
            value=words("报价在区间之外","Quote outside the range")
            detail=words("两端对应的每股价值","Prices at the two bounds")+f' {fmt(row["low_price"])} / {fmt(row["high_price"])}'
            detail += " · "+words("最近边界减报价","Closest boundary less quote")+" "+fmt(row["boundary_gap"],2,True)
        else:
            value=words("范围内没有可用的现金流","No feasible cash flows in range");detail=""
        if row.get("anchors"):
            detail+="<br>"+words(anchor_text(case,row["anchors"],"zh",key),anchor_text(case,row["anchors"],"en",key))
        reference = snap["reference"]["anchors"]
        if row.get("anchors"):
            measure = {"capex":"ebit","fcff":"margin","epv":"margin","roe":"roe"}[case["archetype"]]
            if key == "rev_scale":
                measure = "revenue"
            elif key == "maint_capex":
                measure = "fcff"
            values = [row["anchors"][y][measure]-reference[y][measure] for y in ("y1","y5")]
            is_rate = measure in ("margin","roe")
            unit = words(" 个百分点"," percentage points") if is_rate else " "+words(amount_unit(case,"zh"),amount_unit(case,"en"))
            deltas = " / ".join(fmt(v*(100 if is_rate else 1),2,True) for v in values)
            measure_name = {"revenue": ("营收", "revenue"), "ebit": ("营业利润", "EBIT"),
                            "fcff": ("企业自由现金流", "FCFF"), "margin": ("营业利润率", "operating margin"),
                            "roe": ("净资产收益率", "ROE")}[measure]
            detail += "<br>" + words(f'Y1／Y5 {measure_name[0]}相对基准的变化',
                                     f'Y1 / Y5 change in {measure_name[1]} from base') + f" {deltas}{unit}"
        req=case["valuation"]["reverse_cases"][idx]
        overrides=" · ".join(words(*VARIABLES.get(k,(k,k)))+" "+assumption(k,float(v)) for k,v in req.get("controls",{}).items() if isinstance(v,(int,float,str)))
        fixed = f'<p class="fixed-values">{overrides}</p>' if overrides else ""
        cards.append(
            f'<article class="reverse-card"><div class="reverse-heading"><small>{label} · {bounds}</small>'
            f'<strong>{value}</strong></div><div class="reverse-facts"><p>{detail}</p>{fixed}</div></article>'
        )
    opening = quote_readthrough(case, rows) or bilingual(text)
    return opening, '<div class="reverse-grid">'+''.join(cards)+'</div>'


def reference_panel(case, snap):
    q=float(case["quote"]["value"])
    values={k:r["value"] for k,r in snap["cases"].items()}
    bear,base,bull=(values[k] for k in ("conservative","base","upside"))
    a=base*.8
    currency=escape(case["quote"]["currency"])
    cards=[]
    for scenario,label,val,valid in [
        ("base", ("第一档 · 基准值 × 80%", "Tier 1 · 80% of base"),a,base>0),
        ("conservative", ("第二档 · 保守估值", "Tier 2 · Conservative value"),bear,bear>0),
    ]:
        price_line=fmt(val) if valid else "—"
        pair = snap["cases"][scenario]["anchors"]
        settings = inputs(case, scenario=scenario)[1]
        rate = float(settings.get("wacc", settings.get("ke",0)))
        premise = words(anchor_text(case,pair,"zh"),anchor_text(case,pair,"en"))
        if rate:
            premise += " · "+ words("折现率","Discount rate")+" "+fmt(rate*100,2)+"%"
        cards.append(
            '<article class="quote-card"><h4>'+words(*label)+'</h4><b>'+price_line+' '+currency+'</b>'
            '<small>'+words("报价减参考值","Quote less reference")+' '+fmt(q-val,2,True)+'</small>'
            '<details><summary>'+words("这条价格线要求什么","Operating assumptions")+'</summary><p>'+premise+'</p></details></article>'
        )
    outcome=(("达到第二档价格条件","Meets the tier-two price condition") if bear>0 and q<=bear else
             ("达到第一档价格条件，仍须核对护城河","Meets the tier-one price condition; verify the moat") if base>0 and q<=a else ("报价尚未达到两档价格条件","The quote is above both price thresholds"))
    returns=f'{fmt((bull/q-1)*100,1,True)}% / {fmt((bear/q-1)*100,1,True)}%'
    odds=(fmt((bull-q)/(q-bear))+"×" if bear<q<bull else words("两端在报价同侧，不计算盈亏比","Both outcomes are on one side of the quote"))
    return ('<div class="reference-cards">'+''.join(cards)+'</div><p class="details-body">'+words(*outcome)+' · '+words("基准折价","Discount to base")+' '+discount(base,q)+'</p><p>'+words("顺利／保守情景相对报价的回报","Upside / conservative return from the quote")+' '+returns+' · '+words("潜在收益／潜在损失","Potential gain / potential loss")+' '+odds+'</p>')


def render_study(case, template, style, script, fill, *, extra="", csp=None):
    from build import browser_json, CSP
    sources=sources_of(case); spec=case["valuation"]; quote=case["quote"]; snap=snapshot(case)
    cards=lambda rows:card_grid(rows,sources)
    hero,reverse=reverse_display(case,snap)
    def reference(ref):
        return f'<a class="source-ref" href="#source-{escape(ref)}">{bilingual(sources[ref]["title"])}</a>'
    revision = ""
    if note := case.get("revision"):
        revision = ('<details class="disclosure revision"><summary>' + escape(note["date"]) + ' · '
                    + words("这次改了什么", "Revision note") + '</summary><p>' + bilingual(note["body"])
                    + ' ' + reference(note["source"]) + '</p></details>')
    refs=[quote['source']]+[k for k in spec.get('sources',[]) if k!=quote['source']]
    reverse += '<details class="disclosure"><summary>'+words("核对报价和模型依据","Quote and model sources")+'</summary><p>'
    reverse += ' · '.join(reference(k) for k in dict.fromkeys(refs))+'</p></details>'
    source_list="".join(f'<li id="source-{escape(key)}"><a href="{escape(row["url"],quote=True)}">{bilingual(row["title"])}</a><p>{bilingual(row.get("note",row.get("body","")))}</p></li>' for key,row in sources.items())
    meta=[(("研究日期（香港）","Study date (Hong Kong)"),escape(case["research_date"])),(("财务期间","Financial period"),bilingual(case["period"])),(("历史报价","Historical quote"),words(quoted_at(case,"zh"),quoted_at(case,"en")))]
    meta_html="".join('<div><dt>'+words(*label)+'</dt><dd>'+v+'</dd></div>' for label,v in meta)
    switch=''.join(f'<button type="button" data-view="{i}" aria-pressed="false">{bilingual(v["title"])}</button>' for i,v in enumerate(spec["views"]))
    fields = []
    for item in spec["controls"]:
        key = escape(item["key"])
        raw = float(spec["reference_controls"][key])
        scale = 100 if item["unit"] == "%" else 1
        low, high, step = (float(item[k]) * scale for k in ("min", "max", "step"))
        unit_text = item["unit"]
        units = {"CNY bn": ("十亿元人民币", "CNY bn"), "USD bn": ("十亿美元", "USD bn"), "years": ("年", "years")}
        unit = words(*units[unit_text]) if isinstance(unit_text, str) and unit_text in units else bilingual(unit_text)
        label = f'<span id="label-{key}">{bilingual(item["label"])} · {unit}</span>'
        bounds = f'min="{low:.15g}" max="{high:.15g}" value="{raw*scale:.15g}"'
        fields.append(
            f'<div class="control-pair">{label}<input aria-labelledby="label-{key}" type="range" '
            f'data-slider="{key}" step="{step:.15g}" {bounds}><input aria-labelledby="label-{key}" '
            f'type="number" step="any" required data-control="{key}" data-scale="{scale}" {bounds}></div>'
        )
    comparison = []
    for view in spec["views"]:
        estimates = sorted(float(calculate(case, *inputs(case, ep["controls"], ep.get("scenario","base")))["value"])
                           for ep in view["endpoints"])
        lo, hi = estimates[0], estimates[-1]
        comparison.append(f'<tr><th>{bilingual(view["title"])}</th><td>{fmt(lo)}  –  {fmt(hi)}</td>'
                          f'<td>{discount(lo,float(quote["value"]))} / {discount(hi,float(quote["value"]))}</td></tr>')
    compare_table = ('<div class="scroll-table"><table><thead><tr><th>'+words("投资人视角","Investor view")+'</th><th>'
                     +words("每股价值","Per-share value")+'</th><th>'+words("低值端／高值端折价","Discount at low / high end")
                     +'</th></tr></thead><tbody>'+''.join(comparison)+'</tbody></table></div>')
    spread=snap["attribution"]
    attribution='<div class="scroll-table"><table><caption>'+words("从保守到顺利，按表中顺序逐项替换","Conservative to upside, changing one group at a time")+'</caption><tbody>'+''.join(f'<tr><th>{words(*FACTORS[r["key"]])}</th><td>{fmt(r["amount"],2,True)}</td></tr>' for r in spread["factors"])+f'<tr><th>{words("合计 · 每股","Total per share")}</th><td>{fmt(spread["spread"],2,True)}</td></tr></tbody></table></div>'
    additional = [r for r in case.get("analysis", []) if r not in spec["debate"]]
    supplement = ('<details class="disclosure"><summary>'+words("经营证据与估算口径","Operating evidence and assumptions")
                  +'</summary>'+cards(additional)+'</details>') if additional else ""
    evaluations=snap["cases"]
    overview='<div class="scroll-table"><table><tbody>'
    for key,labels in (("conservative",("保守","Conservative")),("base",("基准","Base")),("upside",("顺利","Upside"))):
        v=evaluations[key]['value'];overview+=f'<tr><th>{words(*labels)}</th><td>{fmt(v)}</td><td>{discount(v,float(quote["value"]))}</td></tr>'
    overview+='</tbody></table></div>'
    method_tabs=''.join(f'<button type="button" data-method="{key}" aria-pressed="{str(key=="dcf").lower()}">{label}</button>' for key,label in METHODS.items())
    security_unit = words("每份 ADS","per ADS") if case["symbol"] == "PDD" else words("每股","per share")
    unit_info=escape(case["symbol"])+' · '+escape(quote["currency"])+' '+security_unit+' · '+words(quoted_at(case,"zh"),quoted_at(case,"en"))+' · '+words('模型金额','Model amounts')+' '+words(amount_unit(case,'zh'),amount_unit(case,'en'))
    kind=case["archetype"]
    names={"fcff":("稳态现金流","Operating cash flow"),"capex":("主业与重投入","Capital-intensive growth"),"epv":("跨周期盈利","Through-cycle earnings"),"roe":("金融资产负债表","Financial balance sheet")}
    mixed=case.get("mixed") or case.get("hybrid") or case.get("sotp") or spec.get("hybrid")
    badge=words('经济原型','Economic archetype')+' · '+words(*names[kind])+f' · {kind}'+(' / SOTP' if mixed else '')
    return fill(template,{"TITLE":escape(case["name"]["zh"])+" · AI 伯克希尔","CSP":csp or CSP,"STYLE":style,"SYMBOL":escape(case['symbol']),"CASE_NAME":bilingual(case['name']),"META":meta_html,
        "PIN_NAME":bilingual(case['name']),"PIN_QUOTE":escape(quote["currency"])+" "+fmt(quote["value"]),
        "PIN_TEXT":bilingual(case["summary"])+" "+hero,"VIEW_COMPARISON":compare_table,"CONCLUSION":bilingual(case["summary"]),"HERO_REVERSE":hero,
        "BUSINESS_GRID":cards(case["business"]+case["evidence"]), "TRADEOFF":'<strong>'+badge+'</strong>'+bilingual(case['tradeoff']),
        "FIXED_NOTE":bilingual(spec['fixed_note']),"REVERSE":reverse,"VIEW_BUTTONS":switch,"CONTROLS":''.join(fields),"DEBATE":cards(spec['debate'])+attribution+supplement,
        "METHOD_UNIT":unit_info,"METHOD_TABS":method_tabs,"DEFAULT_METHOD":overview,"WARNINGS":'<noscript>'+words("启用 JavaScript 查看试算明细与模型提示。","Enable JavaScript for model details and warnings.")+'</noscript>',
        "SAFETY":reference_panel(case,snap),"RULER":overview,"RISK":'<p>'+bilingual(case['risk'])+'</p>',"MONITOR":cards(case["monitor"]),"REDLINE":'<p>'+bilingual(case['redline'])+'</p>',
        "REVISION":revision,"SOURCES":source_list,"DATA":browser_json({"case":case,"snapshot":snap}),"ENGINE":browser_engine(),"SCRIPT":script,"EXTRA":extra})
