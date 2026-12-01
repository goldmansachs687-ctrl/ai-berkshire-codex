#!/usr/bin/env python3
"""Recompute the supplemental valuation methods for a single research run."""

import argparse
from datetime import date, datetime
from decimal import Context, Decimal, DecimalException, localcontext
import math
from pathlib import Path
import re
from statistics import median
import sys

from audit_core import number
from delivery_dependencies import dependency_name, read_file, strings
from research_run import save
from valuation_archetypes import evaluate_archetype, evaluate_archetype_case
import valuation_fcff_dcf
import valuation_forward_pe


INPUT_FILE = 'valuation-methods-input.json'
OUTPUT_FILE = 'valuation-methods.json'
SPEC_CANDIDATES = ('valuation-spec.json', 'valuation-archetypes-input.json')
SCENARIO_NAMES = (
    ('bear', 'conservative', 'pessimistic', '保守', '悲观'),
    ('base', 'neutral', '基准', '中性'),
    ('bull', 'upside', 'optimistic', '顺利', '乐观'),
)
EXTENDED_METHODS = {'fcff_dcf': valuation_fcff_dcf, 'forward_pe': valuation_forward_pe}
FORWARD_METRICS = ('ev_ebit', 'ev_fcff')
ARCHETYPE_MAIN_METHODS = {
    'fcff': 'fcff_dcf', 'capex': 'capex_dual_engine',
    'roe': 'residual_income_roe', 'epv': 'cycle_transition_epv',
}
ARCHETYPE_COMPUTE_METHODS = ('capex_dual_engine', 'residual_income_roe', 'cycle_transition_epv')
OPTIONAL_BRIDGE_FIELDS = ('capital_bridge', 'cash_exposure', 'liquid_credit', 'fx')
STUB_CONTEXT_FIELDS = ('fx', 'balance_date', 'valuation_as_of', 'stub_period_fcf')
ONE = Decimal('1')
UNITS = {'units', 'thousands', 'millions', 'billions'}
BRIDGE_FIELDS = ('capital_bridge', 'shares')
EPV_DEDUCTIONS = ('maintenance_capex', 'maintenance_lease_cost',
                  'maintenance_nwc_investment', 'sbc_adjustment')
EPV_FIELDS = ('normalized_nopat', 'depreciation_amortization', *EPV_DEDUCTIONS, 'wacc', *BRIDGE_FIELDS)
PERIOD_FIELDS = ('market_as_of', 'forecast_start', 'forecast_end', 'basis')
SOTP_FIELDS = ('expected_segment_ids', 'segments', 'unallocated_cost_pv', *BRIDGE_FIELDS)
FORWARD_FIELDS = ('target_id', 'metrics', *BRIDGE_FIELDS)
ROE_FIELDS = ('book_value_per_share', 'bv_haircut', 'roe', 'cost_of_equity', 'terminal_growth', 'horizon')
ROE_OPTIONAL = ('terminal_roe', 'payout_ratio', 'dilution_factor',
                'capital_bridge_per_share', 'shares', *OPTIONAL_BRIDGE_FIELDS)
CYCLE_EPV_FIELDS = (
    'cycle_revenue', 'cycle_margin', 'cycle_years', 'mid_cycle_revenue', 'mid_cycle_margin',
    'tax_rate', 'depreciation_amortization', 'maintenance_capex', 'normal_nwc',
    'wacc', 'horizon', 'shares',
)
CYCLE_EPV_OPTIONAL = ('cycle_extra_capex', 'cycle_nwc', 'cycle_mode', 'terminal_growth',
                      'wacc_basis', 'reproduction_value_per_share', 'tax_loss_refund', *OPTIONAL_BRIDGE_FIELDS)
CAPEX_DUAL_FIELDS = (
    'forecast', 'tax_rate', 'wacc', 'terminal_growth', 'incremental_roic',
    'extra_terminal_maintenance_capex', 'shares',
)
CAPEX_DUAL_OPTIONAL = ('core_ebit', 'ebit_mode', 'maint_start_year', 'extra_capex',
                       'expansion_roic', 'expansion_lag', 'tax_loss_refund', *OPTIONAL_BRIDGE_FIELDS)


def _object(data, label):
    if not isinstance(data, dict):
        raise ValueError(f'{label} must be an object')
    return data


def _fields(data, label, required, optional=()):
    missing = set(required) - data.keys()
    extra = data.keys() - set(required) - set(optional)
    if missing:
        raise ValueError(f'{label} is missing {", ".join(sorted(missing))}')
    if extra:
        raise ValueError(f'{label} has unexpected fields {", ".join(sorted(extra))}')


def _text(value, label):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f'{label} must be a nonempty string without surrounding whitespace')
    return value


def _date(value, label):
    value = _text(value, label)
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f'{label} must be a YYYY-MM-DD date') from exc
    if parsed.isoformat() != value:
        raise ValueError(f'{label} must be a YYYY-MM-DD date')
    return parsed


def _currency(value, label):
    if not re.fullmatch(r'[A-Z]{3}', _text(value, label)):
        raise ValueError(f'{label} must be a three-letter uppercase currency code')


def _decimal(value, label, *, minimum=None, positive=False):
    if not isinstance(value, (Decimal, int, str)) or isinstance(value, bool):
        raise ValueError(f'{label} must be an exact decimal')
    try:
        result = number(value)
    except ValueError as exc:
        raise ValueError(f'{label}: {exc}') from exc
    if positive and result <= 0:
        raise ValueError(f'{label} must be positive')
    if minimum is not None and result < minimum:
        raise ValueError(f'{label} must be at least {minimum}')
    return result


def _ids(entry, label, *, required=True):
    return strings(entry.get('evidence_ids', []), f'{label}.evidence_ids', required)


def _records(value, label):
    if not isinstance(value, list) or not value:
        raise ValueError(f'{label} must be a nonempty array')
    return [_object(row, f'{label}/{index}') for index, row in enumerate(value)]


def _equity(ev, bridge, shares):
    equity = ev + bridge
    return {'enterprise_value': str(ev), 'equity_value': str(equity), 'per_share': str(equity / shares)}


def _bridge(entry, label):
    return (_decimal(entry['capital_bridge'], f'{label}.capital_bridge'),
            _decimal(entry['shares'], f'{label}.shares', positive=True))


def _disposition(entry, label, ready_fields, *, allow_claims=False, optional_ready=()):
    status = entry.get('status')
    if status == 'ready':
        extra_opt = (*optional_ready, *(('input_claims',) if allow_claims else ()))
        _fields(entry, label, ('status', 'evidence_ids', *ready_fields), extra_opt)
        return {'status': 'computed', 'evidence_ids': _ids(entry, label)}
    if status == 'insufficient_evidence':
        _fields(entry, label, ('status', 'reason', 'attempted_sources'), ('evidence_ids',))
        return {'status': status, 'evidence_ids': _ids(entry, label, required=False),
                'reason': _text(entry['reason'], f'{label}.reason'),
                'attempted_sources': strings(entry['attempted_sources'], f'{label}.attempted_sources')}
    if status == 'not_applicable':
        _fields(entry, label, ('status', 'reason', 'evidence_ids'))
        return {'status': status, 'evidence_ids': _ids(entry, label),
                'reason': _text(entry['reason'], f'{label}.reason')}
    raise ValueError(f'{label}.status must be ready, insufficient_evidence or not_applicable')


def _epv(entry, label, _as_of):
    nopat = _decimal(entry['normalized_nopat'], f'{label}.normalized_nopat')
    da = _decimal(entry['depreciation_amortization'], f'{label}.depreciation_amortization', minimum=0)
    reductions = sum(_decimal(entry[key], f'{label}.{key}', minimum=0) for key in EPV_DEDUCTIONS)
    fcff = nopat + da - reductions
    if fcff <= 0:
        raise ValueError(f'{label} requires positive sustainable FCFF')
    wacc = _decimal(entry['wacc'], f'{label}.wacc', positive=True)
    return {'normalized_fcff': str(fcff), **_equity(fcff / wacc, *_bridge(entry, label))}, []


def archetype_bridge(entry, label):
    """Translate the formal capital bridge into the shared evaluator fields."""
    return {
        model_key: _decimal(entry[key], f'{label}.{key}')
        for key, model_key in (
            ('capital_bridge', 'fixedBridge'), ('cash_exposure', 'cashExposure'),
            ('liquid_credit', 'liquid_credit'), ('fx', 'fx'),
        )
        if key in entry
    }


def _optional_inputs(entry, label, keys):
    return {key: _decimal(entry[key], f'{label}.{key}') for key in keys if key in entry}


def _tax_loss_policy(entry, label):
    if 'tax_loss_refund' not in entry:
        return {}
    flag = entry['tax_loss_refund']
    if type(flag) is not bool:
        raise ValueError(f'{label}.tax_loss_refund must be a boolean')
    return {'taxLossRefund': flag}


def _horizon(entry, label, minimum):
    horizon = entry['horizon']
    if type(horizon) is not int or not minimum <= horizon <= 50:
        raise ValueError(f'{label}.horizon must be an integer between {minimum} and 50')
    return horizon


def _residual_income_roe(entry, label, _as_of):
    bridge = archetype_bridge(entry, label)
    if ('fixedBridge' in bridge or 'cashExposure' in bridge) and 'shares' not in entry:
        raise ValueError(f'{label}.capital_bridge or cash_exposure requires shares')
    if 'capital_bridge_per_share' in entry:
        if 'fixedBridge' in bridge or 'cashExposure' in bridge:
            raise ValueError(f'{label}.capital_bridge_per_share cannot accompany a total capital bridge')
        bridge['bridgePerShare'] = _decimal(entry['capital_bridge_per_share'], f'{label}.capital_bridge_per_share')
    model = dict(
        bvps=_decimal(entry['book_value_per_share'], f'{label}.book_value_per_share', positive=True),
        horizon=_horizon(entry, label, 0),
        **bridge,
    )
    if 'shares' in entry:
        model['equityUnits'] = _decimal(entry['shares'], f'{label}.shares', positive=True)
    controls = {
        **_optional_inputs(entry, label, ('bv_haircut', 'roe', 'terminal_roe', 'payout_ratio', 'dilution_factor')),
        'ke': _decimal(entry['cost_of_equity'], f'{label}.cost_of_equity', positive=True),
        'g': _decimal(entry['terminal_growth'], f'{label}.terminal_growth', minimum=0),
    }
    calc = evaluate_archetype('roe', model, controls)
    values = {
        'book_value_per_share': str(calc['bvps']),
        'adjusted_book_value_per_share': str(calc['adj_bv0']),
        'explicit_residual_income_pv': str(calc['explicit_ri_pv']),
        'terminal_residual_income_pv': str(calc['terminal_ri_pv']),
        'capital_bridge_per_share': str(calc['bridge_per_share']),
        'implied_pb_reported': str(calc['implied_pb_reported']),
        'implied_pb_adjusted': str(calc['implied_pb_adjusted']),
        'per_share': str(calc['value']),
        'schedule': [
            {'year': row['year'], 'bv_start': str(row['bv_start']),
             'residual_income': str(row['residual_income']), 'present_value': str(row['pv'])}
            for row in calc['years']
        ],
    }
    for key in ('payout_ratio', 'dilution_factor'):
        if key in entry:
            values[key] = str(calc[key])
    return values, []


def _enterprise_outputs(calc):
    return {
        'enterprise_value': str(calc['explicit_pv'] + calc['terminal_pv']),
        'equity_value': str(calc['equity_value']),
        'per_share': str(calc['value']),
    }


def _cycle_transition_epv(entry, label, _as_of):
    tax = _decimal(entry['tax_rate'], f'{label}.tax_rate', minimum=0)
    if tax >= 1:
        raise ValueError(f'{label}.tax_rate must be less than 1')
    model = {
        'cycleRevenue': _decimal(entry['cycle_revenue'], f'{label}.cycle_revenue', positive=True),
        'cycleMargin': _decimal(entry['cycle_margin'], f'{label}.cycle_margin'),
        'midRevenue': _decimal(entry['mid_cycle_revenue'], f'{label}.mid_cycle_revenue', positive=True),
        'tax': tax,
        'da': _decimal(entry['depreciation_amortization'], f'{label}.depreciation_amortization', minimum=0),
        'normalNwc': _decimal(entry['normal_nwc'], f'{label}.normal_nwc'),
        'horizon': _horizon(entry, label, 1),
        'equityUnits': _decimal(entry['shares'], f'{label}.shares', positive=True),
        **archetype_bridge(entry, label),
        **_tax_loss_policy(entry, label),
    }
    for key, model_key in (
        ('cycle_extra_capex', 'cycleExtraCapex'), ('cycle_nwc', 'cycleNwc'),
        ('reproduction_value_per_share', 'reproductionValuePerShare'),
    ):
        if key in entry:
            model[model_key] = _decimal(entry[key], f'{label}.{key}')
    for key, model_key in (('cycle_mode', 'cycleMode'), ('wacc_basis', 'waccBasis')):
        if key in entry:
            model[model_key] = _text(entry[key], f'{label}.{key}')
    controls = {
        'mid_margin': _decimal(entry['mid_cycle_margin'], f'{label}.mid_cycle_margin'),
        'cycle_years': _decimal(entry['cycle_years'], f'{label}.cycle_years', minimum=0),
        'maint_capex': _decimal(entry['maintenance_capex'], f'{label}.maintenance_capex', minimum=0),
        'wacc': _decimal(entry['wacc'], f'{label}.wacc', positive=True),
        'g': _decimal(entry.get('terminal_growth', '0'), f'{label}.terminal_growth', minimum=0),
    }
    if controls['g'] != 0:
        raise ValueError(f'{label} requires zero terminal_growth')
    calc = evaluate_archetype('epv', model, controls)
    values = {
        'cycle_fcff': str(calc['cycle_fcff']),
        'mid_cycle_owner_earnings': str(calc['mid_owner_earnings']),
        'transition_present_value': str(calc['explicit_pv']),
        'terminal_epv_present_value': str(calc['terminal_pv']),
        'schedule': [
            {'year': row['year'], 'cycle_weight': str(row['cycle_weight']),
             'fcff': str(row['fcff']), 'present_value': str(row['pv'])}
            for row in calc['years']
        ],
        **_enterprise_outputs(calc),
    }
    for key in ('cycle_mode', 'wacc_basis'):
        if key in entry:
            values[key] = calc[key]
    if 'wacc_basis' in entry:
        values['warnings'] = calc['warnings']
    if 'reproduction_value_per_share' in entry:
        for key in ('reproduction_value_per_share', 'epv_to_reproduction'):
            values[key] = str(calc[key])
    return values, []


def _capex_dual_engine(entry, label, _as_of):
    tax = _decimal(entry['tax_rate'], f'{label}.tax_rate', minimum=0)
    if tax >= 1:
        raise ValueError(f'{label}.tax_rate must be less than 1')
    rows = []
    for index, row in enumerate(_records(entry['forecast'], f'{label}.forecast')):
        period = f'{label}.forecast/{index}'
        _fields(row, period, ('ebit', 'net_reinvestment'), ('adjustable_ebit', 'adjustable_capex'))
        panel_row = _optional_inputs(row, period, ('ebit', 'net_reinvestment'))
        for key, model_key in (('adjustable_ebit', 'adjustableEbit'), ('adjustable_capex', 'adjustableCapex')):
            if key in row:
                if type(row[key]) is not bool:
                    raise ValueError(f'{period}.{key} must be a boolean')
                panel_row[model_key] = row[key]
        rows.append(panel_row)
    model = {
        'forecast': rows,
        'tax': tax,
        'roic': _decimal(entry['incremental_roic'], f'{label}.incremental_roic', positive=True),
        'equityUnits': _decimal(entry['shares'], f'{label}.shares', positive=True),
        **archetype_bridge(entry, label),
        **_tax_loss_policy(entry, label),
    }
    if 'ebit_mode' in entry:
        model['ebitMode'] = _text(entry['ebit_mode'], f'{label}.ebit_mode')
    for key, model_key in (('maint_start_year', 'maintStartYear'), ('expansion_lag', 'expansionLag')):
        if key in entry:
            model[model_key] = _decimal(entry[key], f'{label}.{key}')
    controls = {
        **_optional_inputs(entry, label, ('core_ebit', 'extra_capex', 'expansion_roic')),
        'wacc': _decimal(entry['wacc'], f'{label}.wacc', positive=True),
        'g': _decimal(entry['terminal_growth'], f'{label}.terminal_growth', minimum=0),
        'maint_capex': _decimal(entry['extra_terminal_maintenance_capex'],
                                f'{label}.extra_terminal_maintenance_capex', minimum=0),
    }
    calc = evaluate_archetype('capex', model, controls)
    values = {
        'forecast': [
            {'year': row['year'], **{key: str(row[key]) for key in ('ebit', 'nopat', 'net_reinvestment', 'fcff')},
             'present_value': str(row['pv'])}
            for row in calc['forecast']
        ],
        'forecast_present_value': str(calc['explicit_pv']),
        'base_terminal_fcff': str(calc['base_terminal_fcff']),
        'extra_terminal_maintenance_capex': str(calc['maint_capex']),
        'terminal_fcff': str(calc['terminal_fcff']),
        'terminal_present_value': str(calc['terminal_pv']),
        **_enterprise_outputs(calc),
    }
    if calc.get('warnings'):
        values['warnings'] = calc['warnings']
    return values, []


def _sotp(entry, label, _as_of):
    expected = strings(entry['expected_segment_ids'], f'{label}.expected_segment_ids')
    if len(expected) < 2:
        raise ValueError(f'{label} requires at least two distinct operating parts')
    segments = []
    segment_ids = []
    part_values = []
    ids = []
    for index, row in enumerate(_records(entry['segments'], f'{label}.segments')):
        part = f'{label}.segments/{index}'
        _fields(row, part, ('id', 'enterprise_value', 'valuation_basis', 'evidence_ids'))
        identifier = _text(row['id'], f'{part}.id')
        ev = _decimal(row['enterprise_value'], f'{part}.enterprise_value')
        evidence_ids = _ids(row, part)
        segment_ids.append(identifier)
        part_values.append(ev)
        ids.extend(evidence_ids)
        segments.append({'id': identifier, 'enterprise_value': str(ev),
                         'valuation_basis': _text(row['valuation_basis'], f'{part}.valuation_basis'),
                         'evidence_ids': evidence_ids})
    if len(segment_ids) != len(expected) or set(segment_ids) != set(expected):
        raise ValueError(f'{label} must include each expected segment exactly once')
    overhead = _decimal(entry['unallocated_cost_pv'], f'{label}.unallocated_cost_pv', minimum=0)
    parts_total = sum(part_values)
    return ({'segments': segments, 'segment_enterprise_value': str(parts_total),
             **_equity(parts_total - overhead, *_bridge(entry, label))}, ids)


def _forward_alignment(entry, label, as_of):
    market = _date(entry['market_as_of'], f'{label}.market_as_of')
    start = _date(entry['forecast_start'], f'{label}.forecast_start')
    end = _date(entry['forecast_end'], f'{label}.forecast_end')
    basis = _text(entry['basis'], f'{label}.basis')
    if market > as_of:
        raise ValueError(f'{label}.market_as_of exceeds the analysis date')
    if end <= start or end <= market:
        raise ValueError(f'{label} requires a forward period ending after market_as_of')
    return market, start, end, basis


def _forward_metric(card, label, as_of, target, bridge, shares, *, pb=False):
    target_field = 'book_value_per_share' if pb else 'target_metric'
    peer_fields = ('price', 'book_value_per_share') if pb else ('enterprise_value', 'forward_metric')
    result = _disposition(card, label, (*PERIOD_FIELDS, target_field, 'peers'))
    if result['status'] != 'computed':
        return result
    alignment = _forward_alignment(card, label, as_of)
    target_metric = _decimal(card[target_field], f'{label}.{target_field}', positive=True)
    seen = {target.casefold()}
    multiples = []
    peer_results = []
    evidence = list(result['evidence_ids'])
    for index, row in enumerate(_records(card['peers'], f'{label}.peers')):
        peer = f'{label}.peers/{index}'
        _fields(row, peer, ('id', *PERIOD_FIELDS, 'currency', *peer_fields, 'evidence_ids'), ('roe',) if pb else ())
        identifier = _text(row['id'], f'{peer}.id')
        if identifier.casefold() in seen:
            raise ValueError(f'{peer} duplicates the target or another peer')
        seen.add(identifier.casefold())
        if _forward_alignment(row, peer, as_of) != alignment:
            raise ValueError(f'{peer} must match the metric market date, forecast period and basis')
        _currency(row['currency'], f'{peer}.currency')
        numerator, denominator = (_decimal(row[key], f'{peer}.{key}', positive=True) for key in peer_fields)
        multiple = numerator / denominator
        multiples.append(multiple)
        ids = _ids(row, peer)
        evidence.extend(ids)
        peer_result = {'id': identifier, 'multiple': str(multiple), 'evidence_ids': ids}
        if pb and 'roe' in row:
            peer_result['roe'] = str(_decimal(row['roe'], f'{peer}.roe'))
        peer_results.append(peer_result)
    midpoint = median(multiples)
    result['values'] = {
        **{key: card[key] for key in PERIOD_FIELDS},
        'peer_multiples': peer_results, 'median_multiple': str(midpoint),
        'min_multiple': str(min(multiples)), 'max_multiple': str(max(multiples)),
        'peer_count': len(multiples), 'single_peer': len(multiples) == 1,
        **({'per_share': str(midpoint * target_metric)} if pb else _equity(midpoint * target_metric, bridge, shares)),
    }
    result['evidence_ids'] = list(dict.fromkeys(evidence))
    return result


def _forward_comps(entry, label, as_of):
    target = _text(entry['target_id'], f'{label}.target_id')
    bridge, shares = _bridge(entry, label)
    metrics = _object(entry['metrics'], f'{label}.metrics')
    _fields(metrics, f'{label}.metrics', ('pb',) if 'pb' in metrics else FORWARD_METRICS,
            FORWARD_METRICS if 'pb' in metrics else ())
    results = {
        key: _forward_metric(_object(metrics[key], f'{label}.metrics.{key}'),
                             f'{label}.metrics.{key}', as_of, target, bridge, shares, pb=key == 'pb')
        for key in (*FORWARD_METRICS, 'pb') if key in metrics
    }
    computed = [item for item in results.values() if item['status'] == 'computed']
    if not computed:
        raise ValueError(f'{label} ready status requires at least one ready metric')
    if len({item['values']['market_as_of'] for item in computed}) > 1:
        raise ValueError(f'{label} computed metrics must use the same market date')
    return {'metrics': results}, [identifier for item in results.values() for identifier in item['evidence_ids']]


def numeric_input_paths(method, entry):
    """Return consumed numeric JSON Pointers relative to a validated method entry."""
    if entry['status'] != 'ready':
        return set()
    if method in EXTENDED_METHODS:
        paths = set(EXTENDED_METHODS[method].numeric_paths(entry))
    elif method == 'owner_earnings_epv':
        paths = {f'/{key}' for key in EPV_FIELDS}
    elif method == 'residual_income_roe':
        paths = {f'/{key}' for key in ROE_FIELDS if key != 'horizon'}
        for opt in ROE_OPTIONAL:
            if opt in entry:
                paths.add(f'/{opt}')
    elif method == 'cycle_transition_epv':
        paths = {f'/{key}' for key in CYCLE_EPV_FIELDS if key != 'horizon'}
        for opt in CYCLE_EPV_OPTIONAL:
            if opt in entry and opt not in ('cycle_mode', 'wacc_basis', 'tax_loss_refund'):
                paths.add(f'/{opt}')
    elif method == 'capex_dual_engine':
        paths = {f'/{key}' for key in CAPEX_DUAL_FIELDS if key != 'forecast'}
        paths.update(f'/{key}' for key in CAPEX_DUAL_OPTIONAL if key not in ('ebit_mode', 'tax_loss_refund') and key in entry)
        paths.update(
            f'/forecast/{index}/{name}'
            for index in range(len(entry['forecast']))
            for name in ('ebit', 'net_reinvestment')
        )
    elif method == 'sotp':
        paths = {'/unallocated_cost_pv', *(f'/{key}' for key in BRIDGE_FIELDS),
                 *(f'/segments/{index}/enterprise_value' for index in range(len(entry['segments'])))}
    elif method == 'forward_comps':
        paths = {f'/{key}' for key in BRIDGE_FIELDS}
        for metric, card in entry['metrics'].items():
            if card['status'] == 'ready':
                prefix = f'/metrics/{metric}'
                if metric == 'pb':
                    paths.add(f'{prefix}/book_value_per_share')
                    paths.update(f'{prefix}/peers/{index}/{key}' for index, peer in enumerate(card['peers'])
                                 for key in ('price', 'book_value_per_share', 'roe') if key in peer)
                else:
                    paths.add(f'{prefix}/target_metric')
                    paths.update(f'{prefix}/peers/{index}/{key}' for index in range(len(card['peers']))
                                 for key in ('enterprise_value', 'forward_metric'))
    else:
        raise ValueError(f'Unknown valuation method: {method}')
    if 'fx' in entry:
        paths.add('/fx')
    return paths


def _context(payload):
    required = ('schema_version', 'run_id', 'as_of', 'currency', 'amount_unit')
    _object(payload, 'valuation input')
    _fields(payload, 'valuation input', (*required, 'methods'),
            ('evidence_cutoff', 'archetype', 'quote_currency', *STUB_CONTEXT_FIELDS))
    if type(payload['schema_version']) is not int or payload['schema_version'] not in (1, 2):
        raise ValueError('valuation input schema_version must be 1 or 2')
    _text(payload['run_id'], 'run_id')
    _date(payload['as_of'], 'as_of')
    _currency(payload['currency'], 'currency')
    if _text(payload['amount_unit'], 'amount_unit') not in UNITS:
        raise ValueError('amount_unit must be units, thousands, millions or billions')
    context = {field: payload[field] for field in required}
    if 'quote_currency' in payload:
        if context['schema_version'] != 2:
            raise ValueError('quote_currency requires schema_version 2')
        _currency(payload['quote_currency'], 'quote_currency')
        context['quote_currency'] = payload['quote_currency']
    if 'archetype' in payload:
        archetype = _text(payload['archetype'], 'archetype')
        if context['schema_version'] != 2 or archetype not in ARCHETYPE_MAIN_METHODS:
            raise ValueError('archetype requires schema_version 2 and one of fcff, capex, roe or epv')
        context['archetype'] = archetype
    if 'evidence_cutoff' in payload:
        cutoff = _text(payload['evidence_cutoff'], 'evidence_cutoff')
        normalized = cutoff[:-1] + '+00:00' if cutoff.endswith('Z') else cutoff
        if datetime.fromisoformat(normalized).utcoffset() is None:
            raise ValueError('evidence_cutoff must include a time zone')
        context['evidence_cutoff'] = cutoff
    if 'fx' in payload:
        context['fx'] = str(_decimal(payload['fx'], 'fx', positive=True))
    for field in ('balance_date', 'valuation_as_of'):
        if field in payload:
            context[field] = _date(payload[field], field).isoformat()
    if 'stub_period_fcf' in payload:
        context['stub_period_fcf'] = str(_decimal(payload['stub_period_fcf'], 'stub_period_fcf'))
    return context


def _stub_period_warnings(context):
    if 'balance_date' not in context or 'valuation_as_of' not in context:
        return []
    gap_days = (date.fromisoformat(context['valuation_as_of']) - date.fromisoformat(context['balance_date'])).days
    if gap_days > 90 and 'stub_period_fcf' not in context:
        return [
            f"资产负债表跨期空窗提示：资产负债表日（{context['balance_date']}）距估值基准日"
            f"（{context['valuation_as_of']}）已间隔 {gap_days} 天（超过 90 天），且资本桥未提供"
            "过渡期现金流估算（stub_period_fcf），请核实并补充过渡期现金流估算或说明空窗影响。"
        ]
    return []


def _sotp_negative_warnings(sotp_values):
    warnings = []
    for segment in sotp_values.get('segments', []):
        ev = Decimal(segment['enterprise_value'])
        if ev < 0:
            warnings.append(
                f"SOTP 分部负价值提示：分部 {segment['id']} 的企业价值为 {segment['enterprise_value']}（< 0），"
                "请在正文显式披露该分部的负估值假设与独立含义，不得仅展示加总估值。"
            )
    return warnings


def _apply_currency_fields(values, *, native_ccy, report_ccy, quote_ccy, fx, report_value=None):
    per_share = Decimal(values['per_share'])
    if native_ccy == 'report':
        report_ps = per_share
        quote_ps = per_share if fx == ONE and quote_ccy == report_ccy else (per_share / fx if fx is not None else None)
        legacy_ccy = report_ccy
    else:
        quote_ps = per_share
        if report_value is not None:
            report_ps = report_value
        elif fx is not None:
            report_ps = per_share * fx
        else:
            report_ps = per_share
        if native_ccy == 'quote':
            legacy_ccy = quote_ccy
        else:
            legacy_ccy = quote_ccy if (fx is None or fx == ONE) else native_ccy
    values['per_share_report_ccy'] = str(report_ps)
    values['per_share_quote_ccy'] = str(quote_ps) if quote_ps is not None else None
    values['per_share_currency'] = legacy_ccy


def _resolve_unique_sibling_fx(methods, context):
    candidates = set()
    if 'fx' in context:
        candidates.add(Decimal(context['fx']))
    for entry in methods.values():
        if isinstance(entry, dict) and entry.get('status') == 'ready' and 'fx' in entry:
            candidates.add(_decimal(entry['fx'], 'fx', positive=True))
    return next(iter(candidates)) if len(candidates) == 1 else None


def check_context(payload, run, *, minimum_version=0):
    """Bind the supplied inputs to the current research and its exact historical clock."""
    context = _context(payload)
    _object(run, 'run.json')
    protocol = run.get('valuation_methods_protocol', 0)
    if type(protocol) is not int or protocol not in (0, 1, 2):
        raise ValueError('unknown valuation methods protocol')
    minimum_version = max(protocol, minimum_version)
    if context['schema_version'] < minimum_version:
        raise ValueError(f'valuation methods schema_version {minimum_version} is required for this run')
    for field in ('run_id', 'as_of', 'evidence_cutoff'):
        if context.get(field) != run.get(field):
            raise ValueError(f'{field} must match run.json')


def _archetype_report_per_share(key, entry, values, calc_fx):
    if calc_fx == ONE:
        return Decimal(values['per_share'])
    if key in ('capex_dual_engine', 'cycle_transition_epv'):
        return Decimal(values['equity_value']) / _decimal(entry['shares'], f'{key}.shares', positive=True)
    return Decimal(values['per_share']) * calc_fx


def _with_context_fx(entry, context_fx):
    if 'fx' in entry or context_fx is None:
        return entry
    return {**entry, 'fx': context_fx}


def _enrich_method_output(key, entry, result, *, context, fallback_fx, shared_fx,
                          report_ccy, quote_ccy, warnings_out):
    values = result['values']
    if isinstance(values.get('warnings'), list):
        warnings_out.extend(values['warnings'])
    if key == 'sotp':
        sotp_warnings = _sotp_negative_warnings(values)
        if sotp_warnings:
            result['warnings'] = sotp_warnings
            warnings_out.extend(sotp_warnings)

    if 'fx' in entry:
        method_fx = _decimal(entry['fx'], f'{key}.fx', positive=True)
    elif 'fx' in context:
        method_fx = Decimal(context['fx'])
    elif shared_fx is not None and key not in ARCHETYPE_COMPUTE_METHODS:
        method_fx = shared_fx
    elif quote_ccy == report_ccy:
        method_fx = ONE
    else:
        method_fx = None
        if key not in ARCHETYPE_COMPUTE_METHODS:
            warnings_out.append(
                f"汇率缺失提示：{quote_ccy} 与 {report_ccy} 不同但未提供 fx，暂无法将每股估值折算为报价币种。"
            )

    if key in ARCHETYPE_COMPUTE_METHODS:
        calc_fx = Decimal(fallback_fx) if fallback_fx is not None else ONE
        native_ccy = 'quote' if ('quote_currency' in context or calc_fx == ONE) else 'QUOTE'
        report_ps = _archetype_report_per_share(key, entry, values, calc_fx)
        _apply_currency_fields(values, native_ccy=native_ccy, report_ccy=report_ccy,
                               quote_ccy=quote_ccy, fx=calc_fx, report_value=report_ps)
        return

    if key == 'forward_comps':
        for card in values.get('metrics', {}).values():
            if card.get('status') == 'computed' and 'per_share' in card.get('values', {}):
                _apply_currency_fields(card['values'], native_ccy='report',
                                       report_ccy=report_ccy, quote_ccy=quote_ccy, fx=method_fx)
        return

    if 'per_share' in values:
        _apply_currency_fields(values, native_ccy='report',
                               report_ccy=report_ccy, quote_ccy=quote_ccy, fx=method_fx)


def calculate_risk_reward(current_price, bear, base, bull):
    """Compare the quote to unrounded scenario values in the same per-share unit."""
    try:
        price, bear, base, bull = map(number, (current_price, bear, base, bull))
        if price <= 0 or not bear <= base <= bull:
            return None
        with localcontext(Context(prec=42)):
            upside = bull - price
            downside = price - bear
            if price <= bear:
                status, ratio = 'floor_protected', None
            elif price >= bull:
                status, ratio = 'no_upside', 0.0
            else:
                status, ratio = 'normal', float(round(upside / downside, 2))
            fractions = tuple(float(value / price) for value in (upside, base - price, downside))
    except (ValueError, DecimalException, OverflowError):
        return None
    if not all(map(math.isfinite, (*fractions, ratio if ratio is not None else 0.0))):
        return None
    return {
        'upside_to_bull_pct': fractions[0],
        'upside_to_base_pct': fractions[1],
        'downside_to_bear_pct': fractions[2],
        'reward_risk_ratio': ratio,
        'status': status,
    }


def risk_reward_from_spec(spec, *, cases=None):
    """Use the archetype's native quote-currency outputs, already converted by model.fx."""
    if spec is None:
        return None
    case_controls = spec.get('case_controls', {})
    names = [[name for name in case_controls if name.strip().casefold() in aliases]
             for aliases in SCENARIO_NAMES]
    if any(len(matches) != 1 for matches in names):
        return None
    case_names = [matches[0] for matches in names]
    values = [(cases[name] if cases is not None else evaluate_archetype_case(spec, name))['value']
              for name in case_names]
    return calculate_risk_reward(spec['price'], *values)


def load_risk_reward(root):
    for name in SPEC_CANDIDATES:
        if (root / name).exists():
            _, _, spec = read_file(root, name)
            return risk_reward_from_spec(_object(spec, name))
    return None


def calculate(payload, *, risk_reward=None):
    """Calculate the three dispositions deterministically without network access."""
    context = _context(payload)
    as_of = _date(context['as_of'], 'as_of')
    methods = _object(payload['methods'], 'methods')
    implementations = {
        'owner_earnings_epv': (EPV_FIELDS, _epv, ()),
        'sotp': (SOTP_FIELDS, _sotp, ()),
        'forward_comps': (FORWARD_FIELDS, _forward_comps, ()),
    }
    optional_implementations = {}
    if context['schema_version'] == 2:
        implementations.update({
            key: (module.FIELDS, module.calculate, ())
            for key, module in EXTENDED_METHODS.items()
        })
        optional_implementations = {
            'residual_income_roe': (ROE_FIELDS, _residual_income_roe, ROE_OPTIONAL),
            'cycle_transition_epv': (CYCLE_EPV_FIELDS, _cycle_transition_epv, CYCLE_EPV_OPTIONAL),
            'capex_dual_engine': (CAPEX_DUAL_FIELDS, _capex_dual_engine, CAPEX_DUAL_OPTIONAL),
        }
    _fields(methods, 'methods', implementations, optional_implementations)
    all_implementations = {**implementations, **{k: v for k, v in optional_implementations.items() if k in methods}}
    enhanced = (
        any(field in context for field in ('quote_currency', 'archetype', *STUB_CONTEXT_FIELDS))
        or any(name in methods for name in ARCHETYPE_COMPUTE_METHODS)
        or any(isinstance(methods.get(name), dict) and 'fx' in methods[name] for name in methods)
    )
    report_ccy = context['currency']
    quote_ccy = context.get('quote_currency', report_ccy)
    stub_warnings = _stub_period_warnings(context)
    collected_warnings = list(stub_warnings)

    results = {}
    with localcontext(Context(prec=42)):
        shared_fx = _resolve_unique_sibling_fx(methods, context) if enhanced else None
        for key, (fields, compute, opt_fields) in all_implementations.items():
            entry = _object(methods[key], key)
            allowed_opt = opt_fields if 'fx' in opt_fields else (*opt_fields, 'fx')
            result = _disposition(entry, key, fields, allow_claims=True, optional_ready=allowed_opt)
            if result['status'] == 'computed':
                context_fx = entry.get('fx', context.get('fx'))
                if key in ARCHETYPE_COMPUTE_METHODS and 'quote_currency' in context:
                    if quote_ccy != report_ccy and context_fx is None:
                        raise ValueError(f'{key}.fx is required when quote_currency differs from currency')
                elif 'fx' in entry:
                    _decimal(entry['fx'], f'{key}.fx', positive=True)
                try:
                    calc_entry = _with_context_fx(entry, context.get('fx')) if key in ARCHETYPE_COMPUTE_METHODS else entry
                    result['values'], details = compute(calc_entry, key, as_of)
                    if key in ARCHETYPE_COMPUTE_METHODS and 'quote_currency' in context and not enhanced:
                        result['values']['per_share_currency'] = quote_ccy
                except DecimalException as exc:
                    raise ValueError(f'{key} could not be evaluated as a finite decimal') from exc
                result['evidence_ids'] = list(dict.fromkeys([*result['evidence_ids'], *details]))
                if enhanced:
                    _enrich_method_output(
                        key, entry, result, context=context, fallback_fx=context_fx,
                        shared_fx=shared_fx, report_ccy=report_ccy, quote_ccy=quote_ccy,
                        warnings_out=collected_warnings,
                    )
            results[key] = result
    output = {**context, 'methods': results}
    if enhanced and collected_warnings:
        output['warnings'] = list(dict.fromkeys(collected_warnings))
    if risk_reward is not None:
        output['risk_reward'] = risk_reward
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    args = parser.parse_args(argv)
    root = args.run.resolve()
    try:
        _, _, run = read_file(root, 'run.json')
        run = dict(_object(run, 'run.json'))
        run.setdefault('run_id', root.name)
        _, _, payload = read_file(root, INPUT_FILE, parse_float=Decimal)
        check_context(payload, run)
        result = calculate(payload, risk_reward=load_risk_reward(root))
        save(root / dependency_name(root, OUTPUT_FILE), result)
    except (OSError, ValueError) as exc:
        print(f'valuation methods: {exc}', file=sys.stderr)
        return 1
    print(root / OUTPUT_FILE)
    return 0


if __name__ == '__main__':
    sys.exit(main())
