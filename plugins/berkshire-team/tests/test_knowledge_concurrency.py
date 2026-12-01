from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts/knowledge.py'


class KnowledgeConcurrency(unittest.TestCase):
    def test_parallel_registrations_and_review_notes_all_survive(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            command = [sys.executable, '-B', str(SCRIPT), '--library', str(root / 'library')]

            def run(arguments):
                result = subprocess.run([*command, *arguments], check=True, capture_output=True, timeout=30)
                return json.loads(result.stdout)

            commands = []
            for index in range(4):
                source = root / f'document-{index}.pdf'
                with source.open('wb') as stream:
                    stream.write(b'%PDF-1.5\n')
                    stream.truncate(4 * 1024 * 1024)
                commands.append(['add', '--file', str(source), '--title', source.stem, '--kind', 'test'])
            with ThreadPoolExecutor(max_workers=4) as pool:
                added = list(pool.map(run, commands))
                recorded = run(['list'])['materials']
                self.assertEqual({row['id'] for row in recorded}, {row['id'] for row in added})
                material = added[0]['id']
                notes = [f'p. {index}' for index in range(4)]
                list(pool.map(run, (['review', '--id', material, '--locator', note, '--note', 'Fixture reading']
                                    for note in notes)))
            final = next(row for row in run(['list'])['materials'] if row['id'] == material)
            self.assertEqual({row['locator'] for row in final['reviewed_sections']}, set(notes))
