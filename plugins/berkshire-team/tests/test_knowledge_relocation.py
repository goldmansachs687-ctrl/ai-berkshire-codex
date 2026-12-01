"""Check that a copied library can recover its original citation identities."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts/knowledge.py'


class KnowledgeRelocationTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.old = self.root / 'original'
        self.new = self.root / 'restored'
        self.external = self.root / 'original-media'
        self.restored_external = self.root / 'restored-media'
        for folder in (self.old, self.external):
            folder.mkdir()
        (self.external / 'book.pdf').write_bytes(b'original source bytes')
        (self.old / 'excerpt.txt').write_text('First line\nOwner earnings are cash.\n', encoding='utf-8')
        (self.old / 'memo.md').write_text('An independent memo.\n', encoding='utf-8')
        self.row = self.run_command(
            self.old, 'add', '--file', self.external / 'book.pdf', '--title', 'An example',
            '--kind', 'book', '--text-file', self.old / 'excerpt.txt', '--url', 'https://example.com/book',
        )
        self.run_command(self.old, 'review', '--id', self.row['id'], '--locator', 'p. 2', '--note', 'Cash test')
        self.run_command(self.old, 'add', '--file', self.old / 'memo.md', '--title', 'Memo', '--kind', 'note')
        shutil.copytree(self.old, self.new, ignore=shutil.ignore_patterns('.manifest.lock*'))
        shutil.copytree(self.external, self.restored_external)
        self.maps = ('--map', self.old, self.new, '--map', self.external, self.restored_external)

    def run_command(self, library, *args, exit_code=0):
        command = [sys.executable, '-B', str(SCRIPT), '--library', str(library), *map(str, args)]
        completed = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(completed.returncode, exit_code, completed.stderr)
        return json.loads(completed.stdout)

    def test_preview_and_apply_keep_citation_identity_and_review(self):
        manifest = self.new / 'manifest.json'
        original_bytes = manifest.read_bytes()
        before = json.loads(original_bytes)
        preview = self.run_command(self.new, 'relocate', *self.maps)
        self.assertEqual((preview['status'], preview['changes'], preview['materials']), ('READY', 4, 2))
        self.assertEqual(manifest.read_bytes(), original_bytes)
        self.assertFalse((self.new / '.manifest.lock').exists())
        self.assertEqual(self.run_command(self.new, 'relocate', *self.maps, '--apply')['status'], 'RELOCATED')
        for source, moved in zip(before['materials'], json.loads(manifest.read_bytes())['materials']):
            for key, value in source.items():
                if key in {'source_path', 'text_path'}:
                    path = Path(value)
                    old, new = ((self.external, self.restored_external) if path.is_relative_to(self.external)
                                else (self.old, self.new))
                    self.assertEqual(moved[key], str(new / path.relative_to(old)))
                else:
                    self.assertEqual(moved[key], value)
        hits = self.run_command(self.new, 'search', '--query', 'owner earnings')['matches']
        self.assertEqual((hits[0]['id'], hits[0]['line']), (self.row['id'], 2))
        self.assertEqual(hits[0]['reviewed_sections'], [{'locator': 'p. 2', 'note': 'Cash test'}])
        self.assertEqual(self.run_command(self.new, 'relocate', *self.maps, '--apply')['status'], 'VERIFIED')
        self.assertEqual((self.old / 'manifest.json').read_bytes(), original_bytes)

    def test_missing_changed_and_multiple_identical_copies_block_apply(self):
        manifest = self.new / 'manifest.json'
        before = manifest.read_bytes()
        (self.restored_external / 'book.pdf').unlink()
        (self.new / 'excerpt.txt').write_text('altered', encoding='utf-8')
        alternative = self.root / 'alternate'
        alternative.mkdir()
        shutil.copy2(self.new / 'memo.md', alternative / 'memo.md')
        result = self.run_command(self.new, 'relocate', *self.maps, '--map', self.old, alternative,
                                  '--apply', exit_code=1)
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual([file['status'] for file in result['files']],
                         ['missing', 'changed', 'ambiguous', 'ambiguous'])
        self.assertEqual(manifest.read_bytes(), before)

    def test_destination_symlink_cannot_escape_explicit_root(self):
        path = self.restored_external / 'book.pdf'
        path.unlink()
        path.symlink_to(self.external / 'book.pdf')
        result = self.run_command(self.new, 'relocate', *self.maps, exit_code=1)
        self.assertEqual(result['files'][0]['status'], 'outside_target')

    def test_distinct_ids_cannot_share_a_relocated_source_path(self):
        other = self.root / 'other-media'
        other.mkdir()
        shutil.copy2(self.external / 'book.pdf', other / 'book.pdf')
        second = self.run_command(self.old, 'add', '--file', other / 'book.pdf', '--title', 'Second copy',
                                  '--kind', 'book')
        manifest = self.new / 'manifest.json'
        shutil.copy2(self.old / 'manifest.json', manifest)
        before = manifest.read_bytes()
        mappings = (*self.maps, '--map', other, self.restored_external)
        expected_ids = sorted((self.row['id'], second['id']))
        for flags in ((), ('--apply',)):
            result = self.run_command(self.new, 'relocate', *mappings, *flags, exit_code=1)
            self.assertEqual((result['status'], result['blocked']), ('BLOCKED', 2))
            conflicts = [file for file in result['files'] if file['status'] == 'source_path_conflict']
            self.assertEqual(sorted(file['id'] for file in conflicts), expected_ids)
            self.assertTrue(all(file['conflicting_ids'] == expected_ids for file in conflicts))
            self.assertEqual(manifest.read_bytes(), before)

    def test_register_after_move_keeps_identity_and_old_path_can_be_reused(self):
        self.run_command(self.new, 'relocate', *self.maps, '--apply')
        moved = self.run_command(
            self.new, 'add', '--file', self.restored_external / 'book.pdf', '--title', 'An example',
            '--kind', 'book', '--text-file', self.new / 'excerpt.txt', '--url', 'https://example.com/book',
        )
        self.assertEqual(moved['id'], self.row['id'])
        self.assertEqual(len(moved['reviewed_sections']), 1)
        new_material = self.run_command(self.new, 'add', '--file', self.external / 'book.pdf', '--title', 'New',
                                        '--kind', 'book')
        self.assertNotEqual(new_material['id'], self.row['id'])
        self.assertEqual(len(self.run_command(self.new, 'list')['materials']), 3)


if __name__ == '__main__':
    unittest.main()
