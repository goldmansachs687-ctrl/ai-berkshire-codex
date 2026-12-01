"""Supplement the public Mastercard DCF with independent valuation cross-checks."""

from decimal import Decimal, localcontext


D = Decimal
ONE = D("1")
ZERO = D("0")
VISA_FILING = "https://www.sec.gov/Archives/edgar/data/1403161/000140316126000134/v-20260930.htm"
VISA_QUOTE = "https://chartexchange.com/symbol/nyse-v/historical/"
VISA_GUIDANCE = "https://s1.q4cdn.com/050606653/files/content_files/4Q26-Earnings-Deck_vFINAL.pdf#page=22"


def _decimal(value, label):
    value = D(str(value))
    if not value.is_finite():
        raise ValueError(f"{label} must be finite")
    return value


def _positive(value, label):
    value = _decimal(value, label)
    if value <= 0:
        raise ValueError(f"{label} must be positive")
    return value


def _margin(value, label):
    value = _decimal(value, label)
    if not ZERO < value < ONE:
        raise ValueError(f"{label} must be between zero and one")
    return value


def _json_values(value):
    if isinstance(value, D):
        return format(value, "f")
    if isinstance(value, dict):
        return {key: _json_values(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_values(item) for item in value]
    return value


def _visa_peer():
    """Use Visa disclosure and date-matched market data, with stated assumptions."""
    quote = D("422.16")
    revenue = D("45903")
    operating_expenses = D("17793")
    da = D("1403")
    capex = D("1671")
    gaap_eps = D("12.32")
    share_count = D("1867")
    cash = D("12938")
    investments = D("1239")
    debt = D("22071")
    operating_reserve_rate = D(".02")
    market_cap = quote * share_count
    operating_reserve = revenue * operating_reserve_rate
    market_ev = market_cap + debt - cash - investments + operating_reserve

    revenue_growth = D(".11")
    opex_growth = D("-.05")
    eps_growth = D(".21")
    tax = D(".20")
    nwc_rate = D(".08")
    sales_growth_factor = ONE + revenue_growth
    y1_revenue = revenue * sales_growth_factor
    y1_ebit = y1_revenue - operating_expenses * (ONE + opex_growth)
    y1_da = da * sales_growth_factor
    y1_capex = capex * sales_growth_factor
    y1_delta_nwc = (y1_revenue - revenue) * nwc_rate
    y1_fcff = y1_ebit * (ONE - tax) + y1_da - y1_capex - y1_delta_nwc
    y1_eps = gaap_eps * (ONE + eps_growth)
    return {
        "symbol": "V",
        "quote_date": "2026-11-09",
        "quote": quote,
        "filing_url": VISA_FILING,
        "quote_url": VISA_QUOTE,
        "guidance_url": VISA_GUIDANCE,
        "reported": {
            "period_end": "2026-09-30", "revenue": revenue,
            "operating_expenses": operating_expenses, "da": da, "capex": capex,
            "gaap_eps": gaap_eps, "shares_as_converted": share_count,
            "cash": cash, "investments": investments, "debt": debt,
        },
        "assumptions": {
            "revenue_growth": revenue_growth, "opex_growth": opex_growth,
            "gaap_eps_growth": eps_growth, "tax": tax, "nwc_rate": nwc_rate,
            "operating_reserve_rate": operating_reserve_rate,
        },
        "market_cap": market_cap,
        "market_ev": market_ev,
        "operating_reserve": operating_reserve,
        "y1_revenue": y1_revenue,
        "y1_ebit": y1_ebit,
        "y1_da": y1_da,
        "y1_capex": y1_capex,
        "y1_delta_nwc": y1_delta_nwc,
        "y1_fcff": y1_fcff,
        "y1_eps": y1_eps,
        "ev_ebit": market_ev / y1_ebit,
        "ev_fcff": market_ev / y1_fcff,
        "pe": quote / y1_eps,
        "interpretation": {
            "zh": (
                "Visa 同日采用美东未复权收盘，资本桥和折算 A 类股数截至 2026-09-30。"
                "根据 Visa 10 月 27 日的 GAAP 定性指引，本案假设 FY2027 营收 +11%、费用 −5%、稀释 EPS +21%。"
                "折旧及资本开支随营收增长，增量营运资金按增量营收的 8%，正常税率 20%。"
                "这是本案对公司指引的量化，倍数受一次性费用、财年与业务组合影响。"
            ),
            "en": (
                "Visa uses the same unadjusted NYSE close date, with September 30, 2026 "
                "cash, debt and Class A-equivalent shares. We interpret its qualitative "
                "October 27 GAAP guidance as FY2027 revenue +11%, expenses −5%, and diluted EPS +21%. "
                "D&A and capital spending scale with revenue. Incremental working capital is 8% of "
                "added sales and the normalized tax rate is 20%. One-time charges, fiscal years and "
                "business mix limit comparison."
            ),
        },
    }


def build_other_methods(
    valuation, *, service_margin=D(".50"), network_multiple=D("20"),
    service_multiple=D("24"), discount_rate=None, maintenance_capex=None,
    ev_ebit_multiple=D("23"), ev_fcff_multiple=D("30"), pe_multiple=D("28"),
    y1_net_interest=None,
):
    """Return exact-decimal reference results for EPV, conditional SOTP and forward ratios."""
    with localcontext() as context:
        context.prec = 36
        history = valuation["baseline"]
        core = valuation["scenarios"]["base"]
        year = core["years"][0]
        tax = _margin(core["assumptions"]["tax"], "tax")
        quote = _positive(valuation["quote"]["value"], "quote")
        shares = _positive(history["shares"], "shares")
        bridge = _decimal(history["net_cash"], "capital bridge")

        wacc = _margin(core["assumptions"]["wacc"] if discount_rate is None else discount_rate,
                       "discount rate")
        ebit = _positive(history["ebit"], "latest twelve-month operating income")
        da = _decimal(history["da"], "depreciation and amortization")
        capex = _decimal(history["capex"] if maintenance_capex is None else maintenance_capex,
                         "maintenance capex")
        if capex < ZERO:
            raise ValueError("maintenance capex cannot be negative")
        no_growth_nopat = ebit * (ONE - tax)
        no_growth_cash = no_growth_nopat + da - capex
        epv_enterprise = no_growth_cash / wacc
        epv = {
            "per_share": (epv_enterprise + bridge) / shares,
            "enterprise_value": epv_enterprise,
            "normalized_ebit": ebit,
            "nopat": no_growth_nopat,
            "normalized_cash": no_growth_cash,
            "tax": tax,
            "discount_rate": wacc,
            "da": da,
            "maintenance_capex": capex,
            "bridge": bridge,
            "controls": {"discount_rate": wacc, "maintenance_capex": capex},
            "interpretation": {
                "zh": (
                    "以过去十二个月 GAAP 营业利润为无增长起点，保留租赁及股权激励费用。"
                    "加回折旧摊销，再扣维持性资本开支代理；默认按同期全部设备与资本化软件现金支出。"
                    "无增长时增量营运资金取零。税后经营现金除以折现率，加资本桥，再除股数。"
                ),
                "en": (
                    "Start from trailing GAAP operating income, retaining operating lease and stock-based "
                    "compensation expense. Add D&A and subtract maintenance capex, proxied by all trailing "
                    "cash capex for property, equipment and capitalized software. Use zero incremental "
                    "working capital at zero growth. Capitalize the operating cash flow, apply the equity "
                    "bridge and divide by the share count."
                ),
            },
        }

        group_revenue = _positive(year["revenue"], "year-one group revenue")
        group_ebit = _positive(year["ebit"], "year-one group EBIT")
        group_fcff = _positive(year["fcff"], "year-one group FCFF")
        service_share = _margin(D(history["services_revenue"]) / D(history["revenue"]),
                                "historical service revenue share")
        service_margin = _margin(service_margin, "allocated service margin")
        network_multiple = _positive(network_multiple, "network multiple")
        service_multiple = _positive(service_multiple, "service multiple")
        service_revenue = group_revenue * service_share
        service_ebit = service_revenue * service_margin
        network_revenue = group_revenue - service_revenue
        network_ebit = group_ebit - service_ebit
        network_margin = _margin(network_ebit / network_revenue, "implied network margin")
        network_ev = network_ebit * network_multiple
        service_ev = service_ebit * service_multiple
        sotp_enterprise = network_ev + service_ev
        sotp = {
            "per_share": (sotp_enterprise + bridge) / shares,
            "enterprise_value": sotp_enterprise,
            "network": {"revenue": network_revenue, "ebit": network_ebit, "margin": network_margin,
                        "multiple": network_multiple, "ev": network_ev},
            "services": {"revenue": service_revenue, "ebit": service_ebit, "margin": service_margin,
                         "multiple": service_multiple, "ev": service_ev},
            "group_ebit": group_ebit,
            "bridge": bridge,
            "services_revenue_share": service_share,
            "controls": {"service_margin": service_margin, "network_multiple": network_multiple,
                         "service_multiple": service_multiple},
            "interpretation": {
                "zh": (
                    "两类收入沿用滚动十二个月占比，首年收入与营业利润来自同一集团 DCF。"
                    "给定服务利润率后，以集团营业利润减去服务利润求网络利润。"
                    "两项倍数为可调假设，股权桥只加一次。万事达卡披露一个经营分部，"
                    "服务与支付网络均缺可独立校验的利润率。"
                ),
                "en": (
                    "Scale both revenue categories in line with their trailing mix and reconcile to the "
                    "year-one DCF. Allocate services EBIT using the chosen margin, assigning the remainder "
                    "to network EBIT. Each multiple is a model input and the equity bridge is applied once. "
                    "Mastercard reports one operating segment, with no standalone margins for either revenue category."
                ),
            },
        }

        interest = _decimal(history["net_interest"] if y1_net_interest is None else y1_net_interest,
                            "year-one net interest")
        forecast_income = _positive((group_ebit - interest) * (ONE - tax), "year-one modeled net income")
        forecast_eps = forecast_income / shares
        market_cap = quote * shares
        market_ev = market_cap - bridge
        multiples = {
            "ev_ebit": _positive(ev_ebit_multiple, "EV/EBIT multiple"),
            "ev_fcff": _positive(ev_fcff_multiple, "EV/FCFF multiple"),
            "pe": _positive(pe_multiple, "P/E multiple"),
        }
        multiple_ranges = {
            "ev_ebit": (D("20"), D("26")),
            "ev_fcff": (D("25"), D("35")),
            "pe": (D("24"), D("32")),
        }

        def value_at(metric, multiple):
            if metric == "pe":
                return forecast_eps * multiple
            driver = group_ebit if metric == "ev_ebit" else group_fcff
            return (driver * multiple + bridge) / shares

        forward = {
            "market_ev": market_ev, "market_cap": market_cap,
            "y1_ebit": group_ebit, "y1_fcff": group_fcff, "y1_eps": forecast_eps,
            "y1_net_income": forecast_income, "y1_net_interest": interest,
            "ev_ebit": market_ev / group_ebit,
            "ev_fcff": market_ev / group_fcff,
            "pe": quote / forecast_eps,
            "controls": {f"{metric}_multiple": value for metric, value in multiples.items()}
                        | {"y1_net_interest": interest},
            "assumed_multiple_ranges": multiple_ranges,
            "implied_values_per_share": {
                metric: tuple(value_at(metric, multiple) for multiple in bounds)
                for metric, bounds in multiple_ranges.items()
            },
            "chosen_values_per_share": {
                metric: value_at(metric, multiple) for metric, multiple in multiples.items()
            },
            "interpretation": {
                "zh": (
                    "市场倍数以 2026-11-09 未复权收盘价和首年模型预测计算。"
                    "每股盈利用集团营业利润扣除过去十二个月净利息，再按正常税率和模型股数换算。"
                    "选用倍数和区间均为本案假设，Visa 仅作同业背景。"
                ),
                "en": (
                    "Market multiples use the unadjusted November 9, 2026 close and our first-year "
                    "forecast. Modeled EPS subtracts trailing net interest from projected EBIT, applies "
                    "normalized tax and divides by the model share count. Selected multiples and ranges are "
                    "assumptions. Visa provides peer context."
                ),
            },
        }
        peer = _visa_peer()
        peer["values_applied_to_mastercard"] = {
            metric: value_at(metric, peer[metric]) for metric in multiples
        }
        return _json_values({"epv": epv, "sotp": sotp, "forward": forward, "peer": peer})
