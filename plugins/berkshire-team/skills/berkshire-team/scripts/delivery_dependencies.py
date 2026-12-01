"""Content binding shared by explicit review checkpoints and read-only delivery checks."""
import ast
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from research_progress import DEBATE_BASIS, REVIEW_OUTPUTS

RESERVED = {'run.json', 'delivery-result.json', 'progress.html', 'progress-state.js'}
VALUATION_METHOD_FILES = ('valuation-methods-input.json', 'valuation-methods.json')


def strict_json(text, *, parse_float=float):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate JSON key: ' + key)
            result[key] = value
        return result
    def constant(value):
        raise ValueError('non-finite JSON number: ' + value)
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant, parse_float=parse_float)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def dependency_name(root, name):
    """Normalize a run-relative reference without traversing symlinks or leaving the run."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError('file path must be a nonempty string')
    reference = Path(name)
    if reference.is_absolute():
        raise ValueError('path must stay inside run: ' + name)
    path = root
    for part in reference.parts:
        if part == '..':
            if path == root:
                raise ValueError('path must stay inside run: ' + name)
            path = path.parent
        else:
            path = path / part
            if path.is_symlink():
                raise ValueError('symlink dependency forbidden: ' + name)
    return path.relative_to(root).as_posix()


def read_file(root, name, *, parse_float=float):
    path = root / dependency_name(root, name)
    if not path.is_file():
        raise ValueError('missing or outside run: ' + name)
    data = path.read_bytes()
    if not data.strip():
        raise ValueError('empty file: ' + name)
    suffix = path.suffix.lower()
    if suffix not in {'.json', '.md', '.txt', '.py', '.csv', '.html', '.htm'}:
        raise ValueError('unsupported dependency format (export a reviewable text artifact): ' + name)
    try:
        text = data.decode('utf-8')
    except UnicodeError as exc:
        raise ValueError('unreadable UTF-8 file: ' + name) from exc
    parsed = None
    if suffix == '.json':
        try:
            parsed = strict_json(text, parse_float=parse_float)
        except ValueError as exc:
            raise ValueError('invalid JSON ' + name + ': ' + str(exc)) from exc
        if not isinstance(parsed, (dict, list)) or not parsed:
            raise ValueError('empty or non-container JSON: ' + name)
    elif suffix == '.py':
        ast.parse(text, filename=name)
    elif suffix == '.csv':
        rows = list(csv.reader(io.StringIO(text), strict=True))
        if len(rows) < 2 or not rows[0] or any(len(r) != len(rows[0]) for r in rows):
            raise ValueError('invalid CSV table: ' + name)
    return data, text, parsed


def strings(value, label, nonempty=True):
    if not isinstance(value, list) or (nonempty and not value) or any(
            not isinstance(x, str) or not x.strip() or x != x.strip() for x in value) or len(set(value)) != len(value):
        raise ValueError(label + ' must be a list of unique nonempty strings')
    return value


def json_refs(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ('file', 'local_file'):
                if not isinstance(item, str):
                    raise ValueError(key + ' must be a file path')
                yield item
            elif key == 'dependencies' or (key == 'evidence' and isinstance(item, list) and all(isinstance(x, str) for x in item)):
                yield from strings(item, key, False)
            else:
                yield from json_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from json_refs(item)


def valuation_method_protocol(state, valuation):
    protocol = state.get('valuation_methods_protocol', 0)
    if type(protocol) is not int or protocol not in (0, 1, 2):
        raise ValueError('unknown valuation methods protocol')
    if 'method_review' in valuation:
        review = valuation['method_review']
        if not valuation['required'] or not (review is True or type(review) is int and review == 2):
            raise ValueError('valuation.method_review requires valuation.required=true and must be true or 2')
        protocol = max(protocol, int(review))
    return protocol if valuation['required'] else 0


def research_artifact_names(root, state):
    names = set()
    if 'progress' in state:
        names.update(REVIEW_OUTPUTS)
        protocol = state['progress'].get('debate_protocol', 0)
        if protocol >= 2:
            names.add(DEBATE_BASIS)
        if protocol >= 5:
            names.add('debate-conditions.json')
    names.update(name for name in ('debate-follow-up.json', 'debate-revisit.json') if (root / name).exists())
    for role, record in state['roles'].items():
        if role != 'independent_review':
            names.update(a['path'] for a in record.get('artifacts', []))
    return names


def binding(root, state):
    """Derive required closure; no timestamps, acceptance outputs or review state writes."""
    root = Path(root).resolve()
    _, _, contract = read_file(root, 'delivery.json')
    if not isinstance(contract, dict):
        raise ValueError('delivery.json must be an object')
    names = {'delivery.json', 'report.md', 'evidence.json', 'review.md', 'review.json'}
    from review_feedback import RECORDS, protocol
    if protocol(state, contract):
        names.update(RECORDS)
    names.update(research_artifact_names(root, state))
    names.add(contract['challenges'])
    names.update(strings(contract.get('dependencies', []), 'dependencies', False))
    valuation = contract['valuation']
    if not isinstance(valuation, dict) or type(valuation.get('required')) is not bool:
        raise ValueError('valuation.required must be explicitly boolean')
    if valuation_method_protocol(state, valuation):
        names.update(VALUATION_METHOD_FILES)
    if valuation['required']:
        name = valuation['manifest']
        names.add(name)
        _, _, manifest = read_file(root, name)
        for key in ('models', 'inputs', 'outputs'):
            names.update(strings(manifest.get(key), 'valuation.' + key))
    result = dependency_hashes(root, names)
    research = {role: {key: record.get(key) for key in ('status', 'agent_id', 'artifacts', 'note')}
                for role, record in state['roles'].items() if role != 'independent_review'}
    context = {key: state.get(key) for key in ('schema_version', 'company', 'symbol', 'as_of')}
    for key in ('run_id', 'valuation_methods_protocol', 'independent_review_protocol', 'review_scope'):
        if key in state:
            context[key] = state[key]
    if 'evidence_cutoff' in state:
        context['evidence_cutoff'] = state['evidence_cutoff']
    if state.get('progress', {}).get('debate_protocol', 0) >= 5 and 'cik' in state:
        context['cik'] = state['cik']
    return {'schema_version': 1, 'dependencies': [dict(path=k, sha256=v) for k, v in sorted(result.items())],
            'research_state_sha256': fingerprint({'roles': research, 'context': context})}


def markdown_local_links(text, *, clickable_inline=False):
    if clickable_inline:
        # Ignore code examples and comments when proving that a reader can follow a link.
        text = re.sub(r'<!--.*?(?:-->|\Z)', '', text, flags=re.S)
        text = re.sub(r'^ {0,3}((\x60|~)\2{2,})[^\n]*\n.*?(?:^ {0,3}\1\2*[ \t]*(?=\n|$)|\Z)',
                      '', text, flags=re.M | re.S)
        text = re.sub(r'^(?: {4}|\t)[^\n]*', '', text, flags=re.M)
        text = re.sub(r'(?<!\x60)(\x60+)(?!\x60)[^\n]*?(?<!\x60)\1(?!\x60)', '', text)
        links = re.findall(r'(?<![!\\])\[[^\]\n]+\]\(([^)\n]+)\)', text)
    else:
        # Preserve the historical binding of images and reference definitions.
        links = re.findall(r'\]\(([^)]+)\)', text)
        links += re.findall(r'^\s*\[[^\]]+\]:\s*(\S+)', text, re.M)
    for link in links:
        link = link.strip().strip('<>')
        parts = urlsplit(link)
        if parts.scheme in ('http', 'https'):
            if not parts.netloc:
                raise ValueError('invalid remote link: ' + link)
        elif parts.scheme or parts.netloc:
            raise ValueError('unsupported link scheme: ' + link)
        elif parts.path:
            yield Path(unquote(parts.path))


def dependency_hashes(root, names, *, excluded=()):
    """Read local links and source dependencies from the specified run artifacts."""
    pending = set(names)
    result = {}
    while pending:
        name = dependency_name(root, pending.pop())
        if name in excluded:
            continue
        if name in RESERVED:
            raise ValueError('mutable state/output cannot be a dependency: ' + name)
        if name in result:
            continue
        data, text, parsed = read_file(root, name)
        result[name] = hashlib.sha256(data).hexdigest()
        pending.update(json_refs(parsed))
        if Path(name).suffix.lower() == '.md':
            pending.update(str(Path(name).parent / target) for target in markdown_local_links(text))
        if name == 'evidence.json':
            for claim in parsed['claims']:
                for observation in claim.get('observations', []):
                    source = observation.get('source', '')
                    if not isinstance(source, str):
                        raise ValueError('evidence source must be a string')
                    local_source = observation.get('local_file')
                    source_url = urlsplit(source)
                    if source_url.scheme in ('http', 'https'):
                        if not source_url.hostname or any(c.isspace() for c in source):
                            raise ValueError('invalid source URL: ' + source)
                    elif source_url.scheme or source_url.netloc:
                        raise ValueError('unsupported source URL: ' + source)
                    elif source:
                        pending.add(source)
                        if not local_source:
                            local_source = source
                    if local_source and observation.get('source_sha256'):
                        local_bytes = read_file(root, local_source)[0]
                        if hashlib.sha256(local_bytes).hexdigest() != observation['source_sha256'].lower():
                            raise ValueError('source_sha256 does not match local evidence: ' + local_source)
    return result
