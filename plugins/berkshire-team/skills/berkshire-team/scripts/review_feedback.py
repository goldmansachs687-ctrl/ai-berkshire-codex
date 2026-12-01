"""Validate an independent review, the author's responses, and final verification."""

from hashlib import sha256

from delivery_dependencies import (VALUATION_METHOD_FILES, dependency_hashes, dependency_name,
                                   read_file, research_artifact_names, strings, valuation_method_protocol)


RECORDS = ('review-feedback.json', 'review-resolution.json', 'review.json')
CRITERIA = 'review-criteria.json'
FOCUSED_SCOPES = ('earnings', 'valuation', 'focused')
MARGIN_OF_SAFETY = 'margin_of_safety'


def protocol(state, contract):
    """Permit opt-in on a resumed legacy run without changing its original artifacts."""
    version = state.get('independent_review_protocol', 0)
    if type(version) is not int or version not in (0, 1):
        raise ValueError('unknown independent review protocol')
    if 'independent_review_required' in contract and contract['independent_review_required'] is not True:
        raise ValueError('independent_review_required must be true when explicitly specified')
    return version == 1 or contract.get('independent_review_required') is True


def load_contract(root):
    if not (root / 'delivery.json').exists():
        return {}
    contract = read_file(root, 'delivery.json')[2]
    if not isinstance(contract, dict):
        raise ValueError('delivery.json must be an object')
    return contract


def review_snapshot(root, state, contract):
    names = {'report.md', 'evidence.json', *research_artifact_names(root, state)}
    if 'review_criteria_sha256' in state:
        criteria = focused_criteria(root, state)
        names.update((CRITERIA, *criteria['artifacts']))
    if contract:
        names.update(('delivery.json', contract['challenges']))
    valuation = contract.get('valuation')
    if valuation and valuation.get('required'):
        manifest_name = valuation['manifest']
        names.add(manifest_name)
        manifest = read_file(root, manifest_name)[2]
        for key in ('models', 'inputs', 'outputs'):
            names.update(strings(manifest[key], 'valuation ' + key))
        if valuation_method_protocol(state, valuation):
            names.update(VALUATION_METHOD_FILES)
    elif (state.get('review_scope') == 'valuation'
          or any((root / name).exists() for name in VALUATION_METHOD_FILES)):
        names.update(VALUATION_METHOD_FILES)
    hashes = dependency_hashes(root, names, excluded=(*RECORDS, 'review.md'))
    return {'run_context': review_context(state), 'reviewed_files': dict(sorted(hashes.items()))}


def review_context(state):
    keys = ('run_id', 'as_of', 'evidence_cutoff', 'company', 'symbol', 'cik', 'review_scope')
    return {key: state[key] for key in keys if key in state}


def _text(row, keys, label):
    for key in keys:
        value = row.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'{label} requires {key}')


def _rows(document, key):
    rows = document.get(key)
    if not isinstance(rows, list):
        raise ValueError(key + ' must be an array')
    records = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(key + ' entries must be objects')
        _text(row, ('id',), key)
        if row['id'] in records:
            raise ValueError('duplicate ID in ' + key + ': ' + row['id'])
        records[row['id']] = row
    return records


def validate_criteria(document, *, intake_scope=None):
    if not isinstance(document, dict) or type(document.get('schema_version')) is not int or document['schema_version'] != 1:
        raise ValueError('review criteria need schema_version=1')
    _text(document, ('question',), 'review criteria')
    criteria = _rows(document, 'criteria')
    if not criteria:
        raise ValueError('review criteria need at least one required result')
    if intake_scope == 'valuation' and MARGIN_OF_SAFETY not in criteria:
        raise ValueError('formal valuation intake requires the margin_of_safety review criterion')
    for identifier, criterion in criteria.items():
        _text(criterion, ('required_result',), 'criterion ' + identifier)
    strings(document.get('artifacts'), 'focused review artifacts', nonempty=False)


def focused_criteria(root, state):
    raw, _, document = read_file(root, CRITERIA)
    if sha256(raw).hexdigest() != state.get('review_criteria_sha256'):
        raise ValueError('review criteria changed since initiation')
    validate_criteria(document)
    from delivery_dependencies import RESERVED
    for name in document['artifacts']:
        if dependency_name(root, name) != name or name in (*RECORDS, *RESERVED, 'review.md', CRITERIA):
            raise ValueError('invalid focused review artifact: ' + name)
    return document


def check_focused_evaluations(criteria, feedback, final, findings, responses):
    required = _rows(criteria, 'criteria').keys()
    original = _rows(feedback, 'evaluations')
    verified = _rows(final, 'evaluations')
    if required != original.keys() or required != verified.keys():
        raise ValueError('initial and final evaluations must cover every frozen review criterion')
    for evaluations, statuses in ((original, ('PASS', 'REVISE', 'LIMITED')), (verified, ('PASS', 'LIMITED'))):
        for identifier, evaluation in evaluations.items():
            _text(evaluation, ('evidence',), 'evaluation ' + identifier)
            if evaluation.get('status') not in statuses:
                raise ValueError('invalid or unresolved evaluation for ' + identifier)
    repair_criteria = set()
    for identifier, finding in findings.items():
        criterion = finding.get('criterion_id')
        if criterion not in required:
            raise ValueError('finding must identify a frozen review criterion: ' + identifier)
        if finding['severity'] in ('blocking', 'material'):
            repair_criteria.add(criterion)
            response = responses[identifier]
            if response['disposition'] != 'implemented':
                raise ValueError('focused review requires implementing material finding ' + identifier)
            _text(response, ('verification',), 'retest for ' + identifier)
    if any(row['status'] == 'REVISE' and identifier not in repair_criteria
           for identifier, row in original.items()):
        raise ValueError('a criterion marked REVISE requires a blocking or material finding')
    limited = any(row['status'] == 'LIMITED' for row in verified.values())
    if limited != (final['decision'] == 'LIMITED'):
        raise ValueError('final decision must match the evaluated limitations')
    if limited:
        strings(final.get('acknowledged_limitations'), 'acknowledged focused limitations')


def check_feedback(root, state, reviewer, contract):
    """Return all review files to bind to the independent review checkpoint."""
    feedback_bytes, _, feedback = read_file(root, RECORDS[0])
    resolution_bytes, _, resolution = read_file(root, RECORDS[1])
    final = read_file(root, RECORDS[2])[2]
    if any(not isinstance(doc, dict) for doc in (feedback, resolution, final)):
        raise ValueError('review records must be objects')
    for record in (feedback, resolution):
        if type(record.get('schema_version')) is not int or record['schema_version'] != 1:
            raise ValueError('review feedback and resolution need schema_version=1')
    participants = set(strings(resolution.get('participants'), 'review participants'))
    if contract:
        participants.update(strings(contract.get('participants'), 'delivery participants'))
    participants.update(record['agent_id'] for role, record in state['roles'].items()
                        if role != 'independent_review' and record.get('agent_id'))
    if not reviewer or reviewer in participants:
        raise ValueError('reviewer must be an actual agent distinct from all report participants')
    if feedback.get('reviewer_id') != reviewer or final.get('reviewer_id') != reviewer:
        raise ValueError('the same independent agent must give findings and confirm the final version')
    if resolution.get('feedback_sha256') != sha256(feedback_bytes).hexdigest():
        raise ValueError('resolution is for different reviewer feedback')
    if final.get('resolution_sha256') != sha256(resolution_bytes).hexdigest():
        raise ValueError('reviewer must confirm the current resolution')
    if final.get('decision') not in ('COMPLETE', 'LIMITED'):
        raise ValueError('final reviewer decision must permit the stated delivery scope')
    expected_snapshot = review_snapshot(root, state, contract)
    if final.get('run_context') != expected_snapshot['run_context']:
        raise ValueError('final review must match the current research identity and cutoff')

    strings(feedback.get('checks'), 'independent review checks')
    findings = _rows(feedback, 'findings')
    responses = _rows(resolution, 'resolutions')
    confirmations = _rows(final, 'confirmed_findings')
    if not findings:
        _text(feedback, ('no_findings_reason',), 'review with no findings')
    if findings.keys() != responses.keys() or findings.keys() != confirmations.keys():
        raise ValueError('every review finding requires an author response and independent confirmation')
    for identifier, finding in findings.items():
        _text(finding, ('location', 'issue', 'suggestion', 'evidence'), 'finding ' + identifier)
        severity = finding.get('severity')
        if severity not in ('blocking', 'material', 'minor'):
            raise ValueError('invalid severity for finding ' + identifier)
        response = responses[identifier]
        _text(response, ('rationale', 'location'), 'resolution ' + identifier)
        disposition = response.get('disposition')
        if disposition not in ('implemented', 'declined') or severity == 'blocking' and disposition != 'implemented':
            raise ValueError('unresolved recommendation ' + identifier)
        _text(confirmations[identifier], ('note',), 'confirmation ' + identifier)

    if 'review_criteria_sha256' in state:
        check_focused_evaluations(focused_criteria(root, state), feedback, final, findings, responses)

    files = final.get('reviewed_files')
    required = expected_snapshot['reviewed_files']
    if not isinstance(files, dict) or not required.keys() <= files.keys():
        raise ValueError('final review must bind the current report, evidence and applicable valuation files')
    for name, expected in files.items():
        if name in (*RECORDS, 'review.md', 'run.json', 'delivery-result.json', 'progress.html', 'progress-state.js'):
            raise ValueError('a mutable or review record cannot review itself: ' + name)
        if dependency_name(root, name) != name:
            raise ValueError('reviewed file must use its canonical run-relative path: ' + name)
        observed = required[name] if name in required else sha256(read_file(root, name)[0]).hexdigest()
        if expected != observed:
            raise ValueError('independent review no longer matches ' + name)
    return (*RECORDS, *sorted(files))
