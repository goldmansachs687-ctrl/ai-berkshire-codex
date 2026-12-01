"""Compare two evidence ledgers for the same recorded research security."""

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal, localcontext
import json
from pathlib import Path

from audit_core import number, source_identity
from delivery_dependencies import read_file
from evidence_gate import audit, evidence_cutoff

DIMENSIONS = ('metric', 'unit', 'currency', 'period', 'basis')
FACT_KINDS = ('fact', 'derived')


def claims_by_id(ledger):
    claims = {}
    for claim in ledger.get('claims', ()):
        identifier = claim.get('id')
        if (not isinstance(identifier, (str, int)) or isinstance(identifier, bool)
                or identifier == '' or identifier in claims):
            raise ValueError('each snapshot needs unique nonempty claim IDs')
        claims[identifier] = claim
    return claims


def observed_values(claim):
    observations = set()
    for item in claim.get('observations', []):
        if item.get('value') is None:
            continue
        source = (source_identity(item['source']), item['locator'].strip(),
                  item['origin_group'].strip().casefold(), item.get('source_sha256', '').lower())
        observations.add((source, number(item['value'])))
    return sorted(observations)


def source_versions(sources):
    versions = {}
    for source in sources:
        digests = versions.setdefault(source[:-1], set())
        if source[-1]:
            digests.add(source[-1])
    return versions


def sources_changed(before, after):
    old, new = source_versions(before), source_versions(after)
    if old.keys() != new.keys():
        return True
    return any(old[key] and new[key] and old[key] != new[key] for key in old)


def compare_claim(before, after, before_passed, after_passed):
    old_kind, new_kind = (claim.get('kind', 'fact') for claim in (before, after))
    if old_kind != new_kind:
        return dict(status='scope_changed', fields=['kind'])
    if old_kind == 'judgment':
        return dict(status='qualitative_review')
    dimensions_changed = [key for key in DIMENSIONS if before.get(key) != after.get(key)]
    if dimensions_changed:
        return dict(status='scope_changed', fields=dimensions_changed,
                    before_scope={key: before.get(key) for key in dimensions_changed},
                    after_scope={key: after.get(key) for key in dimensions_changed})
    if old_kind in FACT_KINDS:
        if not (before_passed and after_passed):
            return dict(status='unverified', before_passed=before_passed, after_passed=after_passed)
    elif old_kind == 'assumption':
        if not all(isinstance(claim.get('rationale'), str) and claim['rationale'].strip()
                   for claim in (before, after)):
            return dict(status='unverified')
    else:
        return dict(status='unverified')
    try:
        old_value, new_value = (number(claim.get('reported_value')) for claim in (before, after))
    except ValueError:
        return dict(status='unverified')
    row = dict(before=str(old_value), after=str(new_value))
    if old_kind == 'assumption':
        old_reason, new_reason = (claim['rationale'].strip() for claim in (before, after))
        changed = old_value != new_value or old_reason != new_reason
        row['status'] = 'assumption_changed' if changed else 'assumption_unchanged'
        if old_reason != new_reason:
            row.update(before_rationale=old_reason, after_rationale=new_reason)
        return row
    old_observations, new_observations = (observed_values(claim) for claim in (before, after))
    old_sources, new_sources = (sorted({source for source, _ in items})
                                for items in (old_observations, new_observations))
    if old_value != new_value:
        with localcontext() as context:
            context.prec = 40
            row.update(status='value_changed', delta=str(new_value - old_value))
    elif sources_changed(old_sources, new_sources):
        row['status'] = 'source_changed'
    elif {(source[:-1], value) for source, value in old_observations} != {
            (source[:-1], value) for source, value in new_observations}:
        row['status'] = 'observation_changed'
    elif old_observations != new_observations:
        row['status'] = 'source_metadata_changed'
    else:
        row['status'] = 'unchanged'
    row.update(before_sources=old_sources, after_sources=new_sources)
    if old_observations != new_observations:
        row.update(before_observations=[(source, str(value)) for source, value in old_observations],
                   after_observations=[(source, str(value)) for source, value in new_observations])
    return row


def check_security(before_run, after_run):
    symbols = [run.get('symbol') for run in (before_run, after_run)]
    if not all(isinstance(symbol, str) and symbol.strip() for symbol in symbols):
        raise ValueError('both runs need a recorded security symbol')
    if symbols[0].strip().casefold() != symbols[1].strip().casefold():
        raise ValueError('research security symbols do not match')
    identifiers = [str(run.get('cik', '')).strip() for run in (before_run, after_run)]
    if all(value.isascii() and value.isdecimal() and int(value) > 0 for value in identifiers):
        if int(identifiers[0]) != int(identifiers[1]):
            raise ValueError('research issuer CIKs do not match')
        return
    companies = [run.get('company') for run in (before_run, after_run)]
    if all(isinstance(company, str) and company.strip() for company in companies):
        if ' '.join(companies[0].casefold().split()) != ' '.join(companies[1].casefold().split()):
            raise ValueError('research issuer names do not match; record the same CIK for a renamed issuer')


def compare(before_run, before_ledger, after_run, after_ledger):
    check_security(before_run, after_run)
    dates = [date.fromisoformat(run['as_of']) for run in (before_run, after_run)]
    cutoffs = [evidence_cutoff(ledger, run) for run, ledger in
               ((before_run, before_ledger), (after_run, after_ledger))]
    if all(cutoff is not None for cutoff in cutoffs):
        order, order_basis = cutoffs, 'precise_cutoff'
    else:
        if dates[0] == dates[1] and any(cutoff is not None for cutoff in cutoffs):
            raise ValueError('same-day comparison needs both precise cutoffs or two date-only snapshots')
        order, order_basis = dates, 'research_date'
    if order[0] > order[1]:
        raise ValueError('before run must precede or share the after run cutoff')
    old_audit = audit(before_ledger, run=before_run)
    new_audit = audit(after_ledger, run=after_run)
    before, after = (claims_by_id(ledger) for ledger in (before_ledger, after_ledger))
    old_pass, new_pass = ({row['id'] for row in result['pass_items']} for result in (old_audit, new_audit))
    rows = []
    for identifier in sorted(before.keys() | after.keys(), key=lambda key: (str(key), type(key).__name__)):
        if identifier not in before:
            change = dict(status='added', after_passed=identifier in new_pass)
        elif identifier not in after:
            change = dict(status='removed', before_passed=identifier in old_pass)
        else:
            change = compare_claim(before[identifier], after[identifier],
                                   identifier in old_pass, identifier in new_pass)
        rows.append(dict(id=identifier, **change))
    return dict(symbol=before_run['symbol'], before_date=before_run['as_of'], after_date=after_run['as_of'],
                order_basis=order_basis,
                before_cutoff=cutoffs[0].isoformat() if cutoffs[0] is not None else None,
                after_cutoff=cutoffs[1].isoformat() if cutoffs[1] is not None else None,
                before_audit=old_audit['verdict'], after_audit=new_audit['verdict'],
                counts=dict(Counter(row['status'] for row in rows)), changes=rows)


def read_snapshot(directory):
    root = Path(directory).resolve()
    return read_file(root, 'run.json')[2], read_file(root, 'evidence.json', parse_float=Decimal)[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', required=True)
    parser.add_argument('--after', required=True)
    args = parser.parse_args()
    try:
        result = compare(*read_snapshot(args.before), *read_snapshot(args.after))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f'{exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == '__main__':
    main()
