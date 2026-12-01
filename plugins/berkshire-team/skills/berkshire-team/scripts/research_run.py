"""Create research checkpoints and detect missing or changed role artifacts."""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfoNotFoundError

import research_progress as progress
from delivery_dependencies import strict_json
from review_feedback import CRITERIA, FOCUSED_SCOPES, validate_criteria

ROLES = (*progress.RESEARCHERS, progress.REVIEWER)
REVIEW_ARTIFACTS = ('review.md', 'report.md', 'evidence.json')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


@contextmanager
def write_lock(path, label):
    # Atomic replacement protects individual files. Serialize the whole
    # read/validate/write cycle so concurrent writers cannot lose updates.
    try:
        with closing(sqlite3.connect(path, timeout=10)) as lock:
            lock.execute('BEGIN IMMEDIATE')
            yield
    except sqlite3.OperationalError as exc:
        raise ValueError(f'{label} is busy or its lock is unavailable; retry the write') from exc


def run_write_lock(directory):
    if not (directory / 'run.json').is_file():
        raise ValueError('initialize a research run before updating its checkpoints')
    return write_lock(directory / '.run-state.lock', 'research state')


def initialize(root, company, symbol, date, *, evidence_cutoff=None, cik=None, review_scope=None,
               review_criteria=None):
    datetime.strptime(date, '%Y-%m-%d')
    if evidence_cutoff is not None:
        from evidence_gate import research_cutoff
        research_cutoff(evidence_cutoff, date)
    if cik is not None and (not str(cik).isascii() or not str(cik).isdecimal() or int(cik) <= 0):
        raise ValueError('CIK must be a positive SEC issuer identifier')
    if review_scope not in (None, *FOCUSED_SCOPES):
        raise ValueError('unknown review scope')
    if (review_criteria is not None and review_scope is None
            or review_criteria is None and review_scope in ('earnings', 'focused')):
        raise ValueError('a focused review scope and review criteria must be supplied together')
    criteria_bytes = None
    if review_criteria is not None:
        criteria_bytes = Path(review_criteria).read_bytes()
        validate_criteria(strict_json(criteria_bytes.decode('utf-8')), intake_scope=review_scope)
    slug = ''.join(c for c in company if c.isalnum() or c in '-_')[:60] or 'company'
    directory = Path(root).resolve() / f'{slug}-{date.replace("-", "")}-{uuid4().hex[:6]}'
    directory.mkdir(parents=True, exist_ok=False)
    state = {'schema_version': 1, 'company': company, 'symbol': symbol,
         'run_id': directory.name, 'valuation_methods_protocol': 2, 'independent_review_protocol': 1,
         'debate_protocol': 6,
         'as_of': date, 'phase': 'independent_research', 'next_action': 'Gather primary filings, then independent first passes',
         'roles': {role: {'status': 'pending', 'attempts': 0, 'artifacts': [], 'note': ''} for role in ROLES}}
    ledger = {'schema_version': 1, 'required_claims':
         ['price', 'shares', 'fx', 'revenue', 'parent_profit', 'ocf', 'cash_capex', 'sbc', 'net_cash'],
         'scope_notes': 'Adapt required IDs to actual decision; explain any non-applicable fields. Never remove unavailable fields merely to pass.',
         'claims': []}
    if evidence_cutoff is not None:
        state['evidence_cutoff'] = evidence_cutoff
        ledger['as_of'] = evidence_cutoff
    if cik is not None:
        state['cik'] = str(int(cik))
    if review_scope is not None:
        state['review_scope'] = review_scope
    if criteria_bytes is not None:
        (directory / CRITERIA).write_bytes(criteria_bytes)
        state['review_criteria_sha256'] = hashlib.sha256(criteria_bytes).hexdigest()
    save(directory / 'run.json', state)
    save(directory / 'evidence.json', ledger)
    return directory


def review_issues(directory, roles, agent_id, artifact_names):
    issues = []
    reviewer = agent_id.strip() if isinstance(agent_id, str) else ''
    if not reviewer:
        issues.append('independent_review requires the actual reviewer agent ID')
    elif any(reviewer == str(record.get('agent_id', '')).strip()
             for role, record in roles.items() if role != 'independent_review'):
        issues.append('independent reviewer must not be one of the recorded research agents')
    for name in REVIEW_ARTIFACTS:
        if name not in artifact_names:
            issues.append('independent_review must record ' + name)
            continue
        if name in ('review.md', 'report.md'):
            path = directory / name
            if not path.resolve().is_relative_to(directory) or not path.is_file():
                issues.append('missing or outside run: ' + name)
            else:
                try:
                    if not path.read_text(encoding='utf-8').strip():
                        issues.append('empty review artifact: ' + name)
                except (OSError, UnicodeError):
                    issues.append('unreadable review artifact: ' + name)
    return issues


def checkpoint(directory, role, status, files, note, agent_id=None):
    directory = Path(directory).resolve()
    with run_write_lock(directory):
        return _checkpoint(directory, role, status, files, note, agent_id)


def _checkpoint(directory, role, status, files, note, agent_id):
    state = json.loads((directory / 'run.json').read_text(encoding='utf-8'))
    record = state['roles'][role]
    files = list(files)
    agent_id = agent_id.strip() if agent_id else None
    if status == 'complete' and not files:
        raise ValueError('complete requires an explicit deliverable')
    if role == 'independent_review' and status == 'complete':
        if not any((directory / name).resolve() == directory / 'review.md' for name in files):
            raise ValueError('independent_review requires review.md as an explicit deliverable')
        # An audit cannot stay current after its report or evidence changes.
        for name in REVIEW_ARTIFACTS[1:]:
            if name not in files:
                files.append(name)
        artifact_names = {str((directory / name).resolve().relative_to(directory))
                          for name in files if (directory / name).resolve().is_relative_to(directory)}
        issues = review_issues(directory, state['roles'], agent_id, artifact_names)
        if issues:
            raise ValueError('; '.join(issues))
        from review_feedback import check_feedback, load_contract, protocol
        contract = load_contract(directory)
        if protocol(state, contract):
            files.extend(name for name in check_feedback(directory, state, agent_id, contract) if name not in files)
    delivery_binding = None
    if role == 'independent_review' and status == 'complete' and (directory / 'delivery.json').exists():
        from delivery_dependencies import binding
        delivery_binding = binding(directory, state)
        files.extend(item['path'] for item in delivery_binding['dependencies'] if item['path'] not in files)
    artifacts = []
    for name in files:
        path = (directory / name).resolve()
        if not path.is_relative_to(directory) or not path.is_file():
            raise ValueError('artifact must be an existing file inside run directory')
        artifacts.append({'path': str(path.relative_to(directory)), 'sha256': digest(path)})
    if status == 'complete' and not artifacts:
        raise ValueError('complete requires at least one actual deliverable')
    if 'progress' in state:
        progress.validate_role(state, role, status, agent_id, artifacts, directory)
        protocol = state['progress'].get('debate_protocol', 0)
        if protocol >= 4 and role in progress.DEBATERS:
            from research_exchange import checkpoint_exchange
            checkpoint_exchange(directory, state['roles'], role, status, artifacts, agent_id)
        elif protocol >= 2 and role in progress.DEBATERS:
            if status == 'waiting':
                opening = progress.OPENINGS[role]
                if not (directory / opening).read_text(encoding='utf-8').strip():
                    raise ValueError(f'{opening} must be nonempty')
                checksum = next(item['sha256'] for item in artifacts if item['path'] == opening)
                if record.setdefault('opening_sha256', checksum) != checksum:
                    raise ValueError(f'{opening} changed after its first checkpoint')
            if status == 'running' and record['status'] == 'waiting':
                for side, opening in progress.OPENINGS.items():
                    other = state['roles'][side]
                    if other.get('opening_sha256') != digest(directory / opening):
                        raise ValueError('both unchanged openings are required before exchange')

        progress.event(state, progress.STATUS[status], note, role)
    if status == 'running':
        record['attempts'] += 1
    record.update(status=status, note=note)
    if delivery_binding is not None:
        record['delivery_binding'] = delivery_binding
    if agent_id:
        record['agent_id'] = agent_id
    if artifacts:
        record['artifacts'] = artifacts
    save_run(directory, state)
    return state


def inspect(directory, *, state=None):
    directory = Path(directory).resolve()
    if state is None:
        state = json.loads((directory / 'run.json').read_text(encoding='utf-8'))
    for role, record in state['roles'].items():
        issues = []
        for artifact in record['artifacts']:
            path = (directory / artifact['path']).resolve()
            if not path.is_relative_to(directory) or not path.is_file():
                issues.append('missing or outside run: ' + artifact['path'])
            elif digest(path) != artifact['sha256']:
                issues.append('changed since checkpoint: ' + artifact['path'])
        if role == 'independent_review' and record['status'] == 'complete':
            issues.extend(review_issues(directory, state['roles'], record.get('agent_id'),
                                       {artifact['path'] for artifact in record['artifacts']}))
            from review_feedback import check_feedback, load_contract, protocol
            try:
                contract = load_contract(directory)
                if protocol(state, contract):
                    required = check_feedback(directory, state, record.get('agent_id'), contract)
                    if not set(required) <= {artifact['path'] for artifact in record['artifacts']}:
                        issues.append('the independent review checkpoint must include its feedback and resolution')
            except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError) as exc:
                issues.append('invalid independent review: ' + str(exc))
        if role == 'independent_review' and record['status'] == 'complete' and (directory / 'delivery.json').exists():
            from delivery_dependencies import binding
            try:
                if record.get('delivery_binding') != binding(directory, state):
                    issues.append('delivery review missing or stale: dependency content/list or research state changed')
            except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError) as exc:
                issues.append('invalid delivery dependency: ' + str(exc))
        record['integrity_issues'] = issues
        record['resumable_complete'] = record['status'] == 'complete' and bool(record['artifacts']) and not issues
    return state


def resume_status(directory):
    """Summarize the current checkpoint and any applicable delivery gate without writing."""
    root = Path(directory).resolve()
    result = dict(run=str(root), status='BLOCKED', stage=None, gate=None, issues=[], limitations=[],
                  next_action='Restore a readable research checkpoint before continuing.')
    try:
        pause_notes = sorted(path.name for path in root.glob('PAUSED*.md')
                             if path.is_file() and not path.is_symlink())
        completed_notes = any(path.is_file() and not path.is_symlink() for path in root.glob('COMPLETED*.md'))
        run_path = root / 'run.json'
        state = {} if pause_notes and not run_path.is_file() else strict_json(run_path.read_text(encoding='utf-8'))
        dashboard = state.get('progress', {})
        stage = dashboard.get('stage', state.get('phase'))
        result['stage'] = stage
        terminal = {'complete', 'limited', 'delivered'}
        archive_complete = stage in {'completed_with_disclosed_limits', 'revision_complete_with_limits'}
        if pause_notes and not (completed_notes or archive_complete or stage in terminal):
            return dict(result, status='PAUSED', pause_notes=pause_notes,
                        next_action='Read the pause record and wait for explicit instructions to resume.')

        inspected = inspect(root, state=state)
        reviewer = inspected['roles'].get('independent_review', {})
        receipt_exists = (root / 'delivery-result.json').is_file()
        scope = state.get('review_scope')
        formal_criteria = 'review_criteria_sha256' in state or (root / CRITERIA).is_file()
        focused = scope in FOCUSED_SCOPES and (scope != 'valuation' or receipt_exists or formal_criteria)
        full = stage in {'complete', 'limited'} or ((root / 'delivery.json').is_file() and 'stage' not in dashboard)
        if stage == 'blocked':
            return dict(result, blocked_from=dashboard.get('blocked_from'),
                        issues=[record['note'] for record in inspected['roles'].values()
                                        if record['status'] == 'failed' and record.get('note')],
                        next_action=dashboard.get('next_action') or state.get('next_action') or result['next_action'])
        if focused and (stage in terminal or receipt_exists or reviewer.get('status') == 'complete'):
            decision = accept_focused(root)
            result['gate'] = 'accept-focused'
            result['limitations'] = decision.get('limitations', [])
        elif not focused and full and (stage in {'complete', 'limited'} or receipt_exists or reviewer.get('status') == 'complete'):
            from delivery_gate import accept
            decision = accept(root)
            result['gate'] = 'delivery_gate'
            result['limitations'] = [item['reason'] for item in decision['issues'] if item['severity'] == 'limitation']
        else:
            decision = None

        if decision is not None:
            if decision['status'] == 'BLOCKED':
                return dict(result, issues=decision['issues'], next_action='Resolve the gate issues and obtain any required re-review.')
            return dict(result, status=decision['status'],
                        next_action='Read or reuse the reviewed deliverables within their accepted scope.')
        issues = [f'{role}: {issue}' for role, record in inspected['roles'].items()
                  for issue in record['integrity_issues']]
        if issues:
            return dict(result, issues=issues, next_action='Restore or re-review the affected checkpoint files.')
        if stage == 'delivered' and not focused:
            from decimal import Decimal
            from delivery_dependencies import read_file
            from evidence_gate import audit
            read_file(root, 'report.md')
            ledger = read_file(root, 'evidence.json', parse_float=Decimal)[2]
            evidence = audit(ledger, run=state)
            if evidence['verdict'] == 'FAIL' or not evidence['pass_count']:
                return dict(result, issues=evidence['fail_items'] + evidence['incomplete_items'],
                            next_action='Resolve the failed evidence claims before delivering the report.')
            gaps = [f"{item.get('id')}: {item.get('label') or item.get('reason')}"
                    if item.get('label') else f"{item.get('id')}: {item.get('reason')}"
                    for item in evidence.get('incomplete_items', [])]
            audit_path = 'evidence-audit.json' if (root / 'evidence-audit.json').is_file() else 'evidence.json'
            return dict(
                result,
                status='DELIVERED',
                gate='evidence_gate',
                report='report.md',
                evidence_audit={
                    'path': audit_path,
                    'verdict': evidence['verdict'],
                    'pass_count': evidence['pass_count'],
                    'fail_count': evidence['fail_count'],
                    'incomplete_count': evidence['incomplete_count'],
                },
                limitations=gaps,
                next_action=dashboard.get('next_action') or state.get('next_action')
                or 'Read or reuse the delivered report and track the registered change triggers.',
            )
        if reviewer.get('resumable_complete') and 'stage' not in dashboard and not focused:
            return dict(result, status='REVIEWED_ARCHIVE', next_action='Read the original review and its stated scope.')
        return dict(result, status='IN_PROGRESS',
                    next_action=dashboard.get('next_action') or state.get('next_action')
                    or 'Check the applicable roles and outstanding work before resuming.')
    except (OSError, ValueError, KeyError, TypeError, AttributeError, SyntaxError, ArithmeticError,
            IndexError, RecursionError) as exc:
        return dict(result, issues=[str(exc)])


def accept_focused(directory):
    """Read-only decision against the initiated criteria and current review and ledger."""
    from decimal import Decimal
    from delivery_dependencies import read_file, strings
    from evidence_gate import audit
    from review_feedback import focused_criteria

    directory = Path(directory).resolve()
    result = {'status': 'BLOCKED', 'exit_code': 1, 'run': str(directory), 'issues': []}
    try:
        state_digest = digest(directory / 'run.json')
        state = inspect(directory)
        if state.get('review_scope') not in FOCUSED_SCOPES or 'review_criteria_sha256' not in state:
            raise ValueError('initialize a formal focused run with its review scope and criteria')
        focused_criteria(directory, state)
        reviewer = state['roles']['independent_review']
        if not reviewer['resumable_complete']:
            result['issues'] = reviewer['integrity_issues'] or ['current independent review checkpoint is missing']
            return result
        final = read_file(directory, 'review.json')[2]
        ledger = read_file(directory, 'evidence.json', parse_float=Decimal)[2]
        evidence = audit(ledger, run=state)
        result['evidence_verdict'] = evidence['verdict']
        if evidence['verdict'] == 'FAIL':
            result['issues'] = evidence['fail_items'] + evidence['incomplete_items']
            return result
        if evidence['verdict'] == 'INCOMPLETE':
            missing = {item.get('id') for item in evidence['incomplete_items']}
            if (final['decision'] != 'LIMITED' or not evidence['pass_count']
                    or missing != set(strings(final.get('unverified_claims', []),
                                              'unverified focused claims', nonempty=False))):
                result['issues'] = evidence['incomplete_items']
                return result
        if state['review_scope'] == 'valuation':
            from delivery_gate import check_valuation_methods
            check_valuation_methods(directory, state, ledger,
                                    {row['id'] for row in evidence['pass_items']}, minimum_version=2)
        if (state_digest != digest(directory / 'run.json')
                or any(digest(directory / item['path']) != item['sha256'] for item in reviewer['artifacts'])):
            raise ValueError('research files changed during focused acceptance; rerun on the final version')
        result.update(status=final['decision'], exit_code=0 if final['decision'] == 'COMPLETE' else 2,
                      reviewer_id=reviewer['agent_id'], evaluations=final['evaluations'],
                      limitations=final.get('acknowledged_limitations', []),
                      reviewed_files=final['reviewed_files'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, SyntaxError, ArithmeticError) as exc:
        result['issues'].append(str(exc))
    return result


def save_run(directory, state):
    save(directory / 'run.json', state)
    if 'progress' in state:
        progress.write_dashboard(directory, state)


def update_progress(directory, action, *, note='', question='', next_action='', stage=None,
                    role=None, display_timezone='UTC'):
    directory = Path(directory).resolve()
    with run_write_lock(directory):
        return _update_progress(directory, action, note, question, next_action, stage, role, display_timezone)


def _update_progress(directory, action, note, question, next_action, stage, role, display_timezone):
    state = json.loads((directory / 'run.json').read_text(encoding='utf-8'))
    if action == 'start':
        progress.start(state, question, next_action, display_timezone)
    elif action == 'stage':
        if stage in {'complete', 'limited'}:
            from delivery_gate import accept
            result = accept(directory)
            if result['status'].lower() != stage:
                raise ValueError('delivery gate returned ' + result['status'])
        if stage == 'delivered':
            from decimal import Decimal
            from delivery_dependencies import read_file
            from evidence_gate import audit
            read_file(directory, 'report.md')
            ledger = read_file(directory, 'evidence.json', parse_float=Decimal)[2]
            evidence = audit(ledger, run=state)
            if evidence['verdict'] == 'FAIL' or not evidence['pass_count']:
                raise ValueError('delivered stage requires audited evidence with zero failures')
            gaps = [f"{item.get('id')}: {item.get('label') or item.get('reason')}"
                    if item.get('label') else f"{item.get('id')}: {item.get('reason')}"
                    for item in evidence.get('incomplete_items', [])]
            state['delivery_summary'] = {
                'status': 'DELIVERED',
                'report': 'report.md',
                'evidence_audit': 'evidence-audit.json' if (directory / 'evidence-audit.json').is_file() else 'evidence.json',
                'evidence_verdict': evidence['verdict'],
                'pass_count': evidence['pass_count'],
                'fail_count': evidence['fail_count'],
                'incomplete_count': evidence['incomplete_count'],
                'disclosure_gaps': gaps,
            }
        if stage == 'debate' and state['progress'].get('debate_protocol', 0) >= 2:
            from delivery_dependencies import read_file
            data, _, _ = read_file(directory, progress.DEBATE_BASIS)
            checksum = hashlib.sha256(data).hexdigest()
            previous = state['progress'].setdefault('debate_basis_sha256', checksum)
            if checksum != previous:
                raise ValueError('debate-basis.md changed after the debate began')
        if stage == 'review':
            from delivery_dependencies import read_file
            for name in progress.REVIEW_OUTPUTS:
                read_file(directory, name)
            if state['progress'].get('debate_protocol', 0) >= 2:
                from research_debate import preflight_debate
                preflight_debate(directory, state)
        progress.set_stage(state, inspect(directory), stage, note, next_action)
    elif action == 'event':
        if state['progress']['stage'] in {'blocked', 'complete', 'limited', 'delivered'}:
            raise ValueError('resume an active stage before recording research events')
        if role and state['roles'][role]['status'] != 'running':
            raise ValueError('role updates require a running checkpoint')
        if role:
            state['roles'][role]['note'] = note.strip()
        progress.event(state, '研究更新', note, role)
        if question.strip():
            state['progress']['question'] = question.strip()
        if next_action.strip():
            state['progress']['next_action'] = next_action.strip()
            state['next_action'] = next_action.strip()
    elif action == 'render':
        progress.write_dashboard(directory, state)
        return directory / 'progress.html'
    save_run(directory, state)
    return directory / 'progress.html'



def add_learning_parser(commands):
    learn = commands.add_parser('graph-learn', help='checkpoint a local learning exercise through LangGraph')
    learn.add_argument('action', choices=('init', 'start', 'submit', 'resume'))
    learn.add_argument('--run', required=True)
    learn.add_argument('--stage')
    learn.add_argument('--role')
    learn.add_argument('--agent')
    learn.add_argument('--note')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    add_learning_parser(commands)
    init = commands.add_parser('init')
    for field in ('root', 'company', 'symbol', 'date'):
        init.add_argument('--' + field, required=True)
    init.add_argument('--evidence-cutoff', help='exact historical cutoff with timezone')
    init.add_argument('--cik', help='SEC issuer identifier for matching earlier studies')
    init.add_argument('--review-scope', choices=FOCUSED_SCOPES, help='formal focused research scope')
    init.add_argument('--review-criteria', type=Path, help='JSON acceptance criteria frozen at initiation')
    snapshot = commands.add_parser('review-snapshot', help='print current file digests for the independent reviewer')
    snapshot.add_argument('--run', required=True)
    update = commands.add_parser('checkpoint')
    update.add_argument('--run', required=True)
    update.add_argument('--role', choices=progress.TEAM, required=True)
    update.add_argument('--status', choices=tuple(key for key in progress.STATUS if key != 'queued'), required=True)
    update.add_argument('--file', action='append', default=[])
    update.add_argument('--note', required=True)
    update.add_argument('--agent-id')
    resume = commands.add_parser('resume')
    resume.add_argument('--run', required=True)
    resume.add_argument('--status', action='store_true', help='summarize the checkpoint and verify applicable delivery status')
    accept = commands.add_parser('accept-focused', help='check the current focused study for formal delivery')
    accept.add_argument('--run', required=True)
    handoff = commands.add_parser('debate-ready', help='check what can be shared before contacting a debater')
    handoff.add_argument('--run', required=True)
    handoff.add_argument('--role', choices=progress.DEBATERS, required=True)
    replay = commands.add_parser('graph-replay', help='replay saved research with LangGraph')
    replay.add_argument('--output', required=True)
    source = replay.add_mutually_exclusive_group(required=True)
    source.add_argument('--source')
    source.add_argument('--resume', action='store_true')
    replay.add_argument('--pause-before-review', action='store_true')
    live = commands.add_parser('graph-debate', help='dispatch the live debate through LangGraph')
    live.add_argument('--run', required=True)
    live.add_argument('--resume', action='store_true')
    live.add_argument('--pause-after-replies', action='store_true')
    live.add_argument('--effort', choices=('low', 'medium', 'high'), help='Codex worker reasoning effort (default: medium)')
    live.add_argument('--timeout', type=int, help='per-turn worker timeout in seconds (default: 180)')
    conditions = commands.add_parser('debate-conditions', help='save original operating tests for material disputes')
    conditions.add_argument('--run', required=True)
    conditions.add_argument('--input', required=True)
    revisit = commands.add_parser('debate-revisit', help='read or revisit earlier operating tests for this issuer')
    revisit.add_argument('--run', required=True)
    revisit.add_argument('--history', required=True, help='root of the saved company research')
    revisit.add_argument('--observations', help='JSON observations from the current company or earnings update')
    for action in ('start', 'stage', 'event', 'render'):
        view = commands.add_parser('progress-' + action)
        view.add_argument('--run', required=True)
        if action in {'start', 'event'}:
            view.add_argument('--question', required=action == 'start', default='')
        if action in {'start', 'stage', 'event'}:
            view.add_argument('--next', required=action != 'event', default='')
        if action in {'stage', 'event'}:
            view.add_argument('--note', required=True)
        if action == 'start':
            view.add_argument('--timezone', default='UTC')
        if action == 'stage':
            view.add_argument('--stage', choices=tuple(progress.STAGES), required=True)
        if action == 'event':
            view.add_argument('--role', choices=progress.TEAM)
    args = parser.parse_args()
    try:
        if args.command == 'init':
            print(initialize(args.root, args.company, args.symbol, args.date,
                             evidence_cutoff=args.evidence_cutoff, cik=args.cik, review_scope=args.review_scope,
                             review_criteria=args.review_criteria))
        elif args.command == 'accept-focused':
            result = accept_focused(args.run)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            raise SystemExit(result['exit_code'])
        elif args.command == 'review-snapshot':
            from delivery_dependencies import read_file
            from review_feedback import load_contract, review_snapshot
            directory = Path(args.run).resolve()
            state = read_file(directory, 'run.json')[2]
            print(json.dumps(review_snapshot(directory, state, load_contract(directory)), ensure_ascii=False, indent=2))
        elif args.command == 'debate-ready':
            from research_exchange import ready
            directory = Path(args.run).resolve()
            state = json.loads((directory / 'run.json').read_text(encoding='utf-8'))
            if state['progress']['stage'] != 'debate' or state['progress'].get('debate_protocol', 0) < 4:
                raise ValueError('debate-ready requires an active debate with protocol 4 or later')
            print(ready(directory, state['roles'], args.role))
        elif args.command == 'graph-learn':
            try:
                from research_learning import run_learning
            except ModuleNotFoundError as exc:
                if exc.name not in {'langgraph', 'langgraph.checkpoint.sqlite'}:
                    raise
                raise ValueError('Install dependencies from references/langgraph-requirements.txt') from exc
            result = run_learning(args.run, args.action, stage=args.stage, role=args.role,
                                  agent=args.agent, note=args.note)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'graph-replay':
            try:
                from research_graph import replay_run
            except ModuleNotFoundError as exc:
                if exc.name not in {'langgraph', 'langgraph.checkpoint.sqlite'}:
                    raise
                raise ValueError('Install the optional dependencies from references/langgraph-requirements.txt') from exc
            if args.resume and args.pause_before_review:
                raise ValueError('--pause-before-review is set when starting a replay')
            result = replay_run(args.output, args.source, args.pause_before_review)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result['status'] == 'BLOCKED':
                raise SystemExit(1)
        elif args.command == 'graph-debate':
            try:
                from research_live_debate import run_live_debate
            except ModuleNotFoundError as exc:
                if exc.name not in {'langgraph', 'langgraph.checkpoint.sqlite'}:
                    raise
                raise ValueError('Install dependencies from references/langgraph-requirements.txt') from exc
            result = run_live_debate(args.run, resume=args.resume, pause_after_replies=args.pause_after_replies,
                                     effort=args.effort, timeout=args.timeout)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result['status'] == 'BLOCKED':
                raise SystemExit(1)
        elif args.command in {'debate-conditions', 'debate-revisit'}:
            from research_conditions import record_conditions, revisit_conditions
            if args.command == 'debate-conditions':
                result = record_conditions(args.run, args.input)
            else:
                result = revisit_conditions(args.run, args.history, args.observations)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command.startswith('progress-'):
            print(update_progress(
                args.run, args.command.removeprefix('progress-'), note=getattr(args, 'note', ''),
                question=getattr(args, 'question', ''), next_action=getattr(args, 'next', ''),
                stage=getattr(args, 'stage', None), role=getattr(args, 'role', None),
                display_timezone=getattr(args, 'timezone', 'UTC'),
            ))
        else:
            if args.command == 'resume':
                result = resume_status(args.run) if args.status else inspect(args.run)
            else:
                result = checkpoint(args.run, args.role, args.status, args.file, args.note, args.agent_id)
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, SyntaxError, ArithmeticError, ZoneInfoNotFoundError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
