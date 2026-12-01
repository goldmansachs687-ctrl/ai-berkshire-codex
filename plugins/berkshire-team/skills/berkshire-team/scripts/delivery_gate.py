"""Read-only delivery acceptance. COMPLETE=0, LIMITED=2, BLOCKED=1."""
import argparse
import json
import re
import shlex
import sys
from decimal import Decimal
from pathlib import Path
from audit_core import number
from evidence_gate import audit
from research_run import ROLES, inspect
from research_progress import DEBATERS
from delivery_dependencies import (VALUATION_METHOD_FILES, binding, dependency_name, fingerprint, read_file,
                                   markdown_local_links, strict_json, strings, valuation_method_protocol)
from delivery_model import ModelIssue, check_model, pointer
from research_debate import check_debate

EXIT_CODES = {'COMPLETE': 0, 'LIMITED': 2, 'BLOCKED': 1}
BOUNDARY = ('Reviewer IDs do not prove independent thinking; files do not prove adequate counterevidence; '
            'valid evidence metadata does not prove source authenticity or correct interpretation. '
            'Scope completeness and economic assumptions require human/AI judgment.')
# Match an amount attached to a valuation label, including Markdown cells and
# split headings. Do not scan ahead through unrelated text for any number.
VALUATION_AMOUNT = re.compile(
    r'(?:\b(?:DCF|SOTP|fair value|price target|intrinsic value)\b|目标价(?:格)?|(?:内在|合理)价值|估值(?:区间|结果)?)'
    r'(?:[\s|*_:：=#`–—-]|\b(?:of|is|at|per share)\b|每股|约为|为|是|约|达)*'
    r'(?:[$￥¥€£]|\b(?:USD|HKD|CNY)\b)?\s*\d+(?:[,.]\d+)*(?![\d,.]|\s*(?:财?年))',
    re.IGNORECASE,
)


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def recorded_hashes(binding):
    rows = binding.get('dependencies') if isinstance(binding, dict) else None
    if not isinstance(rows, list):
        return {}
    return {row['path']: row['sha256'] for row in rows
            if isinstance(row, dict) and isinstance(row.get('path'), str) and isinstance(row.get('sha256'), str)}


def binding_changes(previous, current):
    if not isinstance(previous, dict):
        return {'review_binding_missing': True}
    recorded = previous.get('dependencies')
    if not isinstance(recorded, list):
        return {'review_binding_invalid': True}
    old = recorded_hashes(previous)
    new = {row['path']: row['sha256'] for row in current['dependencies']}
    return dict(added=sorted(new.keys() - old.keys()), removed=sorted(old.keys() - new.keys()),
                changed=sorted(name for name in old.keys() & new.keys() if old[name] != new[name]),
                research_state_changed=previous.get('research_state_sha256') != current['research_state_sha256'])


def method_input_dimensions(payload, entry, path):
    scale = payload['amount_unit'].removesuffix('s')
    if path in ('/shares', '/diluted_shares'):
        unit = 'shares' if scale == 'unit' else scale + ' shares'
        return {'N/A'}, {unit, unit.replace('shares', 'share')}
    if path in (
        '/wacc', '/terminal/growth', '/terminal/incremental_roic',
        '/bv_haircut', '/roe', '/cost_of_equity', '/terminal_growth', '/terminal_roe',
        '/cycle_margin', '/mid_cycle_margin', '/tax_rate', '/incremental_roic',
        '/payout_ratio', '/dilution_factor', '/liquid_credit', '/expansion_roic',
    ):
        return {'N/A'}, {'ratio', 'fraction', 'decimal'}
    if path == '/fx':
        return {'N/A'}, {'ratio', 'fraction', 'decimal', 'fx', 'exchange rate'}
    if path in ('/cycle_years', '/maint_start_year', '/expansion_lag'):
        return {'N/A'}, {'year', 'years'}
    per_share_units = {'per share', 'currency per share', 'price per share'}
    if path == '/reproduction_value_per_share':
        return {payload.get('quote_currency', payload['currency'])}, per_share_units
    if path in ('/book_value_per_share', '/capital_bridge_per_share', '/metrics/pb/book_value_per_share'):
        return {payload['currency']}, per_share_units
    parts = path.split('/')
    currency = payload['currency']
    if len(parts) == 4 and parts[1] == 'peers':
        currency = entry['peers'][int(parts[2])]['currency']
        return {currency}, {'per share', 'currency per share', 'price per share'}
    if len(parts) == 6 and parts[3] == 'peers':
        currency = entry['metrics'][parts[2]]['peers'][int(parts[4])]['currency']
        if parts[2] == 'pb':
            if parts[5] == 'roe':
                return {'N/A'}, {'ratio', 'fraction', 'decimal'}
            return {currency}, {'per share', 'currency per share', 'price per share'}
    return {currency}, {scale, scale + 's'}


def report_texts(root):
    report = read_file(root, 'report.md')[1]
    for target in markdown_local_links(report, clickable_inline=True):
        if dependency_name(root, str(target)) == 'attachments.md':
            return report, read_file(root, 'attachments.md')[1]
    return report, ''


def check_valuation_methods(root, state, ledger, passed, *, minimum_version=0):
    from valuation_methods import ARCHETYPE_MAIN_METHODS, calculate, check_context, load_risk_reward, numeric_input_paths

    input_file, output_file = VALUATION_METHOD_FILES
    payload = read_file(root, input_file, parse_float=Decimal)[2]
    recorded = read_file(root, output_file)[2]
    check_context(payload, {'run_id': root.name, **state}, minimum_version=minimum_version)
    risk_reward = load_risk_reward(root) if 'risk_reward' in recorded else None
    expected = calculate(payload, risk_reward=risk_reward)
    if 'archetype' in expected:
        main_method = ARCHETYPE_MAIN_METHODS[expected['archetype']]
        status = expected['methods'].get(main_method, {}).get('status', 'missing')
        if status != 'computed':
            raise ValueError(f"archetype {expected['archetype']} requires computed {main_method}; status={status}")
    if fingerprint(recorded) != fingerprint(expected):
        raise ValueError('saved valuation methods differ from recomputation')

    claims = {claim['id']: claim for claim in ledger['claims']}
    audited = passed & set(ledger['required_claims'])
    assumptions = {identifier for identifier, claim in claims.items()
                   if claim.get('kind') == 'assumption' and has_text(claim.get('rationale'))}
    documents = {input_file: payload}
    for method, result in expected['methods'].items():
        entry = payload['methods'][method]
        evidence_ids = set(result['evidence_ids'])
        if not evidence_ids <= audited | assumptions:
            raise ValueError(method + ' refers to evidence without a passed claim or a documented assumption')
        submethods = result.get('values', {}).get('metrics', {})
        for name, item in ((method, result), *submethods.items()):
            if item['status'] == 'not_applicable' and not audited.intersection(item['evidence_ids']):
                raise ValueError(name + ' needs an audited applicability fact')
        paths = numeric_input_paths(method, entry)
        links = entry.get('input_claims', {})
        if not isinstance(links, dict) or links.keys() != paths:
            raise ValueError(method + ' requires an input_claims link for every calculation input')
        for path, identifier in links.items():
            if not isinstance(identifier, str) or identifier not in evidence_ids:
                raise ValueError(method + path + ' requires a declared evidence ID')
            reference = {'file': input_file, 'pointer': '/methods/' + method + path}
            claim = claims[identifier]
            value = pointer(root, reference, documents=documents)
            if value != number(claim['reported_value']):
                raise ValueError(method + path + ' differs from evidence claim ' + identifier)
            if identifier in audited:
                currencies, units = method_input_dimensions(payload, entry, path)
                if claim['currency'] not in currencies or claim['unit'].lower() not in units:
                    raise ValueError(method + path + ' uses different currency or units from evidence claim ' + identifier)
    report, attachments = report_texts(root)
    if output_file not in report and Path(output_file) not in markdown_local_links(attachments, clickable_inline=True):
        raise ValueError('the report or its linked attachments must reference ' + output_file)
    return expected['methods']


def accept(directory, *, diagnostic=None):
    root = Path(directory).resolve()
    issues, dependencies, model_checks, debate_checks = [], [], [], []
    valuation_methods = {}
    gate = None
    def issue(check, artifact, reason, repair, severity='blocking', details=None):
        item = dict(check=check, artifact=artifact, reason=str(reason), repair=repair, severity=severity)
        if details is not None:
            item['details'] = details
        issues.append(item)
    def load(name):
        return read_file(root, name)[2]
    def finish():
        status = 'BLOCKED' if any(i['severity'] == 'blocking' for i in issues) else 'LIMITED' if issues else 'COMPLETE'
        return dict(schema_version=1, status=status, exit_code=EXIT_CODES[status], issues=issues,
                    evidence_gate=gate, model_checks=model_checks, debate_checks=debate_checks,
                    valuation_methods=valuation_methods, dependencies=dependencies, boundary=BOUNDARY)
    try:
        state = strict_json((root/'run.json').read_text(encoding='utf-8'))
        if not isinstance(state, dict) or not isinstance(state.get('roles'), dict):
            raise ValueError('run.json requires roles object')
        contract = load('delivery.json')
        if not isinstance(contract, dict) or contract.get('schema_version') != 1:
            raise ValueError('delivery.json requires schema_version=1 object')
    except (OSError, ValueError, TypeError, KeyError) as exc:
        issue('contract', 'run.json / delivery.json', exc, 'Provide valid run state and explicit delivery scope; preserve original evidence requirements.')
        return finish()
    valuation = contract.get('valuation')
    if not isinstance(valuation, dict):
        issue('contract', 'delivery.json', 'valuation must be an object',
              'Declare valuation.required as a boolean and provide a manifest when required.')
        return finish()
    valuation_artifact = valuation.get('manifest')
    if not has_text(valuation_artifact):
        valuation_artifact = 'delivery.json'
    starting_binding = None
    try:
        starting_binding = binding(root, state)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError) as exc:
        issue('dependencies', 'delivery.json', exc, 'Restore nonempty valid files and declared references before independent review.')
    try:
        ledger = read_file(root, 'evidence.json', parse_float=Decimal)[2]
        gate = audit(ledger, run=state)  # Always audit current bytes; never consume a handwritten passed flag.
    except (OSError, ValueError, TypeError, KeyError) as exc:
        issue('evidence', 'evidence.json', exc, 'Repair the current evidence ledger and source metadata.')
        return finish()
    passed = {item['id'] for item in gate['pass_items']}
    try:
        applicable = strings(contract.get('applicable_roles'), 'applicable_roles')
        if not set(applicable) <= set(ROLES[:-1]):
            raise ValueError('unknown or review role listed as researcher')
        kind = contract.get('research_type')
        if kind not in ('full', 'qualitative_brief'):
            raise ValueError('research_type must be full or qualitative_brief')
        if kind == 'full' and set(applicable) != set(ROLES[:-1]):
            raise ValueError('full research requires all four research roles')
        if kind == 'qualitative_brief' and not contract.get('scope_reason'):
            raise ValueError('brief requires scope_reason explaining applicable roles and conclusion boundaries')
        participants = strings(contract.get('participants'), 'participants')
        inspected = inspect(root)
        required_roles = (*applicable, *DEBATERS) if 'progress' in state else applicable
        for role in required_roles:
            record = inspected['roles'].get(role, {})
            if not record.get('resumable_complete'):
                issue('workflow.' + role, 'run.json', record.get('integrity_issues') or 'role incomplete or no actual artifacts', 'Complete the applicable role and checkpoint its current deliverable.')
            if not record.get('agent_id') or record['agent_id'] not in participants:
                issue('workflow.identity', 'run.json', role + ' lacks a participant ID', 'Record actual researcher IDs, including author/coordinator/model author in participants.')
            for artifact in record.get('artifacts', []):
                read_file(root, artifact['path'])
        if 'progress' in state:
            debate_ids = {state['roles'].get(role, {}).get('agent_id') for role in DEBATERS}
            if len(debate_ids) != 2 or None in debate_ids:
                raise ValueError('bull and bear require different recorded agent IDs')
        # Any recorded participant, even a non-applicable role, participates in independence checks.
        for role, record in state['roles'].items():
            if role != 'independent_review' and record.get('agent_id') and record['agent_id'] not in participants:
                raise ValueError('participants omits recorded researcher: ' + role)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError) as exc:
        issue('workflow', 'run.json / delivery.json', exc, 'Repair role scope, IDs, checkpoints and deliverable files.')
        participants = contract.get('participants', [])
    try:
        current_binding = binding(root, state)
        dependencies = current_binding['dependencies']
        recorded = state['roles'].get('independent_review', {})
        previous = recorded.get('delivery_binding')
        if diagnostic is not None:
            diagnostic['checkpoint'] = recorded_hashes(previous)
        if previous != current_binding:
            issue('review.binding', 'run.json', 'review missing or stale: content/dependency list/research state changed',
                  'Obtain a fresh independent review of current artifacts, then explicitly checkpoint it.',
                  details=binding_changes(previous, current_binding))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError) as exc:
        issue('dependencies', 'delivery.json', exc, 'Restore valid nonempty required files and recursive references; then obtain fresh review.')
    try:
        challenge_name = contract['challenges']
        challenge = load(challenge_name)
        questions = challenge.get('questions')
        if not isinstance(questions, list) or not questions:
            raise ValueError('question/response records required')
        bound_paths = {item['path'] for item in dependencies}
        for question in questions:
            if not has_text(question.get('question')) or not has_text(question.get('response')):
                raise ValueError('each challenge needs question and response')
            for name in strings(question.get('evidence'), 'challenge evidence'):
                if dependency_name(root, name) not in bound_paths:
                    raise ValueError('challenge evidence must be listed in dependencies: ' + name)
        disputes = challenge.get('disagreements')
        if not isinstance(disputes, list):
            raise ValueError('disagreements must be an explicit list')
        if not disputes and not has_text(challenge.get('no_material_disagreements_reason')):
            raise ValueError('record why no material disagreement remains')
        for dispute in disputes:
            if type(dispute.get('material')) is not bool:
                raise ValueError('each disagreement must declare materiality')
            if dispute.get('status') != 'resolved' or not has_text(dispute.get('resolution')):
                raise ValueError('unresolved disagreement: ' + str(dispute.get('question', 'unspecified')))
            for name in strings(dispute.get('evidence'), 'resolution evidence'):
                if dependency_name(root, name) not in bound_paths:
                    raise ValueError('resolution evidence must be listed in dependencies: ' + name)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        issue('challenges', contract.get('challenges', 'delivery.json'), exc, 'Record challenges, answers, material disagreements and supported reconciliation; link evidence in dependencies.')
    try:
        minimum = strings(contract.get('minimum_claims'), 'minimum_claims')
        used = strings(contract.get('conclusion_claims'), 'conclusion_claims', False)
        if not set(minimum) <= passed or not set(used) <= passed:
            raise ValueError('minimum or conclusion facts have not passed the current evidence gate')
        if not set(minimum + used) <= set(ledger['required_claims']):
            raise ValueError('minimum/conclusion facts must remain in required_claims')
        if gate['verdict'] == 'FAIL':
            raise ValueError('evidence FAIL: ' + json.dumps(gate['fail_items'], ensure_ascii=False, default=str))
        limitations = contract.get('limitations', [])
        if not isinstance(limitations, list):
            raise ValueError('limitations must be an array')
        claims = {c['id']: c for c in ledger['claims']}
        missing_ids = {i['id'] for i in gate['incomplete_items']}
        gap_ids = [item['claim_id'] for item in limitations]
        if len(gap_ids) != len(set(gap_ids)) or set(gap_ids) != missing_ids:
            raise ValueError('limitations must match exactly the current incomplete claim IDs')
        disclosure_texts = report_texts(root) if limitations else ()
        for item in gate['incomplete_items']:
            if item['reason'] != 'reported value unknown':
                raise ValueError('blocking INCOMPLETE: ' + str(item))
        for gap in limitations:
            identifier = gap['claim_id']
            if identifier in minimum + used or identifier not in ledger['required_claims']:
                raise ValueError('gap may not support minimum/major conclusions and must remain required')
            claim = claims[identifier]
            if claim.get('kind', 'fact') not in ('fact', 'derived') or claim.get('reported_value') is not None:
                raise ValueError('gap must remain an explicitly unknown fact')
            if gap.get('reason') != 'objective_unavailable':
                raise ValueError('only objective unavailability can permit limited delivery')
            if any(obs.get('value') is not None for obs in claim.get('observations', [])):
                raise ValueError(f'{identifier}: source values already exist; reconcile them before delivery')
            strings(gap.get('attempted_sources'), 'attempted_sources')
            for field in ('impact', 'prohibited_conclusions', 'disclosure'):
                if not has_text(gap.get(field)) or not any(gap[field] in text for text in disclosure_texts):
                    raise ValueError('report or its linked attachments must include gap ' + field)
            issue('evidence.limited', 'evidence.json#' + identifier, gap['impact'], gap['prohibited_conclusions'], 'limitation')
        if gate['pass_count'] == 0:
            raise ValueError('at least one audited factual claim is mandatory')
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        issue('evidence', 'evidence.json / delivery.json', exc, 'Resolve discrepancies or unsupported facts; only explicitly unavailable unused values qualify as LIMITED.')
    try:
        if type(valuation.get('required')) is not bool:
            raise ValueError('explicit valuation.required boolean required')
        if contract.get('research_type') == 'full' and not valuation['required']:
            raise ValueError('full company research requires valuation; use a scoped qualitative_brief for reports without valuation conclusions')
        if valuation['required']:
            manifest = load(valuation['manifest'])
            model_checks = check_model(root, manifest, ledger, passed,
                                       required_terminal_checks=valuation.get('required_terminal_checks', ()),
                                       required_valuation_checks=valuation.get('required_valuation_checks', ()))
            if state.get('progress', {}).get('debate_protocol', 0) >= 2:
                debate_checks = check_debate(root, state, load(contract['challenges']), manifest, model_checks)
        else:
            if not valuation.get('reason'):
                raise ValueError('explain why this report makes no quantitative valuation conclusion')
            report_text = read_file(root, 'report.md')[1]
            if VALUATION_AMOUNT.search(report_text):
                raise ValueError('valuation language with a number requires a model; qualitative scope declaration is insufficient')
            if valuation.get('manifest'):
                raise ValueError('a declared valuation manifest requires valuation.required=true')
            for field in ('required_terminal_checks', 'required_valuation_checks'):
                if field in valuation:
                    raise ValueError(field + ' requires valuation.required=true')
    except ModelIssue as exc:
        repair = ('Check the pinned source, units and JSON path for this model field.'
                  if exc.details['kind'] == 'pointer' else
                  'Compare the cited inputs and model output at calculation precision, then rerun affected checks.')
        issue('model', valuation_artifact, exc, repair, details=exc.details)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError, ArithmeticError, IndexError) as exc:
        issue('model', valuation_artifact, exc, 'Supply valid model/input/output artifacts, traceable inputs and reproducible arithmetic checks.')
    try:
        method_protocol = valuation_method_protocol(state, valuation)
        if method_protocol:
            valuation_methods = check_valuation_methods(root, state, ledger, passed, minimum_version=method_protocol)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, IndexError) as exc:
        issue('valuation_methods', VALUATION_METHOD_FILES[1], exc,
              'Run the supplemental valuation calculator with this run’s checked inputs and document each result.')
    try:
        record = state['roles'].get('independent_review', {})
        review = load('review.json')
        if diagnostic is not None and isinstance(review, dict) and isinstance(review.get('reviewed_files'), dict):
            diagnostic['reviewed_files'] = review['reviewed_files']
        reviewer = record.get('agent_id', '').strip()
        if record.get('status') != 'complete' or not reviewer or reviewer in participants:
            raise ValueError('independent reviewer must be complete and distinct from every participant')
        if review.get('reviewer_id') != reviewer:
            raise ValueError('review.json reviewer differs from checkpoint ID')
        if not record.get('note', '').strip():
            raise ValueError('review checkpoint needs a substantive note')
        checks = review.get('checks')
        if not isinstance(checks, dict) or any(not isinstance(checks.get(k), str) or not checks[k].strip()
                for k in ('workflow', 'evidence', 'model', 'scope', 'counterevidence')):
            raise ValueError('review lacks workflow/evidence/model/scope/counterevidence records')
        if state.get('progress', {}).get('debate_protocol', 0) >= 4:
            from research_exchange import check_review_judgments
            dispute_ids = {item['id'] for item in load(contract['challenges'])['disagreements']
                           if item['material']}
            check_review_judgments(review, dispute_ids)
        expected = 'LIMITED' if contract.get('limitations') else 'COMPLETE'
        if review.get('decision') != expected:
            raise ValueError('review decision must acknowledge intended delivery scope: ' + expected)
        acknowledged = strings(review.get('acknowledged_limitations', []), 'acknowledged_limitations', False)
        if set(acknowledged) != {g['claim_id'] for g in contract.get('limitations', [])}:
            raise ValueError('review must acknowledge each limitation')
        review_state = inspect(root)['roles']['independent_review']
        if not review_state['resumable_complete']:
            raise ValueError('review artifacts not current: ' + str(review_state['integrity_issues']))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        issue('review', 'review.json / review.md / run.json', exc, 'Obtain actual independent review with complete records and checkpoint current content.')
    if starting_binding is not None:
        try:
            if binding(root, strict_json((root/'run.json').read_text(encoding='utf-8'))) != starting_binding:
                issue('snapshot', 'run directory', 'inputs changed during acceptance', 'Rerun against stable artifacts; obtain a fresh review if content changed.')
        except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError) as exc:
            issue('snapshot', 'run directory', exc, 'Restore stable valid artifacts and re-review.')
    return finish()


def display_digest(value):
    if value is None:
        return '(not bound)'
    if isinstance(value, str) and re.fullmatch(r'[a-fA-F0-9]{64}', value):
        return value
    return '(invalid digest)'


def diagnosis(result, records, directory):
    lines = [f"Delivery diagnosis — {result['status']} (exit {result['exit_code']})"]
    for item in result['issues']:
        lines.append(f"[{item['severity']}] {item['check']} · {item['artifact']}")
        lines.append('  ' + item['reason'])
        details = item.get('details', {})
        if details.get('kind') in ('pointer', 'arithmetic'):
            ref = details['reference']
            lines.append(f"  Model field {ref.get('file')}#{ref.get('pointer')}")
            for key, label in (('model_check', 'Check'), ('field', 'Manifest field'),
                               ('variable', 'Variable'), ('claim_id', 'Evidence claim')):
                if details.get(key):
                    lines.append(f'  {label} · {details[key]}')
            if details['kind'] == 'arithmetic':
                lines.append(f"  Recorded {details['recorded']} · recomputed {details['recomputed']} · difference {details['delta']}"
                             f" · absolute tolerance {details['absolute_tolerance']}")
        if details.get('research_state_changed'):
            lines.append('  The research identity, scope, cutoff or role checkpoint also changed.')
        lines.append('  Next step · ' + item['repair'])

    current = {row['path']: row['sha256'] for row in result.get('dependencies', [])}
    review_blocked = any(item['check'] in ('review.binding', 'review') for item in result['issues'])
    if current and review_blocked:
        sources = [('run.json review checkpoint', records.get('checkpoint', {}), set(current)),
                   ('review.json reviewed_files', records.get('reviewed_files', {}), set())]
        for source, saved, current_only in sources:
            if not saved:
                continue
            # review.json can bind additional files and omit checkpoint-only files.
            # Show only its overlap with the delivery dependency snapshot.
            names = saved.keys() | current_only if current_only else saved.keys() & current.keys()
            for name in sorted(names):
                recorded, observed = saved.get(name), current.get(name)
                if recorded != observed:
                    lines.append(f'  {source} · {name}')
                    lines.append(f'    Recorded SHA-256  {display_digest(recorded)}')
                    lines.append(f'    Current SHA-256   {display_digest(observed)}')

    if review_blocked:
        script = Path(__file__).resolve().with_name('research_run.py')
        command = shlex.join([sys.executable, str(script), 'review-snapshot', '--run', str(Path(directory).resolve())])
        lines += ['Have the independent reviewer inspect the current artifacts and obtain digests for final confirmation:',
                  '  ' + command,
                  'A snapshot does not renew a review. Checkpoint only after actual independent confirmation.']
    elif not result['issues']:
        lines.append('No delivery issues found.')
    lines.append(BOUNDARY)
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True)
    parser.add_argument('--json', action='store_true', help='machine-readable result only')
    parser.add_argument('--diagnose', action='store_true',
                        help='explain file and model differences without writing files (stderr with --json)')
    args = parser.parse_args()
    records = {} if args.diagnose else None
    try:
        result = accept(args.run, diagnostic=records)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError, IndexError, RecursionError) as exc:
        result = dict(status='BLOCKED', exit_code=1, issues=[dict(check='format', artifact=args.run,
                      reason=str(exc), repair='Repair invalid schema or dependencies before review.', severity='blocking')])
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    elif not args.diagnose:
        print(result['status'] + ' (exit ' + str(result['exit_code']) + ')')
        for item in result['issues']:
            print(f"[{item['check']}] {item['artifact']}: {item['reason']}\n  Repair: {item['repair']}")
            if 'details' in item:
                print('  Details: ' + json.dumps(item['details'], ensure_ascii=False, default=str))
        print(BOUNDARY)
    if args.diagnose:
        print(diagnosis(result, records, args.run), file=sys.stderr if args.json else sys.stdout)
    return result['exit_code']


if __name__ == '__main__':
    raise SystemExit(main())
