"""Read two completed archives and print a comparison record without modifying either."""
import argparse
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from audit_core import number
from delivery_dependencies import read_file
from delivery_gate import accept, check_valuation_methods, has_text
from evidence_gate import audit
from research_run import accept_focused, inspect


SCENARIOS = ('bear', 'base', 'bull')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(run, name, expected_hash=None):
    data, _, value = read_file(run, name, parse_float=Decimal)
    digest = sha256(data).hexdigest()
    if expected_hash is not None:
        require(digest == expected_hash, 'File differs from its reviewed version: ' + name)
    return value, digest


def reviewed_file(run, name, hashes):
    return load(run, name, hashes[name])[0]


def us_symbol(symbol):
    return symbol.upper().removesuffix('.US')


def issuer_id(value):
    text = str(value)
    require(text.isascii() and text.isdecimal() and int(text) > 0,
            'CIK must be a positive SEC issuer identifier')
    return int(text)


def timestamp(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(result.utcoffset() is not None, 'A timestamp lacks its source time zone')
    return result


def berkshire_review(run, state):
    if 'review_criteria_sha256' in state:
        require(state.get('review_scope') == 'valuation', 'Berkshire archive has no standalone valuation')
        gate = accept_focused(run)
        require(gate['status'] in ('COMPLETE', 'LIMITED'),
                'Berkshire focused acceptance blocked this version; see research_run.py accept-focused')
        review, _ = load(run, 'review.json')
        return review, gate['status'], 'standalone_valuation', 'focused_acceptance', gate['limitations']

    contract_path = run / 'delivery.json'
    if contract_path.exists() or contract_path.is_symlink():
        gate = accept(run)
        require(gate['status'] in ('COMPLETE', 'LIMITED'),
                'Berkshire delivery gate blocked this version; see delivery_gate.py')
        contract, _ = load(run, 'delivery.json')
        require(contract['valuation']['required'] is True,
                'Berkshire archive has no declared valuation')
        review, _ = load(run, 'review.json')
        return review, gate['status'], contract['research_type'], 'delivery_gate', contract.get('limitations', [])

    require(state.get('review_scope') == 'valuation' and state.get('independent_review_protocol') == 1,
            'Berkshire requires a delivery contract or a reviewed standalone valuation')
    checkpoint = inspect(run)['roles']['independent_review']
    require(checkpoint['resumable_complete'] and 'delivery_binding' not in checkpoint,
            'Berkshire standalone valuation review is incomplete, stale or missing its delivery contract')
    review, _ = load(run, 'review.json')
    return review, review['decision'], 'standalone_valuation', 'independent_review_checkpoint', []


def berkshire_archive(run, symbol, state):
    review, status, scope, review_basis, limitations = berkshire_review(run, state)
    hashes = review['reviewed_files']
    reviewed_file(run, 'report.md', hashes)
    values = reviewed_file(run, 'valuation-methods.json', hashes)
    snapshot = reviewed_file(run, 'market-snapshot.json', hashes)
    scale_by_unit = {'units': Decimal('1E-9'), 'thousands': Decimal('1E-6'),
                     'millions': Decimal('1E-3'), 'billions': Decimal(1)}
    unit = values['amount_unit']
    require(values['currency'] == 'USD' and unit in scale_by_unit,
            'This comparison requires a supported USD valuation scale')
    if scope != 'full':
        reviewed_file(run, 'valuation-methods-input.json', hashes)
        ledger = reviewed_file(run, 'evidence.json', hashes)
        result = audit(ledger, run=state)
        require(result['pass_count'] and result['verdict'] != 'FAIL' and
                (review_basis in ('delivery_gate', 'focused_acceptance') or result['verdict'] == 'PASS'),
                'Berkshire valuation evidence is unresolved or failed')
        check_valuation_methods(run, state, ledger, {row['id'] for row in result['pass_items']}, minimum_version=2)

    scale = scale_by_unit[unit]

    def in_billions(value):
        value = number(value)
        return value if scale == 1 else value * scale

    quotes = [q for q in snapshot['quotes'] if us_symbol(q['symbol']) == symbol
              and q['session'] == 'regular_close' and q['currency'] == 'USD']
    require(len(quotes) == 1, 'Berkshire requires an unambiguous regular-session USD close')
    quote = quotes[0]
    if scope != 'full':
        require(all(has_text(quote.get(key)) for key in ('source', 'locator')),
                'Berkshire focused valuation quote requires a source and locator')
        snapshot_cik = snapshot.get('issuer', {}).get('cik')
        if state.get('cik') is not None and snapshot_cik is not None:
            require(issuer_id(snapshot_cik) == issuer_id(state['cik']), 'Berkshire market snapshot issuer mismatch')
    price = number(quote['price'])
    require(price > 0 and timestamp(quote['quoted_at']) <= timestamp(snapshot['as_of']),
            'Berkshire quote is invalid or later than the reviewed market snapshot')
    if 'evidence_cutoff' in state:
        require(timestamp(snapshot['as_of']) <= timestamp(state['evidence_cutoff']),
                'Berkshire market snapshot exceeds the reviewed evidence cutoff')
    method = values['methods'].get('fcff_dcf', {})
    require(method.get('status') == 'computed', 'Berkshire requires a computed FCFF DCF')
    base = method['values']
    dcf = {'base': number(base['per_share'])}
    if scope == 'full' or 'model-details.json' in hashes:
        details = reviewed_file(run, 'model-details.json', hashes)
        models = details['dcf_scenarios'] if scope == 'full' else details.get('dcf_scenarios', {})
        if models or scope == 'full':
            require(dcf['base'] == number(models['base']['per_share']),
                    'Berkshire DCF archives disagree on base value')
            dcf = {case: number(models[case]['per_share']) for case in SCENARIOS
                   if scope == 'full' or case in models}

    record = {
        'report': str(run / 'report.md'),
        'report_sha256': hashes['report.md'],
        'status': status,
        'cutoff': snapshot['as_of'],
        'market_close': quote['quoted_at'],
        'price': price,
        'dcf': dcf,
        'base_wacc': number(base['wacc']),
        'base_terminal_growth': number(base['terminal']['growth']),
        'base_terminal_incremental_roic': number(base['terminal']['incremental_roic']),
        'base_shares_bn': in_billions(base['shares']),
        'base_pv_explicit_usd_bn': in_billions(base['forecast_present_value']),
        'base_pv_terminal_usd_bn': in_billions(base['terminal']['present_value']),
        'base_capital_bridge_usd_bn': in_billions(number(base['non_operating_assets']) - number(base['non_equity_claims'])),
    }
    if scope != 'full':
        record.update(scope=scope, review_basis=review_basis, limitations=limitations,
                      acknowledged_limitations=review.get('acknowledged_limitations', []))
    return record


def ordered_row(order, values):
    require(isinstance(order, list) and isinstance(values, list) and len(order) == len(values)
            and len(set(order)) == len(order), 'Unsupported Investment Agent data columns')
    return dict(zip(order, values))


def verify_trace(run, route, pm, manifest, validator):
    plan, _ = load(run, 'execution-plan.json')
    trace, _ = load(run, 'execution-trace.json')
    expected = set(plan['orchestration_contract']['required_subagent_nodes'])
    invocations = trace['invocations']
    require(len(expected) == len(invocations) == 14
            and plan['route_id'] == trace['route_id'] == route['route_id']
            and plan['team_preset'] == route['team_preset'] == 'company_deep_dive_v1'
            and trace['run_id'] == pm['run_id']
            and {item['node_id'] for item in invocations} == expected
            and len({item['agent_instance_id'] for item in invocations if item['agent_instance_id']}) == 14
            and all(item['status'] == 'completed' for item in invocations)
            and {item['artifact_id'] for item in invocations if item['artifact_id']}.issuperset(
                [row['artifact_id'] for row in manifest['accepted_artifacts']] + [validator['artifact_id']]),
            'Investment Agent execution trace does not substantiate the 14-role result')


def verify_close(run, validation, pm, symbol, close, price):
    # Require an independently preserved timestamp before subtracting dated values.
    package, _ = load(run, 'data_package/manifest.json')
    require(package['run_id'] == pm['run_id'], 'Investment Agent evidence package belongs to another run')
    quotes = [item for item in package['files']
              if Path(item['frozen_path']).name == 'longbridge-quote.json']
    if not quotes:
        return False
    require(len(quotes) == 1, 'The frozen Investment Agent quote is ambiguous')
    quote = quotes[0]
    frozen_path = Path(quote['frozen_path'])
    original_run = run
    if not frozen_path.is_relative_to(run):
        archive = next((parent for parent in run.parents if parent.name == '_归档'), None)
        if archive is not None:
            original_run = archive.parent / run.relative_to(archive)
    relative = frozen_path.relative_to(original_run)
    frozen, _ = load(run, str(relative), quote['sha256'])
    confirmed = [item for item in validation['source_integrity']['files']
                 if item['source_path'] == quote['source_path']
                 and item['frozen_sha256'] == quote['sha256'] and item['status'] == 'unchanged']
    matches = [item for item in frozen if us_symbol(item['symbol']) == symbol
               and timestamp(item['timestamp']) == timestamp(close)
               and number(item['last_done']) == price and item['trade_status'] == 'Normal']
    require(len(confirmed) == len(matches) == 1,
            'Investment Agent frozen quote does not substantiate price and close time')
    return True


def native_archive(run, route, symbol):
    require(route['route_id'] == 'company_deep_dive'
            and route['output_profile'] == 'company_deep_dive_full_v1',
            'Investment Agent requires a native full deep dive')
    readiness, _ = load(run, 'readiness.json')
    validation, _ = load(run, 'validation.json')
    roles = validation['orchestration']
    require(validation['valid'] is True and validation['source_integrity']['sources_unchanged'] is True
            and roles['valid'] is True
            and all(roles[key] == 14 for key in
                    ('expected_subagent_nodes', 'actual_invocations', 'unique_agent_instances')),
            'Investment Agent requires successful native validation and 14 independent roles')
    manifest, _ = load(run, 'report-manifest.json')
    pm, _ = load(run, 'pm-decision.json')
    require(manifest['route_id'] == route['route_id'] == pm['route_id']
            and manifest['output_profile'] == route['output_profile']
            and manifest['run_id'] == pm['run_id']
            and manifest['decision_id'] == pm['decision_id']
            and manifest['report_path'] == 'report.md'
            and manifest['full_artifact_retention'] is True
            and manifest['no_execution'] is True and pm['no_execution'] is True
            and us_symbol(pm['subject']) == symbol
            and pm['verdict'] in ('buy', 'watch', 'avoid', 'deep_dive'),
            'Investment Agent report and native decision metadata disagree')
    require(readiness['continue_main_task'] is True
            and readiness['intended_route'] == route['route_id']
            and us_symbol(readiness['subject']) == symbol
            and timestamp(readiness['as_of']) == timestamp(pm['as_of']),
            'Investment Agent evidence preflight is incomplete or refers to another request')
    accepted = {row['path']: row['sha256'] for row in manifest['accepted_artifacts']}
    val_name = 'artifacts/valuation-analyst.json'
    require(len(accepted) == len(manifest['accepted_artifacts']),
            'Investment Agent manifest repeats an accepted path')
    valuation = reviewed_file(run, val_name, accepted)
    pm_role = reviewed_file(run, 'artifacts/pm-agent.json', accepted)
    require(pm_role['components']['pm_decision'] == pm, 'Native PM decision differs from the accepted PM artifact')
    validator, _ = load(run, 'artifacts/validation-agent.json')
    require(all(item['run_id'] == pm['run_id'] and item['as_of'] == pm['as_of']
                and us_symbol(item['subject']) == symbol for item in (valuation, pm_role, validator)),
            'Investment Agent artifacts refer to a different run, security or cutoff')
    require(validator['agent_id'] == 'validation-agent' and validator['components']['valid'] is True
            and validator['components']['report_sha256'] == validation['report_sha256'],
            'Investment Agent review does not bind the validated report')
    verify_trace(run, route, pm, manifest, validator)
    _, report_hash = load(run, 'report.md', validation['report_sha256'])

    # Keep the accepted valuation artifact authoritative. Use the separate
    # reproduction only to confirm the market anchor and capital bridge basis.
    components = valuation['components']
    reproduction, _ = load(run, 'valuation-reproduction.json')
    results = components['fcff_results']
    require(reproduction['matched'] is True and reproduction['artifact_sha256'] == accepted[val_name]
            and reproduction['result_column_order'] == results['result_order'],
            'Investment Agent valuation reproduction is incomplete or incompatible')
    rows = {case: ordered_row(results['result_order'], results[case]) for case in SCENARIOS}
    base = rows['base']
    price = pm['core_action_prices']
    close = reproduction['anchor_regular_session']
    quoted_price = number(price['as_of_price'])
    bridge = number(base['common_equity_value']) - number(base['enterprise_value'])
    technical = reviewed_file(run, 'artifacts/technical-analyst.json', accepted)['components']['technical_setup_result']
    risk = reviewed_file(run, 'artifacts/risk-manager.json', accepted)['components']
    require(pm['verdict'] in risk['allowed_actions'] and pm['verdict'] not in risk['prohibited_actions'],
            'Native PM verdict is outside the accepted risk gate')
    require(quoted_price > 0 and price['currency'] == 'USD'
            and price['as_of_price_date'] == timestamp(close).date().isoformat()
            and abs(bridge - number(reproduction['capital_bridge_usd_bn'])) <= Decimal('0.000002')
            and technical['as_of'] == price['as_of_price_date']
            and us_symbol(technical['ticker']) == symbol and technical['run_id'] == pm['run_id']
            and number(technical['technical_path']['current_price']) == quoted_price,
            'Investment Agent quote or capital bridge conflicts with the accepted valuation')
    params = components['parameters']
    base_params = ordered_row(params['column_order'], params['base'])
    return {
        'report': str(run / 'report.md'),
        'report_sha256': report_hash,
        'status': 'VALIDATED',
        'close_verified': verify_close(run, validation, pm, symbol, close, quoted_price),
        'cutoff': pm['as_of'],
        'market_close': close,
        'price': quoted_price,
        'dcf': {case: number(row['usd_per_share']) for case, row in rows.items()},
        'pm_verdict': pm['verdict'],
        'pm_confidence': pm['decision_confidence'],
        'evidence_grade': pm['evidence_grade'],
        'base_wacc': number(base_params['wacc']),
        'base_terminal_growth': number(base_params['terminal_g']),
        'base_terminal_incremental_roic': number(base_params['terminal_incremental_roic']),
        'base_pv_explicit_usd_bn': number(base['PV_explicit']),
        'base_pv_terminal_usd_bn': number(base['PV_terminal']),
        'base_capital_bridge_usd_bn': bridge,
    }


def report_spread(record, first, second):
    if record['same_close']:
        if any(archive.get('scope') and archive['status'] == 'LIMITED' for archive in (first, second)):
            record['difference_withheld_reason'] = 'A focused valuation has independently reviewed limitations'
        else:
            record['base_dcf_difference_usd_per_share'] = second['dcf']['base'] - first['dcf']['base']
    return record


def comparison(berkshire_run, native_run):
    state, _ = load(berkshire_run, 'run.json')
    route, _ = load(native_run, 'route.json')
    symbol = us_symbol(state['symbol'])
    require(us_symbol(route['subject']) == symbol, 'Security mismatch between the two runs')
    berkshire = berkshire_archive(berkshire_run, symbol, state)
    native = native_archive(native_run, route, symbol)
    same_close = (native['close_verified'] and berkshire['price'] == native['price']
                  and timestamp(berkshire['market_close']) == timestamp(native['market_close']))
    record = dict(status='READY', symbol=symbol, currency='USD', same_close=same_close,
                  berkshire=berkshire, investment_agent=native)
    return report_spread(record, berkshire, native)


def compare_berkshire(before, after):
    state_before, _ = load(before, 'run.json')
    state_after, _ = load(after, 'run.json')
    symbol = us_symbol(state_before['symbol'])
    require(us_symbol(state_after['symbol']) == symbol, 'Security mismatch between the two runs')
    if state_before.get('cik') is not None and state_after.get('cik') is not None:
        require(issuer_id(state_before['cik']) == issuer_id(state_after['cik']),
                'Issuer mismatch between the two runs')
    first = berkshire_archive(before, symbol, state_before)
    second = berkshire_archive(after, symbol, state_after)
    same_close = (first['price'] == second['price'] and
                  timestamp(first['market_close']) == timestamp(second['market_close']))
    record = dict(status='READY', symbol=symbol, currency='USD', same_close=same_close,
                  berkshire=first, comparison_berkshire=second)
    return report_spread(record, first, second)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--berkshire-run', type=Path, required=True)
    others = parser.add_mutually_exclusive_group(required=True)
    others.add_argument('--investment-agent-run', type=Path)
    others.add_argument('--berkshire-against', type=Path, help='second reviewed Berkshire archive')
    args = parser.parse_args()
    try:
        first = args.berkshire_run.resolve()
        if args.berkshire_against is not None:
            result = compare_berkshire(first, args.berkshire_against.resolve())
        else:
            result = comparison(first, args.investment_agent_run.resolve())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        print(json.dumps({'status': 'UNAVAILABLE', 'reason': str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
