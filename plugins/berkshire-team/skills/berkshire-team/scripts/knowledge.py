"""Local source registry and literal text search; no uploads or model training."""
import argparse
import hashlib
import json
import re
from os.path import abspath
from pathlib import Path
from research_run import save, write_lock

SUPPORTED = {'.txt', '.md', '.pdf', '.epub', '.docx'}
TEXT = {'.txt', '.md'}
RECORDINGS = {'.wav', '.mp3', '.m4a', '.mp4', '.flac', '.ogg', '.opus', '.webm'}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_library(library):
    path = Path(library) / 'manifest.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'schema_version': 1, 'materials': []}


def register(library, file, title, kind, text_file=None, url=None):
    source = Path(file).resolve()
    formats = SUPPORTED | RECORDINGS if kind in {'audio', 'video'} else SUPPORTED
    if source.suffix.lower() not in formats or not source.is_file():
        raise ValueError('supply an existing supported document, or a recording with kind audio/video')
    text_path = Path(text_file).resolve() if text_file else source if source.suffix.lower() in TEXT else None
    if text_path and (text_path.suffix.lower() not in TEXT or not text_path.is_file()):
        raise ValueError('extracted text must be an existing UTF-8 TXT/MD file')
    if text_path:
        text_path.read_text(encoding='utf-8')  # validate encoding before mutation
    source_hash = sha(source)
    row = {'title': title, 'kind': kind, 'source_path': str(source),
           'source_sha256': source_hash, 'source_url': url, 'text_path': str(text_path) if text_path else None,
           'text_sha256': sha(text_path) if text_path else None,
           'state': 'indexed' if text_path else 'registered', 'reviewed_sections': []}
    library = Path(library).resolve()
    library.mkdir(parents=True, exist_ok=True)
    with write_lock(library / '.manifest.lock', 'knowledge library'):
        data = read_library(library)
        same_path = [item for item in data['materials'] if item['source_path'] == str(source)]
        if len(same_path) > 1:
            raise ValueError('several material IDs refer to this source path')
        prior = same_path[0] if same_path else None
        if prior:
            identifier = prior['id']
        else:
            # A moved record can still own the original path-derived ID.
            seed = str(source)
            used_ids = {item['id'] for item in data['materials']}
            identifier = 'material-' + hashlib.sha256(seed.encode()).hexdigest()[:16]
            while identifier in used_ids:
                seed += '\0'
                identifier = 'material-' + hashlib.sha256(seed.encode()).hexdigest()[:16]
        row = {'id': identifier, **row}
        if prior and all(prior.get(k) == row.get(k) for k in ('source_sha256', 'text_path', 'text_sha256')):
            row['reviewed_sections'] = prior.get('reviewed_sections', [])
        data['materials'] = [x for x in data['materials'] if x['id'] != identifier] + [row]
        save(library / 'manifest.json', data)
    return row


def integrity(row):
    for path_key, hash_key in [('source_path', 'source_sha256'), ('text_path', 'text_sha256')]:
        if row.get(path_key):
            path = Path(row[path_key])
            if not path.is_file() or sha(path) != row[hash_key]:
                return False
    return True


def relocation_path(value, expected, mappings, hashes):
    original = Path(value)
    if not original.is_absolute() or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected):
        raise ValueError('relocation requires an absolute registered path and its SHA-256')
    destinations = [(target / original.relative_to(root), target)
                    for root, target in mappings if original.is_relative_to(root)]
    candidates = {}
    for path, target in destinations or [(original, None)]:
        try:
            destination = path.resolve()
            if target is not None and not destination.is_relative_to(target):
                candidates[str(path)] = 'outside_target'
                continue
            if destination not in hashes:
                hashes[destination] = sha(destination) if destination.is_file() else None
            actual = hashes[destination]
            candidates[str(destination)] = ('missing' if actual is None else
                                            'matched' if actual == expected else 'changed')
        except (OSError, RuntimeError):
            candidates[str(path)] = 'unreadable'
    matches = [key for key, status in candidates.items() if status == 'matched']
    failures = set(candidates.values()) & {'outside_target', 'unreadable'}
    result = {'old_path': value, 'candidates': candidates}
    if len(matches) > 1:
        result['status'] = 'ambiguous'
    elif failures:
        result['status'] = 'outside_target' if 'outside_target' in failures else 'unreadable'
    elif matches:
        result['new_path'] = matches[0] if destinations else value
        result['status'] = 'unchanged' if result['new_path'] == value else 'matched'
    else:
        result['status'] = 'changed' if 'changed' in candidates.values() else 'missing'
    return result


def relocate(library, mappings, apply=False):
    """Verify explicitly mapped paths and optionally update the existing manifest."""
    library = Path(library).resolve()
    manifest = library / 'manifest.json'
    if not manifest.is_file():
        raise ValueError('relocation requires an existing manifest.json')
    # Old prefixes belong to another machine. Resolve only the destination root.
    mappings = [(Path(abspath(Path(old).expanduser())), Path(new).expanduser().resolve())
                for old, new in mappings]

    def check():
        data = read_library(library)
        rows = data['materials']
        files, hashes, source_destinations = [], {}, {}
        for row in rows:
            for prefix in ('source', 'text'):
                field = f'{prefix}_path'
                if prefix == 'text' and row.get(field) is None:
                    continue
                file = relocation_path(row[field], row[f'{prefix}_sha256'], mappings, hashes)
                files.append((row, field, file))
                if prefix == 'source' and file['status'] in {'matched', 'unchanged'}:
                    destination = next(path for path, status in file['candidates'].items() if status == 'matched')
                    source_destinations.setdefault(destination, []).append((row['id'], file))
        for sources in source_destinations.values():
            ids = sorted({identifier for identifier, _ in sources})
            if len(ids) > 1:
                for _, file in sources:
                    file.update(status='source_path_conflict', conflicting_ids=ids)
        blocked = sum(file['status'] not in {'matched', 'unchanged'} for _, _, file in files)
        changes = sum(file['status'] == 'matched' for _, _, file in files)
        if blocked:
            status = 'BLOCKED'
        elif not changes:
            status = 'VERIFIED'
        elif not apply:
            status = 'READY'
        else:
            for row, field, file in files:
                row[field] = file['new_path']
            save(manifest, data)
            status = 'RELOCATED'
        return {'status': status, 'changes': changes, 'blocked': blocked,
                'materials': len(rows), 'files': [dict(file, id=row['id'], field=field)
                                                  for row, field, file in files]}

    if apply:
        with write_lock(library / '.manifest.lock', 'knowledge library'):
            return check()
    return check()


def _paragraphs(lines):
    block, start = [], 1
    for number, content in enumerate(lines, 1):
        if content.strip():
            if not block:
                start = number
            block.append(content.strip())
        elif block:
            yield start, ' '.join(block)
            block = []
    if block:
        yield start, ' '.join(block)


def search(library, query, limit=8):
    if not query.strip() or not 1 <= limit <= 30:
        raise ValueError('nonempty query and limit 1..30 required')
    matches, paragraph_matches, unavailable = [], [], []
    terms = [x.casefold() for x in query.split()]
    for row in read_library(library)['materials']:
        if not integrity(row):
            unavailable.append({'id': row['id'], 'reason': 'source changed or missing; verify relocation or re-register and review changed content'})
            continue
        if not row.get('text_path'):
            unavailable.append({'id': row['id'], 'reason': 'registered only; no searchable text'})
            continue
        lines = Path(row['text_path']).read_text(encoding='utf-8').splitlines()
        matched_lines = set()
        for line, content in enumerate(lines, 1):
            if all(term in content.casefold() for term in terms):
                matched_lines.add(line)
                matches.append({'id': row['id'], 'title': row['title'], 'text_path': row['text_path'],
                                'line': line, 'excerpt': content[:800], 'state': row['state'],
                                'reviewed_sections': row['reviewed_sections']})
                if len(matches) >= limit:
                    return {'matches': matches, 'unavailable': unavailable, 'truncated': True}
        if len(terms) > 1:
            for start, block in _paragraphs(lines):
                folded = block.casefold()
                if start not in matched_lines and all(term in folded for term in terms):
                    paragraph_matches.append({'id': row['id'], 'title': row['title'], 'text_path': row['text_path'],
                                              'line': start, 'excerpt': block[:800], 'state': row['state'],
                                              'reviewed_sections': row['reviewed_sections']})
    combined = matches + paragraph_matches
    return {'matches': combined[:limit], 'unavailable': unavailable, 'truncated': len(combined) > limit}


def review(library, identifier, locator, note):
    if not locator.strip() or not note.strip():
        raise ValueError('review requires actual section locator and reading note')
    library = Path(library).resolve()
    if not (library / 'manifest.json').is_file():
        raise ValueError('unknown material or content changed; register again')
    with write_lock(library / '.manifest.lock', 'knowledge library'):
        data = read_library(library)
        row = next((r for r in data['materials'] if r['id'] == identifier), None)
        if row is None or not integrity(row):
            raise ValueError('unknown material or content changed; register again')
        row['reviewed_sections'].append({'locator': locator, 'note': note})
        # Reviewed sections are not a claim of having read the entire book.
        save(library / 'manifest.json', data)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add')
    for key in ('file', 'title', 'kind'):
        add.add_argument('--' + key, required=True)
    add.add_argument('--text-file')
    add.add_argument('--url')
    commands.add_parser('list')
    move = commands.add_parser('relocate', help='verify and optionally relocate the registered files')
    move.add_argument('--map', action='append', nargs=2, metavar=('OLD', 'NEW'), required=True)
    move.add_argument('--apply', action='store_true', help='apply a fully verified plan to manifest.json')
    find = commands.add_parser('search')
    find.add_argument('--query', required=True)
    find.add_argument('--limit', type=int, default=8)
    mark = commands.add_parser('review')
    for key in ('id', 'locator', 'note'):
        mark.add_argument('--' + key, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'add':
            result = register(args.library, args.file, args.title, args.kind, args.text_file, args.url)
        elif args.command == 'search':
            result = search(args.library, args.query, args.limit)
        elif args.command == 'review':
            result = review(args.library, args.id, args.locator, args.note)
        elif args.command == 'relocate':
            result = relocate(args.library, args.map, args.apply)
        else:
            result = read_library(args.library)
            for row in result['materials']:
                row['integrity_ok'] = integrity(row)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == 'relocate' and result['status'] == 'BLOCKED':
            raise SystemExit(1)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
