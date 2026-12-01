"""Recompute declared arithmetic without executing untrusted model programs."""
import ast
import re
from decimal import Decimal, DecimalException, DivisionByZero, InvalidOperation, localcontext
from audit_core import number
from delivery_dependencies import read_file, strings
from valuation_archetypes import NONPOSITIVE_OWNER_EARNINGS, evaluate_archetype

TERMINAL_METHODS = ('reinvestment_terminal', 'capped_reinvestment_terminal', 'capex_maintenance_terminal')
FORECAST_METHOD = 'fcff_forecast_pv'
EQUITY_BRIDGE_METHOD = 'fcff_equity_bridge'
ARCHETYPE_VALUATION_METHODS = ('residual_income_equity', 'zero_growth_epv')
BRIDGE_PV_INPUTS = {'pv_explicit': (FORECAST_METHOD,), 'pv_terminal': TERMINAL_METHODS}
EQUITY_BRIDGE_EXPRESSION = '(pv_explicit + pv_terminal + non_operating_assets - non_equity_claims) / shares'


class ModelIssue(ValueError):
    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def checked_pointer(root, ref, context, *, documents):
    try:
        return pointer(root, ref, documents=documents)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ModelIssue(str(exc), kind='pointer', reference=ref, **context) from exc


def require_match(label, check, reference, recomputed, recorded, tolerance):
    delta = recomputed - recorded
    if abs(delta) > tolerance:
        raise ModelIssue(label + ' mismatch: ' + check, kind='arithmetic', model_check=check,
                         reference=reference, recomputed=str(recomputed), recorded=str(recorded),
                         delta=str(delta), absolute_tolerance=str(tolerance))


def pointer(root, ref, *, documents=None):
    file = ref['file']
    if documents is None:
        value = read_file(root, file, parse_float=Decimal)[2]
    else:
        if file not in documents:
            documents[file] = read_file(root, file, parse_float=Decimal)[2]
        value = documents[file]
    path = ref['pointer']
    if not isinstance(path, str) or not path.startswith('/'):
        raise ValueError('input/output pointer must be a nonempty JSON pointer')
    try:
        for token in path[1:].split('/'):
            if re.search(r'~(?![01])', token):
                raise ValueError('invalid JSON pointer escape')
            token = token.replace('~1', '/').replace('~0', '~')
            if isinstance(value, list):
                if not re.fullmatch(r'0|[1-9][0-9]*', token):
                    raise ValueError('invalid JSON pointer array index')
                value = value[int(token)]
            else:
                value = value[token]
        return number(value)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError('missing or invalid numeric input/output: ' + ref['file'] + '#' + path) from exc


def calculate(expression, variables):
    if not isinstance(expression, str) or len(expression) > 2000:
        raise ValueError('invalid or oversized calculation expression')
    try:
        tree = ast.parse(expression, mode='eval')
    except SyntaxError as exc:
        raise ValueError(f'invalid expression syntax: {exc.msg}') from exc
    used = set()
    def visit(node):
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f'undefined variable {node.id!r}; declare it in variables')
            used.add(node.id)
            return variables[node.id]
        if isinstance(node, ast.Constant):
            if isinstance(node.value, float):
                return number(ast.get_source_segment(expression, node))
            return number(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value.copy_negate() if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp):
            a, b = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add): return a + b
            if isinstance(node.op, ast.Sub): return a - b
            if isinstance(node.op, ast.Mult): return a * b
            if isinstance(node.op, ast.Div): return a / b
            if isinstance(node.op, ast.Pow) and b == b.to_integral_value() and abs(b) <= 100:
                return a ** int(b)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == 'min' and len(node.args) == 2 and not node.keywords):
            return min(visit(node.args[0]), visit(node.args[1]))
        raise ValueError('only numeric + - * /, bounded integer powers and two-argument min are supported')
    with localcontext() as context:
        context.prec = 40
        try:
            result = visit(tree.body)
        except DivisionByZero as exc:
            raise ValueError('division by zero; check the denominator') from exc
        except InvalidOperation as exc:
            raise ValueError('undefined decimal arithmetic; check the operands') from exc
        except DecimalException as exc:
            raise ValueError(f'decimal arithmetic failed ({type(exc).__name__})') from exc
    return number(result), used


def terminal_present_value(values, method):
    required = {'nopat', 'g', 'roic', 'wacc', 'years'}
    cash_flow = 'nopat * (1 - g / roic)'
    if method == 'capped_reinvestment_terminal':
        required.add('runrate_fcff')
        cash_flow = f'min({cash_flow}, runrate_fcff)'
    elif method == 'capex_maintenance_terminal':
        required.update(('runrate_fcff', 'extra_maint_capex'))
        cash_flow = f'(min({cash_flow}, runrate_fcff) - extra_maint_capex)'
    elif method != 'reinvestment_terminal':
        raise ValueError('unknown valuation_method: ' + str(method))
    if values.keys() != required:
        raise ValueError(f'{method} requires ' + ', '.join(sorted(required)))
    if 'runrate_fcff' in required and values['runrate_fcff'] < 0:
        raise ValueError('terminal runrate_fcff must be nonnegative')
    if 'extra_maint_capex' in required and values['extra_maint_capex'] < 0:
        raise ValueError('terminal extra_maint_capex must be nonnegative')
    g, roic, wacc = values['g'], values['roic'], values['wacc']
    years = values['years']
    if not 0 <= g < wacc:
        raise ValueError('terminal growth must be nonnegative and below WACC')
    if roic <= 0 or g > roic:
        raise ValueError('terminal incremental ROIC must be positive and at least as high as growth')
    if values['nopat'] <= 0 or years != years.to_integral_value() or not 1 <= years <= 100:
        raise ValueError('terminal check needs positive next-year NOPAT and 1–100 whole forecast years')
    result, _ = calculate(f'({cash_flow}) / (wacc - g) / (1 + wacc) ** years', values)
    return result


def archetype_valuation_value(values, method):
    bridge_keys = {'cash_exposure', 'liquid_credit', 'fx'}
    if method == 'residual_income_equity':
        required = {'bvps', 'bv_haircut', 'roe', 'ke', 'g'}
        optional = {'horizon', 'terminal_roe', 'payout_ratio', 'dilution_factor',
                    'capital_bridge', 'shares', *bridge_keys}
        if not required <= values.keys() <= required | optional:
            raise ValueError('residual_income_equity requires ' + ', '.join(sorted(required)))
        # The historical one-stage identity remains the entry point for old declarations.
        if values.keys() == required:
            if values['bvps'] <= 0 or not (0 <= values['bv_haircut'] < 1):
                raise ValueError('residual_income_equity requires positive bvps and bv_haircut in [0, 1)')
            if not (0 <= values['g'] < values['ke'] and values['g'] <= values['roe']):
                raise ValueError('residual_income_equity requires 0 <= g < ke and g <= roe')
            result, _ = calculate('bvps * (1 - bv_haircut) * (roe - g) / (ke - g)', values)
            return result
        model = {'bvps': values['bvps'], 'horizon': values.get('horizon', 5)}
        for key, field in (('capital_bridge', 'fixedBridge'), ('cash_exposure', 'cashExposure'),
                           ('shares', 'shares'), ('fx', 'fx')):
            if key in values:
                model[field] = values[key]
        controls = {key: values[key] for key in (
            'roe', 'terminal_roe', 'bv_haircut', 'ke', 'g',
            'payout_ratio', 'dilution_factor', 'liquid_credit',
        ) if key in values}
        return evaluate_archetype('roe', model, controls)['value']
    if method == 'zero_growth_epv':
        required = {'normalized_owner_earnings', 'wacc', 'shares'}
        optional = {'capital_bridge', *bridge_keys}
        if not required <= values.keys() <= required | optional:
            raise ValueError('zero_growth_epv requires ' + ', '.join(sorted(required)))
        if values['normalized_owner_earnings'] <= 0:
            raise ValueError(NONPOSITIVE_OWNER_EARNINGS)
        if values['wacc'] <= 0 or values['shares'] <= 0:
            raise ValueError('zero_growth_epv requires positive WACC and shares')
        cash = values.get('cash_exposure', Decimal(0))
        credit = values.get('liquid_credit', Decimal(1))
        fx = values.get('fx', Decimal(1))
        if not (0 <= credit <= 1 and fx > 0):
            raise ValueError('zero_growth_epv requires liquid_credit in [0, 1] and positive fx')
        inputs = {**values, 'capital_bridge': values.get('capital_bridge', Decimal(0)),
                  'cash_exposure': cash, 'liquid_credit': credit, 'fx': fx}
        result, _ = calculate(
            '(normalized_owner_earnings / wacc + capital_bridge + cash_exposure * liquid_credit) / shares / fx',
            inputs,
        )
        return result
    raise ValueError('unknown valuation_method: ' + str(method))


def forecast_present_value(values):
    years = len(values) - 1
    expected = {'wacc'} | {f'fcff_{year}' for year in range(1, years + 1)}
    if not 1 <= years <= 100 or values.keys() != expected:
        raise ValueError('FCFF forecast requires wacc and consecutive cash flows fcff_1 through fcff_N')
    if values['wacc'] <= 0:
        raise ValueError('FCFF forecast requires positive WACC')
    with localcontext() as context:
        context.prec = 40
        rate = 1 + values['wacc']
        return sum(values[f'fcff_{year}'] / rate ** year for year in range(1, years + 1))


def bridge_present_values(check, checked_outputs):
    scenario = check.get('scenario')
    if not isinstance(scenario, str) or not scenario.strip():
        raise ValueError('equity bridge needs a recorded scenario')
    basis, present_values = {}, {}
    for field, methods in BRIDGE_PV_INPUTS.items():
        ref = check['variables'].get(field, {})
        record = checked_outputs.get((ref.get('file'), ref.get('pointer')))
        if record is None or record['method'] not in methods:
            source = 'terminal' if field == 'pv_terminal' else 'forecast cash flow'
            raise ValueError(f'equity bridge requires the exact previously recomputed {source} output')
        if record['scenario'] != scenario:
            raise ValueError(f'equity bridge scenario does not match {field}')
        basis[field] = (record['wacc'], record['years'])
        present_values[field] = record['recomputed']
    if basis['pv_explicit'] != basis['pv_terminal']:
        raise ValueError('forecast and terminal WACC and horizon must match')
    return present_values


def equity_bridge_value(values):
    fields = {'pv_explicit', 'pv_terminal', 'non_operating_assets', 'non_equity_claims', 'shares'}
    if values.keys() != fields:
        raise ValueError('fcff_equity_bridge requires ' + ', '.join(sorted(fields)))
    if values['shares'] <= 0:
        raise ValueError('equity bridge requires a positive share count')
    if values['non_operating_assets'] < 0 or values['non_equity_claims'] < 0:
        raise ValueError('equity bridge assets and claims must be nonnegative amounts')
    result, _ = calculate(EQUITY_BRIDGE_EXPRESSION, values)
    return result


def required_outputs(requirements, outputs, field):
    if not isinstance(requirements, (list, tuple)):
        raise ValueError(field + ' must be an array')
    required = set()
    for requirement in requirements:
        if not isinstance(requirement, dict):
            raise ValueError('required terminal check must be an object')
        file = requirement.get('file')
        path = requirement.get('pointer')
        method = requirement.get('valuation_method')
        if file not in outputs or not isinstance(path, str) or not path.startswith('/'):
            raise ValueError('required terminal check must identify a declared output file and JSON pointer')
        if not isinstance(method, str) or not method.strip():
            raise ValueError('required terminal check must name its valuation_method')
        key = (file, path, method)
        if key in required:
            raise ValueError('duplicate required terminal check')
        required.add(key)
    return required


def check_model(root, manifest, ledger, passed_ids, *, required_terminal_checks=(), required_valuation_checks=()):
    for key in ('models', 'inputs', 'outputs'):
        strings(manifest.get(key), key)
    if not isinstance(manifest.get('reproduce'), str) or not manifest['reproduce'].strip():
        raise ValueError('valuation manifest needs reproduction instructions')
    keys = manifest.get('key_inputs')
    checks = manifest.get('checks')
    if not isinstance(keys, list) or not keys or not isinstance(checks, list) or not checks:
        raise ValueError('valuation needs key_inputs and recomputation checks')
    required_terminal = required_outputs(required_terminal_checks, manifest['outputs'], 'required_terminal_checks')
    required_valuation = required_outputs(required_valuation_checks, manifest['outputs'], 'required_valuation_checks')
    documents = {}
    checked_methods = set()
    checked_outputs = {}
    claims = {c['id']: c for c in ledger['claims']}
    required, used_inputs, used_outputs = set(), set(), set()
    for item in keys:
        if item['file'] not in manifest['inputs']:
            raise ValueError('key input not declared in inputs: ' + item['file'])
        value = checked_pointer(root, item, {'claim_id': item.get('claim_id'), 'field': 'key_inputs'},
                                documents=documents)
        if item.get('claim_id') not in claims:
            raise ValueError('key input ' + item['file'] + '#' + item['pointer'] + ' references missing evidence claim: ' + str(item.get('claim_id')))
        claim = claims[item['claim_id']]
        if claim.get('kind', 'fact') == 'assumption':
            if not item.get('rationale') or not claim.get('rationale'):
                raise ValueError('assumed model input needs rationale')
            if value != number(claim['reported_value']):
                raise ValueError('model assumption differs from ledger: ' + claim['id'])
        elif claim['id'] not in passed_ids or claim['id'] not in ledger['required_claims'] or value != number(claim['reported_value']):
            raise ValueError('model input lacks matching audited fact: ' + claim['id'])
        required.add((item['file'], item['pointer']))
    results = []
    for check in checks:
        if not isinstance(check.get('name'), str) or not check['name'].strip():
            raise ValueError('model check needs a name')
        variables = check['variables']
        if not isinstance(variables, dict) or not variables:
            raise ValueError('model check needs input references')
        method = check.get('valuation_method')
        linked_inputs = BRIDGE_PV_INPUTS.keys() if method == EQUITY_BRIDGE_METHOD else set()
        values = bridge_present_values(check, checked_outputs) if linked_inputs else {}
        for name, ref in variables.items():
            if name in linked_inputs:
                continue
            if ref['file'] not in manifest['inputs']:
                raise ValueError('calculation variable not an input: ' + ref['file'])
            values[name] = checked_pointer(root, ref, {'model_check': check['name'], 'variable': name},
                                           documents=documents)
        method_result = None
        try:
            if method == EQUITY_BRIDGE_METHOD:
                method_result = equity_bridge_value(values)
            elif method == FORECAST_METHOD:
                method_result = forecast_present_value(values)
            elif method in ARCHETYPE_VALUATION_METHODS:
                method_result = archetype_valuation_value(values, method)
            elif 'valuation_method' in check:
                method_result = terminal_present_value(values, method)
            result, used = calculate(check['expression'], values)
        except ValueError as exc:
            raise ValueError(f"model check {check['name']!r}: {exc}") from exc
        if method_result is not None and used != values.keys():
            raise ValueError('named valuation check expression must use all its inputs')
        used.difference_update(linked_inputs)
        for name in used:
            ref = variables[name]
            used_inputs.add((ref['file'], ref['pointer']))
        expected = check['expected']
        if expected['file'] not in manifest['outputs']:
            raise ValueError('expected result not declared in outputs')
        used_outputs.add(expected['file'])
        actual = checked_pointer(root, expected, {'model_check': check['name'], 'field': 'expected'},
                                 documents=documents)
        tolerance = number(check.get('absolute_tolerance', '0.000001'))
        if tolerance < 0 or tolerance > Decimal('0.000001'):
            raise ValueError('invalid arithmetic tolerance')
        require_match('recomputation', check['name'], expected, result, actual, tolerance)
        checked = {'name': check['name'], 'recomputed': str(result), 'recorded': str(actual)}
        if method_result is not None:
            label = {EQUITY_BRIDGE_METHOD: 'equity bridge',
                     FORECAST_METHOD: 'forecast cash flow'}.get(method, 'terminal reinvestment')
            require_match(label, check['name'], expected, method_result, actual, tolerance)
            output_key = (expected['file'], expected['pointer'])
            if method in (*TERMINAL_METHODS, FORECAST_METHOD):
                scenario = check.get('scenario')
                if method == FORECAST_METHOD and (not isinstance(scenario, str) or not scenario.strip()):
                    raise ValueError('FCFF forecast needs a recorded scenario')
                if scenario is not None:
                    if output_key in checked_outputs:
                        raise ValueError('DCF output already bound to a named check')
                    years = len(values) - 1 if method == FORECAST_METHOD else values['years']
                    checked_outputs[output_key] = dict(method=method, scenario=scenario,
                                                       wacc=values['wacc'], years=years,
                                                       recomputed=method_result)
            checked_methods.add((*output_key, method))
            checked['valuation_method'] = method
        results.append(checked)
    for required_checks, label in ((required_terminal, 'terminal'), (required_valuation, 'valuation')):
        if missing := sorted(required_checks - checked_methods):
            file, path, method = missing[0]
            raise ValueError(f'required {label} check missing: {file}#{path} ({method})')
    if required != used_inputs:
        raise ValueError('every used input must be a declared key input and every key input must be recomputed')
    if used_outputs != set(manifest['outputs']):
        raise ValueError('every declared output needs a recomputation check')
    return results
