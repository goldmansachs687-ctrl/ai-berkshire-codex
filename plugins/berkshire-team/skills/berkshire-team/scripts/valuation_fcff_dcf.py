"""Build annual FCFF and a fixed-WACC enterprise DCF from the same forecast."""

from decimal import Decimal, localcontext

from delivery_model import equity_bridge_value, forecast_present_value, terminal_present_value


FORECAST_FIELDS = ('nopat', 'net_reinvestment')
TERMINAL_FIELDS = ('next_year_nopat', 'growth', 'incremental_roic')
BRIDGE_FIELDS = ('non_operating_assets', 'non_equity_claims', 'shares')
FIELDS = ('forecast', 'wacc', 'terminal', *BRIDGE_FIELDS)


def calculate(entry, label, _as_of):
    # Import the common input validators after the method registry has loaded.
    from valuation_methods import _decimal, _fields, _object, _records

    wacc = _decimal(entry['wacc'], f'{label}.wacc', positive=True)
    rows = _records(entry['forecast'], f'{label}.forecast')
    if len(rows) > 100:
        raise ValueError(f'{label}.forecast accepts at most 100 annual periods')

    cash_flows = {'wacc': wacc}
    forecast = []
    with localcontext() as context:
        context.prec = 40
        for year, row in enumerate(rows, 1):
            period = f'{label}.forecast/{year - 1}'
            _fields(row, period, FORECAST_FIELDS)
            nopat = _decimal(row['nopat'], f'{period}.nopat')
            reinvestment = _decimal(row['net_reinvestment'], f'{period}.net_reinvestment')
            fcff = nopat - reinvestment
            cash_flows[f'fcff_{year}'] = fcff
            forecast.append({
                'year': year, 'nopat': str(nopat), 'net_reinvestment': str(reinvestment),
                'fcff': str(fcff), 'present_value': str(fcff / (1 + wacc) ** year),
            })
        explicit_pv = forecast_present_value(cash_flows)

        terminal_label = f'{label}.terminal'
        terminal = _object(entry['terminal'], terminal_label)
        _fields(terminal, terminal_label, TERMINAL_FIELDS, ('fcff_cap',))
        next_nopat = _decimal(terminal['next_year_nopat'], f'{terminal_label}.next_year_nopat')
        growth = _decimal(terminal['growth'], f'{terminal_label}.growth')
        roic = _decimal(terminal['incremental_roic'], f'{terminal_label}.incremental_roic')
        terminal_inputs = {'nopat': next_nopat, 'g': growth, 'roic': roic,
                           'wacc': wacc, 'years': Decimal(len(rows))}
        terminal_method = 'reinvestment_terminal'
        if 'fcff_cap' in terminal:
            terminal_inputs['runrate_fcff'] = _decimal(terminal['fcff_cap'], f'{terminal_label}.fcff_cap')
            terminal_method = 'capped_reinvestment_terminal'
        terminal_pv = terminal_present_value(terminal_inputs, terminal_method)
        terminal_fcff = next_nopat * (1 - growth / roic)
        terminal_result = {
            'method': terminal_method, 'next_year_nopat': str(next_nopat), 'growth': str(growth),
            'incremental_roic': str(roic), 'reinvestment_rate': str(growth / roic),
        }
        if 'runrate_fcff' in terminal_inputs:
            cap = terminal_inputs['runrate_fcff']
            terminal_fcff = min(terminal_fcff, cap)
            terminal_result['fcff_cap'] = str(cap)
        terminal_result.update(next_year_fcff=str(terminal_fcff),
                               value=str(terminal_fcff / (wacc - growth)), present_value=str(terminal_pv))

        bridge = {name: _decimal(entry[name], f'{label}.{name}') for name in BRIDGE_FIELDS}
        per_share = equity_bridge_value({'pv_explicit': explicit_pv, 'pv_terminal': terminal_pv, **bridge})
        enterprise_value = explicit_pv + terminal_pv
        equity_value = enterprise_value + bridge['non_operating_assets'] - bridge['non_equity_claims']
    return {
        'wacc': str(wacc), 'forecast': forecast, 'forecast_present_value': str(explicit_pv),
        'terminal': terminal_result, 'enterprise_value': str(enterprise_value),
        **{name: str(amount) for name, amount in bridge.items()},
        'equity_value': str(equity_value), 'per_share': str(per_share),
    }, []


def numeric_paths(entry):
    """Enumerate the consumed numeric inputs for evidence binding."""
    if entry['status'] != 'ready':
        return set()
    paths = {'/wacc', *(f'/{name}' for name in BRIDGE_FIELDS)}
    paths.update(f'/forecast/{index}/{name}' for index in range(len(entry['forecast'])) for name in FORECAST_FIELDS)
    paths.update(f'/terminal/{name}' for name in TERMINAL_FIELDS)
    if 'fcff_cap' in entry['terminal']:
        paths.add('/terminal/fcff_cap')
    return paths
