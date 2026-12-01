"""Validate an explicit evidence ledger; never infer full coverage from Markdown."""
import argparse
import json
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from audit_core import evaluate
from delivery_dependencies import read_file, strict_json


def timestamp(value, field):
    if not isinstance(value, str) or not re.fullmatch(
        r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:[0-5]\d)', value
    ) or value.endswith('-00:00'):
        raise ValueError(f'{field} requires an ISO 8601 timestamp with seconds and timezone')
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError(f'{field} has an invalid timestamp') from exc


def research_cutoff(value, date):
    cutoff = timestamp(value, 'run evidence_cutoff')
    if cutoff.date().isoformat() != date:
        raise ValueError('evidence cutoff date in its declared timezone must match run as_of')
    return cutoff


def evidence_cutoff(ledger, run=None):
    cutoff = timestamp(ledger['as_of'], 'as_of') if 'as_of' in ledger else None
    if run is None:
        return cutoff
    if 'evidence_cutoff' in run:
        expected = research_cutoff(run['evidence_cutoff'], run.get('as_of'))
        if cutoff != expected:
            raise ValueError('evidence ledger cutoff must match run evidence_cutoff')
    elif cutoff is not None and cutoff.date().isoformat() != run.get('as_of'):
        raise ValueError('legacy evidence ledger cutoff date must match run as_of')
    return cutoff


def availability_issue(observation, cutoff):
    try:
        observed = timestamp(observation.get('available_at'), 'observation available_at')
    except ValueError as exc:
        return 'missing', str(exc)
    basis = observation.get('availability_basis')
    locator = observation.get('availability_locator')
    if not isinstance(locator, str) or not locator.strip():
        return 'missing', 'observation lacks availability_locator'
    if basis == 'sec_acceptance':
        if observed > cutoff:
            return 'failed', 'cited EDGAR filing was accepted after as_of'
        return 'missing', 'EDGAR acceptance alone does not establish public availability'
    if basis == 'public_release':
        if observed > cutoff:
            return 'failed', 'observation became available after as_of'
        return None
    if basis in ('public_capture', 'public_release_by'):
        if observed > cutoff:
            return 'missing', 'public availability by as_of is not established'
        return None
    return 'missing', 'observation lacks a recognized availability_basis'


def audit(ledger, *, run=None):
    if not isinstance(ledger, dict):
        raise ValueError('ledger must be an object')
    required = ledger.get('required_claims')
    claims = ledger.get('claims')
    if not isinstance(required, list) or not required or not all(isinstance(x, str) and x for x in required):
        raise ValueError('required_claims must be a nonempty list of claim IDs')
    if not isinstance(claims, list):
        raise ValueError('claims must be an array')
    cutoff = evidence_cutoff(ledger, run)
    missing = []
    time_failed = []
    rows = []
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError('claim must be an object')
        row = dict(claim)
        if claim.get('kind', 'fact') in ('fact', 'derived'):
            for key in ('metric', 'unit', 'currency', 'period', 'basis'):
                if not isinstance(claim.get(key), str) or not claim[key].strip():
                    missing.append({'id': claim.get('id'), 'reason': f'missing {key}'})
            observations = claim.get('observations', [])
            if not isinstance(observations, list) or len(observations) > 2:
                raise ValueError('observations must be an array with at most two normalized records')
            # Do not accept legacy fetched_* fields as a bypass of source metadata.
            for key in ('fetched_value', 'fetched_value2', 'fetched_source', 'fetched_source2',
                        'origin_group', 'origin_group2', 'fetched_source_sha256', 'fetched_source_sha2562'):
                row.pop(key, None)
            for index, obs in enumerate(observations):
                if not isinstance(obs, dict):
                    raise ValueError('observation must be an object')
                suffix = '' if index == 0 else '2'
                for key in ('source', 'locator', 'accessed_at', 'origin_group'):
                    if not isinstance(obs.get(key), str) or not obs[key].strip():
                        missing.append({'id': claim.get('id'), 'reason': f'observation lacks {key}'})
                for key in ('metric', 'unit', 'currency', 'period', 'basis'):
                    if obs.get(key) != claim.get(key):
                        missing.append({'id': claim.get('id'), 'reason': f'observation {key} not normalized to claim'})
                if cutoff is not None and obs.get('value') is not None:
                    issue = availability_issue(obs, cutoff)
                    if issue is not None:
                        status, reason = issue
                        record = dict(id=claim.get('id'), observation=index + 1, source=obs.get('source'),
                                      reason=reason, availability_basis=obs.get('availability_basis'),
                                      available_at=obs.get('available_at'), as_of=ledger['as_of'])
                        (time_failed if status == 'failed' else missing).append(record)
                if claim.get('kind') == 'derived' and not obs.get('calculation'):
                    missing.append({'id': claim.get('id'), 'reason': 'derived claim lacks source-to-result calculation'})
                row['fetched_value' + suffix] = obs.get('value')
                row['fetched_source' + suffix] = obs.get('source')
                row['origin_group' + suffix] = obs.get('origin_group')
                if 'source_sha256' in obs:
                    digest = obs['source_sha256']
                    if not isinstance(digest, str) or not re.fullmatch('[0-9a-fA-F]{64}', digest):
                        missing.append({'id': claim.get('id'), 'reason': 'invalid source_sha256'})
                    else:
                        row['fetched_source_sha256' + suffix] = digest
        rows.append(row)
    result = evaluate(rows, required)
    if cutoff is not None:
        result['as_of'] = ledger['as_of']
    flagged_ids = {item['id'] for item in missing + time_failed if isinstance(item['id'], (str, int))}
    result['pass_items'] = [item for item in result['pass_items'] if item['id'] not in flagged_ids]
    result['pass_count'] = len(result['pass_items'])
    result['fail_items'].extend(time_failed)
    result['fail_count'] += len(time_failed)
    if time_failed:
        result['verdict'] = 'FAIL'
    result['incomplete_items'].extend(missing)
    result['incomplete_count'] += len(missing)
    if missing and result['verdict'] == 'PASS':
        result['verdict'] = 'INCOMPLETE'
    result['scope'] = 'declared critical claims and supplied provenance; not source authenticity or full-report approval'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', required=True)
    parser.add_argument('--output')
    args = parser.parse_args()
    try:
        ledger = Path(args.ledger)
        directory = ledger.parent.resolve()
        state_path = directory / 'run.json'
        run = None
        if state_path.exists() or state_path.is_symlink():
            _, _, run = read_file(directory, 'run.json')
            if not isinstance(run, dict):
                raise ValueError('run.json must be an object')
        result = audit(strict_json(ledger.read_text(encoding='utf-8'), parse_float=Decimal), run=run)
        output = json.dumps(result, ensure_ascii=False, indent=2, default=str)
        if args.output:
            with open(args.output, 'w', encoding='utf-8') as handle:
                handle.write(output + '\n')
        print(output)
        return {'PASS': 0, 'FAIL': 1, 'INCOMPLETE': 2}[result['verdict']]
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({'verdict': 'INCOMPLETE', 'error': str(exc)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
