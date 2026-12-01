"""Point-in-time, public-source Mastercard group valuation for the showcase."""

from decimal import Decimal as D, localcontext
import json


AS_OF = "2026-11-10"
QUOTE = {
    "value": "655.81",
    "currency": "USD",
    "symbol": "NYSE:MA",
    "timestamp": "2026-11-09T16:00:00-05:00",
    "source": "ma_quote",
    "cross_check": "ma_quote_check",
}
SOURCES = {
    "ma_10k": {
        "url": "https://www.sec.gov/Archives/edgar/data/1141391/000114139126000013/ma-20251231.htm",
        "label": {"zh": "万事达卡 2025 年 Form 10-K", "en": "Mastercard 2025 Form 10-K"},
        "location": "Item 8, consolidated statements of operations and cash flows; Note 3, net revenue",
    },
    "ma_10q": {
        "url": "https://www.sec.gov/Archives/edgar/data/1141391/000114139126000124/ma-20260930.htm",
        "label": {"zh": "万事达卡 2026 年第三季度 Form 10-Q", "en": "Mastercard Q3 2026 Form 10-Q"},
        "location": "Cover, consolidated statements, Notes 3, 5, 7, 8, 9 and 17",
    },
    "ma_quote": {
        "url": "https://chartexchange.com/symbol/nyse-ma/historical/",
        "label": {"zh": "ChartExchange 2026-11-09 收盘行情", "en": "ChartExchange November 9, 2026 close"},
        "location": "NYSE:MA, Historical Prices, November 9, 2026, Close (not adjusted close)",
    },
    "ma_quote_check": {
        "url": "https://www.schwab.wallst.com/ser/perfMonitor/public/dmFetch.asp?doctag=SERP_C_1261_20261111&feed=7276&pageID=C#page=4",
        "label": {"zh": "嘉信理财 11 月 9 日行情交叉核对", "en": "Schwab November 9 close cross-check"},
        "location": "Schwab Equity Ratings performance report, period ended November 9, 2026, Mastercard Cl A end price",
    },
}

# FY2025, first nine months 2025, first nine months 2026. USD millions.
FLOWS = {
    "revenue": (32791, 23985, 27482),
    "network_revenue": (19476, 14556, 16148),
    "services_revenue": (13315, 9429, 11334),
    "ebit": (18897, 13987, 16356),
    "pretax_income": (18578, 13702, 16039),
    "tax_expense": (3610, 2794, 3141),
    "net_income": (14968, 10908, 12898),
    "interest_income": (325, 239, 257),
    "interest_expense": (722, 563, 653),
    "ocf": (17648, 12646, 11859),
    "da": (1143, 846, 934),
    "sbc": (597, 485, 525),
    "ppe": (489, 377, 667),
    "software": (726, 548, 474),
}

# September 30, 2026 balance sheet/notes except actual shares on October 26.
BALANCES = {
    "cash": D("10147"),
    "investments": D("317"),
    "restricted_cash": D("564"),
    "customer_deposits": D("2231"),
    "short_debt": D("1749"),
    "long_debt": D("22189"),
    "book_minority": D("-13"),
    "receivables": D("5258"),
    "payables": D("1083"),
    "incentive_assets_current": D("2716"),
    "incentive_assets_noncurrent": D("8908"),
    "incentive_liabilities_current": D("10333"),
    "incentive_liabilities_noncurrent": D("2550"),
    "class_a_shares": D("864.657109"),
    "class_b_shares": D("6.519005"),
}
FILING_PERIOD = "2026-09-30"
SHARE_DATE = "2026-10-26"

ASSUMPTIONS = {
    "bear": {
        "y1_growth": "0.07",
        "y5_growth": "0.05",
        "y10_growth": "0.03",
        "y1_opm": "0.55",
        "y10_opm": "0.53",
        "tax": "0.20",
        "wacc": "0.10",
        "terminal_growth": "0.025",
        "terminal_roic": "0.18",
        "da_rate": "0.034",
        "capex_rate": "0.044",
        "nwc_rate": "0.08",
    },
    "base": {
        "y1_growth": "0.11",
        "y5_growth": "0.07",
        "y10_growth": "0.04",
        "y1_opm": "0.585",
        "y10_opm": "0.585",
        "tax": "0.20",
        "wacc": "0.09",
        "terminal_growth": "0.03",
        "terminal_roic": "0.25",
        "da_rate": "0.034",
        "capex_rate": "0.04",
        "nwc_rate": "0.08",
    },
    "bull": {
        "y1_growth": "0.14",
        "y5_growth": "0.10",
        "y10_growth": "0.045",
        "y1_opm": "0.60",
        "y10_opm": "0.62",
        "tax": "0.20",
        "wacc": "0.085",
        "terminal_growth": "0.0325",
        "terminal_roic": "0.35",
        "da_rate": "0.034",
        "capex_rate": "0.042",
        "nwc_rate": "0.08",
    },
}

POLICIES = {
    "baseline": {
        "zh": "滚动十二个月＝2025 年全年＋2026 年前三季度−2025 年前三季度。营业利润从 GAAP 合并报表取值，保留股份支付及诉讼费用。预测以这一年化流水为起点，按整数年折现，不做零碎期调整。",
        "en": "LTM = FY2025 + 9M2026 − 9M2025. Start from reported GAAP operating income, with stock compensation and litigation expenses included. Cash flows use full annual periods without a stub adjustment.",
    },
    "cash_proxy": {
        "zh": "历史现金核对用经营现金流减固定资产购置和资本化软件，再扣股份支付，体现它对股东的经济成本。这个观察值用于对照，不直接作为企业自由现金流。",
        "en": "The cash cross-check subtracts PP&E purchases, capitalized software and stock compensation from operating cash flow. It is a historical cash proxy for comparison with modeled unlevered cash flow.",
    },
    "operating_working_capital": {
        "zh": "经营营运资金代理值用应收款加短期与长期客户激励资产，减应付款及短期与长期客户激励负债。客户结算余额及税款不纳入代理值。预测取营收约 8%，逐年仅扣其增量。",
        "en": "Working capital uses receivables plus current and long-term incentive assets less payables and current and long-term incentive liabilities. Settlement balances and tax items are outside the proxy. The forecast charges only the annual change, with the balance at about 8% of revenue.",
    },
    "capital_bridge": {
        "zh": "用非受限现金和可出售债务证券减 2% 滚动收入运营储备，再扣债务账面额。受限现金、客户保证金和战略股权投资未纳入。少数权益账面为负 1,300 万美元，按不重大估计为零。用 10 月 26 日 A、B 股实际流通总数。",
        "en": "Use unrestricted cash and available-for-sale debt securities, less an assumed operating reserve of 2% of LTM revenue and book debt. Restricted cash, customer deposits and strategic equity investments are excluded. Negative $13m book minority interest is treated as immaterial and valued at zero. Shares are the actual Class A and B shares outstanding on October 26.",
    },
    "terminal": {
        "zh": "终值现金流取第十年自由现金流按永续增速延伸值，与第十一年税后经营利润扣除永续再投资后的较低值。永续再投资率＝永续增速÷稳态投入资本回报率。",
        "en": "Terminal cash flow is the lower of year-ten FCFF grown at the perpetual rate and year-eleven NOPAT after sustainable reinvestment. The reinvestment rate is perpetual growth divided by terminal ROIC.",
    },
    "reverse": {
        "zh": "分别反解首年与第五年营收增速锚点。每次只移动一个锚点，相邻年度线性过渡。折现率、稳态增长率、回报率、资本桥和其余经营参数均固定为基准情景。",
        "en": "Solve the year-one and year-five revenue growth anchors independently. Neighboring years interpolate from the changed anchor. Discount rate, perpetual growth, terminal ROIC, the capital bridge and remaining operating assumptions stay at base case.",
    },
    "assumptions": {
        "zh": "最近九个月收入同比增长 15%（按汇率中性 13%），集团 GAAP 营业利润率约 59.5%。基准假定增速降至首年 11%、第五年 7%，利润率稳定在 58.5%。保守情景反映费率、激励及客户迁移压力，顺利情景反映网络活跃度和服务带动高增长。回报要求与永续增长为情景设定。",
        "en": "Nine-month revenue rose 15% as reported and 13% currency-neutral, with a group GAAP margin near 59.5%. Base growth fades to 11% in year one and 7% in year five at a stable 58.5% margin. The bear case reflects fee, incentive and migration pressure. The bull case reflects stronger network activity and services growth. Return requirements and perpetual growth are model assumptions.",
    },
    "unmodeled": {
        "zh": "按集团经营现金流估值，固定股数，未把未来回购或新增并购计入预测。业务收入拆分依据公开附注，单独服务利润率仍缺披露。",
        "en": "This group cash-flow model holds the share count constant and leaves future buybacks and acquisitions outside the forecast. Public filings break out revenue categories. Standalone services operating margin is unavailable.",
    },
}


def model_baseline():
    values = {key: D(annual + latest - prior) for key, (annual, prior, latest) in FLOWS.items()}
    values.update(BALANCES)
    values["capex"] = values["ppe"] + values["software"]
    values["cash_proxy"] = values["ocf"] - values["capex"] - values["sbc"]
    values["debt"] = values["short_debt"] + values["long_debt"]
    values["shares"] = values["class_a_shares"] + values["class_b_shares"]
    values["minority"] = D(0)
    values["operating_reserve"] = values["revenue"] * D("0.02")
    values["net_cash"] = (
        values["cash"] + values["investments"] - values["operating_reserve"]
        - values["debt"] - values["minority"]
    )
    values["net_interest"] = values["interest_expense"] - values["interest_income"]
    values["nwc"] = (
        values["receivables"] + values["incentive_assets_current"] + values["incentive_assets_noncurrent"]
        - values["payables"] - values["incentive_liabilities_current"] - values["incentive_liabilities_noncurrent"]
    )
    values["opm"] = values["ebit"] / values["revenue"]
    values["nwc_to_revenue"] = values["nwc"] / values["revenue"]
    values["effective_tax"] = values["tax_expense"] / values["pretax_income"]
    return values


def _interpolate(start, end, elapsed, interval):
    return start + (end - start) * elapsed / interval


def run_dcf(baseline, assumptions):
    """Return ten year-end cash flows and the complete equity bridge."""
    values = {key: D(value) for key, value in assumptions.items()}
    rate = values["wacc"]
    growth = values["terminal_growth"]
    roic = values["terminal_roic"]
    if growth < 0 or rate <= growth or roic <= growth:
        raise ValueError("Terminal growth must be nonnegative and below WACC and terminal ROIC.")

    revenue = D(baseline["revenue"])
    prev_nwc = D(baseline["nwc"])
    annual = []
    for year in range(1, 11):
        if year <= 5:
            revenue_growth = _interpolate(values["y1_growth"], values["y5_growth"], year - 1, 4)
        else:
            revenue_growth = _interpolate(values["y5_growth"], values["y10_growth"], year - 5, 5)
        opm = _interpolate(values["y1_opm"], values["y10_opm"], year - 1, 9)
        revenue *= 1 + revenue_growth
        nwc = revenue * values["nwc_rate"]
        ebit = revenue * opm
        nopat = ebit * (1 - values["tax"])
        da = revenue * values["da_rate"]
        capex = revenue * values["capex_rate"]
        investment = nwc - prev_nwc
        fcff = nopat + da - capex - investment
        annual.append({
            "year": year,
            "revenue_growth": revenue_growth,
            "revenue": revenue,
            "opm": opm,
            "ebit": ebit,
            "nopat": nopat,
            "da": da,
            "capex": capex,
            "delta_nwc": investment,
            "fcff": fcff,
            "pv_fcff": fcff / (1 + rate) ** year,
        })
        prev_nwc = nwc
    last = annual[-1]
    terminal_uncapped = last["fcff"] * (1 + growth)
    terminal_cap = last["nopat"] * (1 + growth) * (1 - growth / roic)
    terminal_fcff = min(terminal_uncapped, terminal_cap)
    terminal_value = terminal_fcff / (rate - growth)
    pv_terminal = terminal_value / (1 + rate) ** 10
    pv_fcff = sum(year["pv_fcff"] for year in annual)
    enterprise_value = pv_fcff + pv_terminal
    equity_value = enterprise_value + D(baseline["net_cash"])
    return {
        "assumptions": values,
        "years": annual,
        "enterprise_value": enterprise_value,
        "pv_fcff": pv_fcff,
        "pv_terminal": pv_terminal,
        "terminal_fcff": terminal_fcff,
        "terminal_uncapped": terminal_uncapped,
        "terminal_cap": terminal_cap,
        "terminal_value": terminal_value,
        "terminal_share": pv_terminal / enterprise_value,
        "net_cash": D(baseline["net_cash"]),
        "equity_value": equity_value,
        "per_share": equity_value / D(baseline["shares"]),
    }


MIN_GROWTH = D("-0.20")
MAX_GROWTH = D("0.60")


def solve_growth(baseline, assumptions, price, anchor):
    """Solve one annual revenue-growth anchor without moving other entries."""
    if anchor not in {"y1_growth", "y5_growth"}:
        raise ValueError("An independent Y1 or Y5 anchor is required.")
    price = D(price)
    if not price.is_finite() or price <= 0:
        raise ValueError("The reference price must be positive and finite.")

    def evaluate(growth):
        return run_dcf(baseline, {**assumptions, anchor: growth})["per_share"]

    low, high = MIN_GROWTH, MAX_GROWTH
    if not evaluate(low) <= price <= evaluate(high):
        return None
    for _ in range(120):
        mid = (low + high) / 2
        if evaluate(mid) < price:
            low = mid
        else:
            high = mid
    growth = (low + high) / 2
    return {"growth": growth, "reprice": evaluate(growth)}


def _financials(baseline):
    fields = {
        "revenue": ("净收入", "Net revenue"),
        "network_revenue": ("支付网络净收入", "Payment network net revenue"),
        "services_revenue": ("增值服务净收入", "Value-added services net revenue"),
        "ebit": ("GAAP 营业利润", "GAAP operating income"),
        "ocf": ("经营现金流", "Operating cash flow"),
        "da": ("折旧与摊销", "Depreciation and amortization"),
        "ppe": ("固定资产购置", "PP&E purchases"),
        "software": ("资本化软件", "Capitalized software"),
        "capex": ("资本开支（含资本化软件）", "Capex including capitalized software"),
        "sbc": ("股份支付", "Stock-based compensation"),
        "cash_proxy": ("历史现金指标（已扣股份支付）", "Historical cash proxy after stock compensation"),
        "net_interest": ("净利息支出", "Net interest expense"),
        "receivables": ("应收款", "Accounts receivable"),
        "payables": ("应付款", "Accounts payable"),
        "incentive_assets_current": ("短期客户激励资产", "Current incentive assets"),
        "incentive_assets_noncurrent": ("长期客户激励资产", "Long-term incentive assets"),
        "incentive_liabilities_current": ("短期客户激励负债", "Current incentive liabilities"),
        "incentive_liabilities_noncurrent": ("长期客户激励负债", "Long-term incentive liabilities"),
        "nwc": ("经营营运资金代理值", "Operating working capital proxy"),
        "cash": ("非受限现金及现金等价物", "Unrestricted cash and equivalents"),
        "investments": ("可出售债务证券", "Available-for-sale debt securities"),
        "restricted_cash": ("受限现金（未加入权益桥）", "Restricted cash excluded from equity bridge"),
        "customer_deposits": ("受限客户保证金（未加入权益桥）", "Restricted customer deposits excluded from equity bridge"),
        "operating_reserve": ("运营现金储备（模型假设）", "Operating cash reserve (assumed)"),
        "short_debt": ("短期债务", "Short-term debt"),
        "long_debt": ("长期债务", "Long-term debt"),
        "book_minority": ("非控股权益账面额", "Book value of minority interests"),
        "net_cash": ("资本桥净调整", "Net equity bridge adjustment"),
        "shares": ("实际流通 A+B 股（百万股）", "Class A+B common outstanding (millions)"),
    }
    financials = []
    for key, (zh, en) in fields.items():
        sources = ["ma_10q"]
        if key in FLOWS or key in {"capex", "cash_proxy", "net_interest", "operating_reserve"}:
            period = "LTM 2026-09-30"
            sources += ["ma_10k"]
        else:
            period = SHARE_DATE if key == "shares" else FILING_PERIOD
        item = {
            "id": key,
            "label": {"zh": zh, "en": en},
            "value": baseline[key],
            "source": sources[0],
            "sources": sources,
            "period": period,
        }
        if key in FLOWS:
            item["period_inputs"] = dict(zip(("FY2025", "9M2025", "9M2026"), FLOWS[key]))
        financials.append(item)
    return financials


def _decimal_strings(value):
    if isinstance(value, D):
        return format(value, "f")
    if isinstance(value, dict):
        return {key: _decimal_strings(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_decimal_strings(item) for item in value]
    return value


def build_valuation():
    """Build the deterministic JSON data for both language views."""
    with localcontext() as ctx:
        ctx.prec = 42
        baseline = model_baseline()
        scenarios = {name: run_dcf(baseline, inputs) for name, inputs in ASSUMPTIONS.items()}
        rates = [D("0.08"), D("0.085"), D("0.09"), D("0.095"), D("0.10")]
        terminal_growths = [D("0.02"), D("0.025"), D("0.03"), D("0.035"), D("0.04")]
        base = ASSUMPTIONS["base"]
        quote = D(QUOTE["value"])
        reverse = {
            "sample_price": quote,
            "sample_is_market_quote": True,
            "min_growth": MIN_GROWTH,
            "max_growth": MAX_GROWTH,
        }
        for anchor in ("y1_growth", "y5_growth"):
            solved = solve_growth(baseline, base, quote, anchor)
            reverse[anchor] = None if solved is None else solved["growth"]
            reverse[anchor + "_reprice"] = None if solved is None else solved["reprice"]
        return _decimal_strings({
            "as_of": AS_OF,
            "currency": "USD",
            "unit": "USD millions except per share; millions of shares",
            "basis": "Public-source incremental rebuild of 2026-11-10 research snapshot",
            "quote": QUOTE,
            "sources": SOURCES,
            "financials": _financials(baseline),
            "policies": POLICIES,
            "baseline": baseline,
            "scenarios": scenarios,
            "entry_lines": {
                "first_tier": scenarios["base"]["per_share"] * D("0.8"),
                "second_tier": scenarios["bear"]["per_share"],
            },
            "reverse": reverse,
            "matrix": {
                "waccs": rates,
                "terminal_growths": terminal_growths,
                "per_share": [[
                    run_dcf(baseline, {**base, "wacc": rate, "terminal_growth": growth})["per_share"]
                    for growth in terminal_growths
                ] for rate in rates],
            },
            "controls": {
                "y1_growth": ("-0.20", "0.60", "0.001"),
                "y5_growth": ("-0.20", "0.60", "0.001"),
                "y10_growth": ("-0.10", "0.25", "0.001"),
                "y1_opm": ("0.20", "0.80", "0.001"),
                "y10_opm": ("0.20", "0.80", "0.001"),
                "tax": ("0.10", "0.40", "0.001"),
                "da_rate": ("0.00", "0.10", "0.001"),
                "capex_rate": ("0.00", "0.15", "0.001"),
                "nwc_rate": ("0.00", "0.30", "0.001"),
                "wacc": ("0.055", "0.18", "0.0005"),
                "terminal_growth": ("0.00", "0.05", "0.0005"),
                "terminal_roic": ("0.06", "0.70", "0.001"),
            },
        })


if __name__ == "__main__":
    print(json.dumps(build_valuation(), ensure_ascii=False, indent=2))
