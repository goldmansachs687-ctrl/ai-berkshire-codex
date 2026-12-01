"""Freeze material debate tests and evaluate them against later operating evidence."""
from contextlib import closing
from datetime import date, datetime, time
import operator
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from audit_core import number
from delivery_dependencies import dependency_name, fingerprint, read_file, strict_json
from evidence_gate import availability_issue, evidence_cutoff, timestamp
from research_exchange import REPLIES, by_dispute, final_positions, replies, text_fields
from research_run import inspect, save

CONDITIONS = 'debate-conditions.json'
REVISITS = 'debate-revisit.json'
OPERATORS = {'>=': operator.ge, '>': operator.gt, '<=': operator.le,
             '<': operator.lt, '==': operator.eq}
MARKET_METRIC = re.compile(r'price|share.?return|stock.?return|benchmark|total.?shareholder.?return|股价|股东回报|市值|涨跌', re.I)


def as_date(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('use YYYY-MM-DD for dates')
    return parsed


def run_info(root, run=None):
    if run is None:
        run = read_file(root, 'run.json')[2]
    ledger = read_file(root, 'evidence.json')[2] if (root / 'evidence.json').is_file() else {}
    cutoff = evidence_cutoff(ledger, run)
    return dict(company=run['company'], symbol=run['symbol'], cik=run.get('cik'),
                as_of=as_date(run['as_of']).isoformat(),
                evidence_cutoff=cutoff.isoformat() if cutoff else None)


def source_text(root, row):
    text_fields(row, ('source', 'locator'))
    url = urlsplit(row['source'])
    if url.scheme and (url.scheme not in {'https', 'http'} or not url.hostname or any(c.isspace() for c in row['source'])):
        raise ValueError('condition source must be a public HTTP(S) URL or a local artifact')
    artifact = row.get('local_file', row['source'] if not url.scheme else None)
    result = {key: row[key] for key in ('source', 'locator')}
    if artifact is not None:
        read_file(root, artifact)
        result['local_file'] = artifact
    return result


def parallel_inputs(dispute):
    inputs = dispute.get('side_inputs')
    if not isinstance(inputs, dict) or set(inputs) != {'bull', 'bear'} or 'adopted_input' in dispute:
        raise ValueError('parallel views require both side inputs and no adopted input')
    return {side: None if value is None else str(number(value)) for side, value in inputs.items()}


def conditions_from(root, rows):
    state = read_file(root, 'run.json')[2]
    info = run_info(root, state)
    challenge_name = (read_file(root, 'delivery.json')[2]['challenges'] if (root / 'delivery.json').is_file()
                      else 'challenges.json')
    challenge = read_file(root, challenge_name)[2]
    disputes = {}
    for row in challenge['disagreements']:
        if row['material'] is True:
            if row['id'] in disputes:
                raise ValueError('duplicate material debate dispute: ' + row['id'])
            disputes[row['id']] = row
    indexed = by_dispute(rows, ('parameter', 'period', 'metric', 'unit', 'observation_period', 'measurement_basis',
                                'period_end', 'deadline', 'operator', 'if_met'))
    if indexed.keys() != disputes.keys():
        raise ValueError('record exactly one operating test for each material dispute')
    original = {role: replies(root, role) for role, name in REPLIES.items() if (root / name).is_file()}
    positions = read_file(root, 'debate-positions.json')[2] if (root / 'debate-positions.json').is_file() else {}
    if state.get('progress', {}).get('debate_protocol', 0) >= 6:
        brief = read_file(root, 'debate-brief.json')[2]
        issues = by_dispute(brief['issues'], ('driver', 'period', 'unit'))
        if not disputes.keys() <= positions.keys() or positions != final_positions(root, issues, state['roles']):
            raise ValueError('final model positions must match both original submissions')
    conditions = []
    for key, row in sorted(indexed.items()):
        dispute = disputes[key]
        if key in positions and dispute['verdict'] != 'parallel':
            raise ValueError('register both debaters independently for this research: ' + key)
        if row['parameter'] != dispute['driver']:
            raise ValueError('condition must use the ruled model driver: ' + key)
        if dispute['verdict'] not in {'update', 'retain', 'unresolved', 'parallel'}:
            raise ValueError('condition needs a recorded valuation ruling: ' + key)
        if row.get('metric_kind') != 'operating' or MARKET_METRIC.search(row['metric']):
            raise ValueError('conditions require an operating metric: ' + key)
        if row['operator'] not in OPERATORS:
            raise ValueError('unsupported operating threshold comparator: ' + key)
        if not as_date(info['as_of']) < as_date(row['period_end']) <= as_date(row['deadline']):
            raise ValueError('observation period end and deadline must follow the original cutoff: ' + key)
        item = {name: row[name] for name in ('parameter', 'period', 'metric', 'unit', 'observation_period', 'measurement_basis',
                                            'period_end', 'deadline', 'operator', 'if_met', 'metric_kind')}
        item.update(dispute_id=key, threshold=str(number(row['threshold'])),
                    source=source_text(root, row['evidence']), verdict=dispute['verdict'],
                    rationale=dispute.get('decisive_evidence', ''),
                    original_predictions={
                        side: original[role][key]['position_after'] if role in original else dispute[side]
                        for side, role in zip(('bull', 'bear'), REPLIES)
                    })
        if dispute['verdict'] == 'parallel':
            text_fields(row, ('if_not_met', 'if_missing'))
            item.update(side_inputs=parallel_inputs(dispute), if_not_met=row['if_not_met'], if_missing=row['if_missing'])
            if key in positions:
                final = positions[key]
                if (final['driver'], final['comparison_period']) != (row['parameter'], row['period']):
                    raise ValueError('condition must identify the agreed model driver and comparison period: ' + key)
                for side, value in item['side_inputs'].items():
                    view = final[side]
                    text_fields(view, ('period',))
                    if view['gap']:
                        if value is not None:
                            raise ValueError('missing debater estimate cannot supply a modeled input: ' + key)
                    elif value is None or not number(view['low']) <= number(value) <= number(view['high']):
                        raise ValueError('representative input is outside the debater range: ' + key)
                    elif view['period'] != row['period']:
                        mapping = dispute.get('period_mapping', {})
                        text_fields(mapping, (side,))
                        item.setdefault('period_mapping', {})[side] = mapping[side]
                item['final_positions'] = {side: final[side] for side in ('bull', 'bear')}
            elif None in item['side_inputs'].values():
                raise ValueError('missing model input needs the original debater evidence gap: ' + key)
        else:
            item['adopted_input'] = str(number(dispute['adopted_input']))
        conditions.append(item)
    return dict(schema_version=1, origin_id=root.name, origin=info, conditions=conditions)


def record_conditions(directory, input_path):
    root = Path(directory).resolve()
    rows = strict_json(Path(input_path).read_text(encoding='utf-8'), parse_float=str)
    result = conditions_from(root, rows)
    path = root / dependency_name(root, CONDITIONS)
    with closing(sqlite3.connect(root / '.debate-conditions.lock')) as lock:
        lock.execute('BEGIN IMMEDIATE')
        if path.exists():
            if read_file(root, CONDITIONS)[2] != result:
                raise ValueError('original debate conditions are frozen; record a new research update')
        else:
            save(path, result)
    return result


def verify_conditions(root, dispute_results):
    saved = read_file(root, CONDITIONS)[2]
    if (saved.get('schema_version') != 1 or saved['origin_id'] != root.name
            or saved['origin'] != run_info(root)):
        raise ValueError('debate conditions do not match the original issuer and cutoff')
    indexed = by_dispute(saved['conditions'], ('parameter', 'period', 'metric'))
    if indexed.keys() != {item['id'] for item in dispute_results}:
        raise ValueError('operating tests must cover every material dispute')
    rows = []
    for item in dispute_results:
        row = indexed[item['id']]
        if row['parameter'] != item['driver'] or row['verdict'] != item['verdict']:
            raise ValueError('frozen condition differs from the recomputed ruling: ' + item['id'])
        if item['verdict'] == 'parallel':
            if parallel_inputs(row) != parallel_inputs(item):
                raise ValueError('frozen condition differs from the independent model inputs: ' + item['id'])
        elif number(row['adopted_input']) != number(item['adopted_input']):
            raise ValueError('frozen condition differs from the recomputed ruling: ' + item['id'])
        rows.append(dict(row, evidence=row['source']))
    if conditions_from(root, rows)['conditions'] != saved['conditions']:
        raise ValueError('debate conditions differ from the original predictions or definitions')


def same_issuer(a, b):
    if a['cik'] and b['cik']:
        return int(a['cik']) == int(b['cik'])
    def symbols(item):
        return {re.sub(r'\.US$', '', symbol.strip()) for symbol in item['symbol'].upper().split('/')}
    def company(item):
        return ' '.join(item['company'].casefold().split())
    return bool(symbols(a) & symbols(b)) and company(a) == company(b)


def later(new, old):
    if new['evidence_cutoff'] and old['evidence_cutoff']:
        return timestamp(new['evidence_cutoff'], 'new cutoff') > timestamp(old['evidence_cutoff'], 'old cutoff')
    return new['as_of'] > old['as_of']


def reviewed_history(root, state, artifact):
    # Modern full runs record proposed conditions and observations before final review.
    progress = state.get('progress', {})
    if progress.get('debate_protocol', 0) < 5 or (progress.get('debate_protocol', 0) >= 6
                                                   and progress.get('stage') == 'delivered'):
        return True
    review = inspect(root)['roles']['independent_review']
    return review['resumable_complete'] and any(row['path'] == artifact for row in review['artifacts'])


def available_conditions(root, history, current):
    result = {}
    for path in sorted(history.rglob(CONDITIONS)):
        prior = path.parent
        if prior == root or path.is_symlink() or prior.is_symlink() or not (prior / 'run.json').is_file():
            continue
        state = read_file(prior, 'run.json')[2]
        origin = run_info(prior, state)
        if (not same_issuer(current, origin) or not later(current, origin)
                or not reviewed_history(prior, state, CONDITIONS)):
            continue
        saved = read_file(prior, CONDITIONS)[2]
        if saved.get('schema_version') != 1 or saved['origin_id'] != prior.name or saved['origin'] != origin:
            raise ValueError('saved debate conditions do not match their original run: ' + prior.name)
        for row in saved['conditions']:
            key = f"{saved['origin_id']}/{row['dispute_id']}"
            condition = dict(row, source=dict(row['source']))
            if 'local_file' in condition['source']:
                condition['source']['origin_file'] = condition['source'].pop('local_file')
            entry = dict(condition_id=key, origin=origin, condition=condition,
                         condition_sha256=fingerprint(dict(origin=origin, condition=row)))
            if key in result and result[key] != entry:
                raise ValueError('conflicting saved copies of condition: ' + key)
            result[key] = entry
    return result


def prior_observations(root, history, current, conditions):
    results = {}
    for path in sorted(history.rglob(REVISITS)):
        if path.parent == root or path.is_symlink() or path.parent.is_symlink() or not (path.parent / 'run.json').is_file():
            continue
        state = read_file(path.parent, 'run.json')[2]
        previous = run_info(path.parent, state)
        if (not same_issuer(current, previous) or not later(current, previous)
                or not reviewed_history(path.parent, state, REVISITS)):
            continue
        for row in read_file(path.parent, REVISITS)[2]['observations']:
            entry = conditions.get(row['condition_id'])
            if (entry and row['condition_sha256'] == entry['condition_sha256']
                    and (row['as_of'], row['evidence_cutoff']) == (previous['as_of'], previous['evidence_cutoff'])):
                key = (row['condition_id'], row['as_of'], row['evidence_cutoff'])
                if key in results and results[key] != row:
                    raise ValueError('conflicting prior observation: ' + row['condition_id'])
                results[key] = row
    return list(results.values())


def observation_result(root, current, entry, observation):
    test = entry['condition']
    today = as_date(current['as_of'])
    text_fields(observation, ('assumption_impact',))
    record = dict(entry, as_of=current['as_of'], evidence_cutoff=current['evidence_cutoff'],
                  assumption_impact=observation['assumption_impact'])
    if observation.get('value') is None:
        if today < as_date(test['deadline']):
            return dict(record, status='not_due', observation=None)
        text_fields(observation, ('reason',))
        attempted = source_text(root, observation['evidence'])
        validate_timing(current, entry, observation)
        return dict(record, status='insufficient_disclosure', observation=dict(
            value=None, evidence=attempted, reason=observation['reason'],
            available_at=observation['available_at'], availability_basis=observation['availability_basis'],
            availability_locator=observation['availability_locator']))
    if today < as_date(test['period_end']):
        raise ValueError('observation predates the end of the agreed measurement period')
    for key in ('metric', 'unit', 'observation_period', 'measurement_basis'):
        if observation.get(key) != test[key]:
            raise ValueError('observation must match original ' + key)
    evidence = source_text(root, observation['evidence'])
    validate_timing(current, entry, observation)
    value = number(observation['value'])
    status = 'met' if OPERATORS[test['operator']](value, number(test['threshold'])) else 'not_met'
    return dict(record, status=status, observation=dict(value=str(value), evidence=evidence,
                available_at=observation['available_at'], availability_basis=observation['availability_basis'],
                availability_locator=observation['availability_locator']))


def validate_timing(current, entry, observation):
    today = as_date(current['as_of'])
    when = timestamp(observation['available_at'], 'observation available_at')
    original = entry['origin']
    if original['evidence_cutoff']:
        new_source = when > timestamp(original['evidence_cutoff'], 'original evidence cutoff')
    else:
        new_source = when.date() > as_date(original['as_of'])
    if current['evidence_cutoff']:
        cutoff = timestamp(current['evidence_cutoff'], 'current evidence cutoff')
    else:
        cutoff = datetime.combine(today, time.max, tzinfo=when.tzinfo)
    timing = availability_issue(observation, cutoff)
    if not new_source or timing or when.date() < as_date(entry['condition']['period_end']):
        raise ValueError('observation needs public evidence after the original cutoff and measurement period, by the current cutoff')


def revisit_conditions(directory, history, input_path=None):
    root = Path(directory).resolve()
    history = Path(history).resolve()
    if not history.is_dir():
        raise ValueError('company history must be an existing research directory')
    current = run_info(root)
    conditions = available_conditions(root, history, current)
    if input_path is None:
        observations = read_file(root, REVISITS)[2]['observations'] if (root / REVISITS).is_file() else []
        return dict(conditions=list(conditions.values()), observations=observations,
                    prior_observations=prior_observations(root, history, current, conditions) if conditions else [])
    data = strict_json(Path(input_path).read_text(encoding='utf-8'), parse_float=str)
    observations = by_dispute([dict(row, dispute_id=row['condition_id']) for row in data],
                              ('assumption_impact',))
    if not observations.keys() <= conditions.keys():
        raise ValueError('observations must reference a prior condition for this issuer')
    rows = [observation_result(root, current, conditions[key], row) for key, row in observations.items()]
    path = root / dependency_name(root, REVISITS)
    with closing(sqlite3.connect(root / '.debate-revisit.lock')) as lock:
        lock.execute('BEGIN IMMEDIATE')
        previous = read_file(root, REVISITS)[2]['observations'] if path.exists() else []
        entries = {(row['condition_id'], row['as_of'], row['evidence_cutoff']): row for row in previous}
        for row in rows:
            key = (row['condition_id'], row['as_of'], row['evidence_cutoff'])
            if key in entries and entries[key] != row:
                raise ValueError('an observation already exists for this condition and cutoff')
            entries[key] = row
        result = dict(schema_version=1, observations=list(entries.values()))
        if list(entries.values()) != previous:
            save(path, result)
    return result
