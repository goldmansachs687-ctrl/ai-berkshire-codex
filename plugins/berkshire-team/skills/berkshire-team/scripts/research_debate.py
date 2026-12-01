"""Check that disputes, cross-examination and controlled model impacts are traceable."""
import ast
import hashlib
from decimal import Decimal

from delivery_dependencies import read_file
from delivery_model import BRIDGE_PV_INPUTS, EQUITY_BRIDGE_METHOD, FORECAST_METHOD, check_model, pointer
from evidence_gate import audit
from research_conditions import parallel_inputs
from research_progress import DEBATE_BASIS, DEBATE_OUTPUTS, OPENINGS


def require_text(record, fields):
    for name in fields:
        if not isinstance(record.get(name), str) or not record[name].strip():
            raise ValueError(f'debate requires nonempty {name}')


def preflight_debate(root, state):
    contract = read_file(root, 'delivery.json')[2]
    ledger = read_file(root, 'evidence.json', parse_float=Decimal)[2]
    valuation = contract['valuation']
    manifest = read_file(root, valuation['manifest'])[2]
    passed = {item['id'] for item in audit(ledger, run=state)['pass_items']}
    model_checks = check_model(root, manifest, ledger, passed,
                               required_terminal_checks=valuation.get('required_terminal_checks', ()),
                               required_valuation_checks=valuation.get('required_valuation_checks', ()))
    challenges = read_file(root, contract['challenges'])[2]
    return check_debate(root, state, challenges, manifest, model_checks)


def linked_per_share_impact(root, item, definitions, checked, cash_outputs):
    names = (item['base_per_share_check'], item['counter_per_share_check'])
    if names[0] == names[1] or not set(names) <= checked.keys():
        raise ValueError('follow-up needs two independently checked per-share outputs')
    period = item['cash_period']
    if type(period) is not int or not 1 <= period <= 100:
        raise ValueError('cash_period must identify a forecast year')
    results = []
    for name, cash in zip(names, cash_outputs):
        bridge = definitions[name]
        if bridge.get('valuation_method') != EQUITY_BRIDGE_METHOD:
            raise ValueError('per-share impact must use a verified FCFF equity bridge')
        segments = {}
        for key, methods in BRIDGE_PV_INPUTS.items():
            segments[key] = next((row for row in definitions.values()
                                  if row.get('valuation_method') in methods and row.get('scenario') == bridge.get('scenario')
                                  and row['expected'] == bridge['variables'][key]), None)
        forecast, terminal = segments['pv_explicit'], segments['pv_terminal']
        if not forecast or not terminal or forecast.get('valuation_method') != FORECAST_METHOD:
            raise ValueError('per-share bridge needs the checked forecast and terminal inputs')
        forecast_inputs, terminal_inputs = forecast['variables'], terminal['variables']
        if abs(pointer(root, forecast_inputs[f'fcff_{period}']) - cash) > Decimal('0.000001'):
            raise ValueError('controlled cash impact must match the linked forecast period')
        controls = (
            tuple(sorted(forecast_inputs)), terminal['valuation_method'],
            tuple((key, pointer(root, terminal_inputs[key])) for key in ('wacc', 'g', 'roic', 'years')),
            tuple((key, pointer(root, ref)) for key, ref in sorted(bridge['variables'].items())
                  if key not in BRIDGE_PV_INPUTS),
        )
        results.append(controls)
    if results[0] != results[1]:
        raise ValueError('per-share comparison must preserve the forecast horizon, discount rates and capital bridge')
    return checked[names[0]], checked[names[1]]


def check_debate(root, state, challenge, manifest, model_checks):
    protocol = state['progress'].get('debate_protocol', 0)
    basis, _, _ = read_file(root, DEBATE_BASIS)
    if hashlib.sha256(basis).hexdigest() != state['progress'].get('debate_basis_sha256'):
        raise ValueError('debate basis changed after openings')
    for role, opening in OPENINGS.items():
        artifacts = {item['path']: item['sha256'] for item in state['roles'][role]['artifacts']}
        if not artifacts.get(opening) or artifacts[opening] != state['roles'][role].get('opening_sha256'):
            raise ValueError(f'unchanged {opening} must be bound to its original checkpoint')

    disputes = [item for item in challenge['disagreements'] if item.get('material') is True]
    if len(disputes) < 2:
        raise ValueError('debate requires at least two material disputes')
    for item in disputes:
        require_text(item, ('id', 'metric', 'bull', 'bear', 'test', 'verdict', 'driver'))
        inputs = parallel_inputs(item) if item['verdict'] == 'parallel' else {}
        if None not in inputs.values():
            require_text(item, ('base_check', 'counter_check'))
        has_amount = not inputs or any(value is not None for value in inputs.values())
        if protocol >= 3 and has_amount and item.get('impact_unit') not in {'cash', 'per_share'}:
            raise ValueError('debate impact must be stated as cash or per-share value')
    issue_ids = {item['id'] for item in disputes}
    if len(issue_ids) != len(disputes):
        raise ValueError('debate dispute IDs must be distinct')

    questions = set()
    roles = {'bull': 'bull_case', 'bear': 'bear_case'}
    for question in challenge['questions']:
        require_text(question, ('dispute_id', 'from', 'to', 'concession'))
        sender, receiver = question['from'], question['to']
        if sender not in roles or receiver not in roles or sender == receiver:
            raise ValueError('debate question must be exchanged between bull and bear')
        required = {OPENINGS[roles[sender]], DEBATE_OUTPUTS[roles[receiver]]}
        if not required <= set(question['evidence']):
            raise ValueError('debate question must cite the challenger opening and respondent reply')
        questions.add((question['dispute_id'], sender))
    if questions != {(issue, side) for issue in issue_ids for side in roles}:
        raise ValueError('each material dispute needs questions and replies in both directions')
    if protocol >= 4:
        from research_exchange import FOLLOW_UP, FOLLOW_UP_REPLIES, check_follow_up, check_transcript
        check_transcript(root, state['roles'], issue_ids, challenge['questions'])
        recorded_follow_up = (root / FOLLOW_UP).exists() or any(
            artifact['path'] == FOLLOW_UP_REPLIES[role]
            for role in FOLLOW_UP_REPLIES for artifact in state['roles'][role]['artifacts'])
        follow_up = check_follow_up(root, state['roles'], issue_ids) if recorded_follow_up else {}
    else:
        follow_up = {}

    definitions = {item['name']: item for item in manifest['checks']}
    checked = {item['name']: Decimal(item['recomputed']) for item in model_checks}
    if len(definitions) != len(manifest['checks']):
        raise ValueError('model check names must be unique for debate')
    pairs, results = set(), []
    for item in disputes:
        if protocol >= 6 and item['verdict'] != 'parallel':
            raise ValueError('register the independent bull and bear model inputs: ' + item['id'])
        parallel = item['verdict'] == 'parallel'
        if (not parallel and item['bull'].strip() == item['bear'].strip()
                or item['verdict'] not in {'update', 'retain', 'unresolved', 'parallel'}):
            raise ValueError('debate requires distinct claims and an explicit ruling')
        inputs = parallel_inputs(item) if parallel else {}
        if None in inputs.values():
            result = dict(id=item['id'], metric=item['metric'], verdict='parallel', driver=item['driver'],
                          side_inputs=inputs, impact_unit=item.get('impact_unit'), bull_per_share=None,
                          bear_per_share=None, bull_minus_bear_per_share=None, delta=None)
            for side, key in (('bull', 'base_check'), ('bear', 'counter_check')):
                name = item.get(key)
                if inputs[side] is None:
                    if name is not None:
                        raise ValueError('a side without an estimate cannot supply a model check: ' + item['id'])
                    continue
                if name not in checked or name not in definitions:
                    raise ValueError('the quantified side needs its own recomputed check: ' + item['id'])
                check = definitions[name]
                driver = item['driver']
                used = {n.id for n in ast.walk(ast.parse(check['expression'], mode='eval')) if isinstance(n, ast.Name)}
                if (driver not in used or driver not in check['variables']
                        or pointer(root, check['variables'][driver]) != Decimal(inputs[side])):
                    raise ValueError('known side check must use its original model input: ' + item['id'])
                result[side + '_output'] = str(checked[name])
                if item['impact_unit'] == 'per_share':
                    result[side + '_per_share'] = str(checked[name])
            results.append(result)
            continue
        names = (item['base_check'], item['counter_check'])
        if not set(names) <= checked.keys() or len(set(names)) != 2 or frozenset(names) in pairs:
            raise ValueError('each dispute needs its own two distinct recomputed checks')
        pairs.add(frozenset(names))
        before, after = (definitions[name] for name in names)
        a, b = before['variables'], after['variables']
        driver = item['driver']
        if (before['expression'] != after['expression'] or a.keys() != b.keys()
                or driver not in a or before['expected'] == after['expected']):
            raise ValueError('controlled comparison must use the same expression and distinct outputs')
        used_names = {node.id for node in ast.walk(ast.parse(before['expression'], mode='eval'))
                      if isinstance(node, ast.Name)}
        if driver not in used_names:
            raise ValueError('controlled comparison must use its driver in the expression')
        changed = {name for name in a if pointer(root, a[name]) != pointer(root, b[name])}
        if changed != {driver} and not (parallel and not changed):
            raise ValueError('controlled comparison must change only the stated driver')
        base_input, counter_input = pointer(root, a[driver]), pointer(root, b[driver])
        result = dict(id=item['id'], metric=item['metric'], verdict=item['verdict'], driver=driver,
                      impact_unit=item.get('impact_unit'),
                      base_input=str(base_input), counter_input=str(counter_input),
                      base_output=str(checked[names[0]]), counter_output=str(checked[names[1]]),
                      delta=str(checked[names[1]] - checked[names[0]]))
        if parallel:
            if (Decimal(inputs['bull']), Decimal(inputs['bear'])) != (base_input, counter_input):
                raise ValueError('independent side inputs must match the bull and bear model checks: ' + item['id'])
            if item['impact_unit'] == 'per_share':
                bull_value, bear_value = (checked[name] for name in names)
            else:
                bull_value, bear_value = linked_per_share_impact(
                    root, item, definitions, checked, tuple(checked[name] for name in names))
            result.update(side_inputs=inputs, bull_per_share=str(bull_value), bear_per_share=str(bear_value),
                          bull_minus_bear_per_share=str(bull_value - bear_value))
        elif protocol >= 4:
            require_text(item, ('adopted_input', 'decisive_evidence'))
            adopted = Decimal(item['adopted_input'])
            expected_input = counter_input if item['verdict'] == 'update' else base_input
            if not adopted.is_finite() or adopted != expected_input:
                raise ValueError('ruling must adopt the modeled input that matches its verdict: ' + item['id'])
            if item['id'] in follow_up and item['verdict'] == 'update':
                if follow_up[item['id']]['status'] == 'deferred':
                    raise ValueError('a deferred follow-up cannot support a changed model input: ' + item['id'])
                if item['impact_unit'] != 'per_share':
                    if not all(key in item for key in ('base_per_share_check', 'counter_per_share_check', 'cash_period')):
                        raise ValueError('a changed follow-up ruling requires a controlled per-share comparison: ' + item['id'])
                    base_share, counter_share = linked_per_share_impact(
                        root, item, definitions, checked, (checked[names[0]], checked[names[1]]))
                    result.update(base_per_share=str(base_share), counter_per_share=str(counter_share),
                                  adopted_per_share_delta=str(counter_share - base_share))
                else:
                    result.update(base_per_share=result['base_output'], counter_per_share=result['counter_output'],
                                  adopted_per_share_delta=result['delta'])
            elif item['id'] in follow_up:
                result['adopted_per_share_delta'] = '0'
            result.update(adopted_input=str(adopted), decisive_evidence=item['decisive_evidence'])
            if protocol >= 5 or (root / 'debate-follow-up.json').exists():
                result['adopted_delta'] = result['delta'] if item['verdict'] == 'update' else '0'
        results.append(result)
    if protocol >= 5 or (root / 'debate-conditions.json').exists():
        from research_conditions import verify_conditions
        verify_conditions(root, results)
    return results
