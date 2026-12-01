import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import SCRIPTS, load, save
from research_run import checkpoint, initialize, resume_status
from review_feedback import load_contract, review_snapshot
from test_review_feedback import fingerprint


class FocusedReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name)
        save(self.parent, 'criteria.json', {
            'schema_version': 1,
            'question': 'What was FY2025 revenue?',
            'criteria': [{'id': 'coverage', 'required_result': 'Report FY2025 revenue with its filing source.'}],
            'artifacts': [],
        })
        self.run = initialize(self.parent, 'Fixture', 'SYNTHETIC', '2026-01-01',
                              review_scope='earnings', review_criteria=self.parent / 'criteria.json')
        (self.run / 'source.md').write_text('Fictional FY2025 revenue: USD 100 million.\n', encoding='utf-8')
        (self.run / 'report.md').write_text('FY2025 revenue was USD 100 million. [Source](source.md)\n',
                                            encoding='utf-8')
        (self.run / 'review.md').write_text('Checked the fiscal period, amount, and source.', encoding='utf-8')
        dimensions = dict(metric='revenue', unit='million', currency='USD', period='FY2025', basis='GAAP')
        observation = dict(dimensions, value=100, source='source.md', locator='line 1',
                           accessed_at='2026-01-01', origin_group='fixture')
        save(self.run, 'evidence.json', dict(required_claims=['revenue'], claims=[
            dict(dimensions, id='revenue', reported_value=100, observations=[observation]),
        ]))

    def review(self, *, material=False, disposition='implemented', confirmed=True, verified=True):
        reviewer = 'fixture-reviewer'
        findings = []
        resolutions = []
        confirmations = []
        if material:
            findings.append({
                'id': 'period', 'criterion_id': 'coverage', 'severity': 'material',
                'location': 'report.md:1', 'issue': 'The initial draft omitted the fiscal period.',
                'suggestion': 'Name the period alongside the amount.', 'evidence': 'source.md:1',
            })
            resolutions.append({
                'id': 'period', 'disposition': disposition,
                'rationale': 'Added FY2025 from the source.', 'location': 'report.md:1',
            })
            if verified:
                resolutions[-1]['verification'] = 'Compared the revised period to the filing source.'
            if confirmed:
                confirmations.append({'id': 'period', 'note': 'Reopened the source and checked the final period.'})
        save(self.run, 'review-feedback.json', {
            'schema_version': 1, 'reviewer_id': reviewer, 'checks': ['Verified the fiscal period and amount.'],
            'evaluations': [{'id': 'coverage', 'status': 'REVISE' if material else 'PASS', 'evidence': 'source.md:1'}],
            'findings': findings, 'no_findings_reason': 'The fiscal period and amount match the source.',
        })
        save(self.run, 'review-resolution.json', {
            'schema_version': 1, 'participants': ['fixture-author'],
            'feedback_sha256': fingerprint(self.run, 'review-feedback.json'),
            'resolutions': resolutions,
        })
        save(self.run, 'review.json', {
            'reviewer_id': reviewer, 'decision': 'COMPLETE', 'acknowledged_limitations': [],
            **review_snapshot(self.run, load(self.run, 'run.json'), load_contract(self.run)),
            'resolution_sha256': fingerprint(self.run, 'review-resolution.json'),
            'confirmed_findings': confirmations,
            'evaluations': [{'id': 'coverage', 'status': 'PASS', 'evidence': 'report.md:1 and source.md:1'}],
        })

    def close_review(self):
        checkpoint(self.run, 'independent_review', 'complete', ['review.md'],
                   'Checked source and confirmed the final copy.', 'fixture-reviewer')

    def acceptance(self, code, status, *, run=None):
        result = subprocess.run(
            [sys.executable, '-B', str(SCRIPTS / 'research_run.py'), 'accept-focused', '--run', str(run or self.run)],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        document = json.loads(result.stdout)
        self.assertEqual(document['status'], status)
        return document

    def test_complete_requires_review_and_a_current_report(self):
        self.assertTrue(self.acceptance(1, 'BLOCKED')['issues'])
        self.review()
        self.close_review()
        self.acceptance(0, 'COMPLETE')

        with (self.run / 'report.md').open('a', encoding='utf-8') as report:
            report.write('Edit after final independent review.\n')
        self.assertTrue(self.acceptance(1, 'BLOCKED')['issues'])

    def test_incomplete_assessment_cannot_close_review(self):
        self.review()
        final = load(self.run, 'review.json')
        final['evaluations'] = []
        save(self.run, 'review.json', final)
        with self.assertRaises(ValueError):
            self.close_review()
        self.assertTrue(self.acceptance(1, 'BLOCKED')['issues'])

    def test_material_finding_requires_correction_and_confirmation(self):
        self.review(material=True, disposition='declined')
        with self.assertRaises(ValueError):
            self.close_review()

        self.review(material=True, confirmed=False)
        with self.assertRaises(ValueError):
            self.close_review()
        self.assertTrue(self.acceptance(1, 'BLOCKED')['issues'])

        self.review(material=True, verified=False)
        with self.assertRaises(ValueError):
            self.close_review()

        self.review(material=True)
        self.close_review()
        self.acceptance(0, 'COMPLETE')

    def test_evidence_discrepancy_blocks_even_a_signed_report(self):
        ledger = load(self.run, 'evidence.json')
        ledger['claims'][0]['reported_value'] = 115
        save(self.run, 'evidence.json', ledger)
        self.review()
        self.close_review()
        self.assertTrue(self.acceptance(1, 'BLOCKED')['issues'])

    def test_criteria_cannot_be_changed_after_signoff(self):
        self.review()
        self.close_review()
        criteria = load(self.run, 'review-criteria.json')
        criteria['criteria'][0]['required_result'] = 'Report a revenue number without a source.'
        save(self.run, 'review-criteria.json', criteria)
        result = self.acceptance(1, 'BLOCKED')
        self.assertIn('review criteria changed since initiation', str(result['issues']))

    def test_resume_status_distinguishes_unfinished_final_and_damaged_focused_runs(self):
        self.assertEqual(resume_status(self.run)['status'], 'IN_PROGRESS')
        self.review()
        self.close_review()
        result = resume_status(self.run)
        self.assertEqual((result['status'], result['gate']), ('COMPLETE', 'accept-focused'))
        (self.run / 'report.md').write_text('Edited after review.', encoding='utf-8')
        result = resume_status(self.run)
        self.assertEqual((result['status'], result['gate']), ('BLOCKED', 'accept-focused'))
        self.assertIn('report.md', str(result['issues']))

    def test_resume_status_reads_pause_marker_instead_of_active_phase(self):
        (self.run / 'PAUSED-20260101.md').write_text('Paused on user request.', encoding='utf-8')
        result = resume_status(self.run)
        self.assertEqual(result['status'], 'PAUSED')
        self.assertEqual(result['pause_notes'], ['PAUSED-20260101.md'])

    def test_resume_status_uses_focused_gate_with_an_additional_delivery_contract(self):
        save(self.run, 'challenges.json', {'questions': ['Checked the reported revenue.']})
        save(self.run, 'delivery.json', {
            'schema_version': 1,
            'challenges': 'challenges.json',
            'participants': ['fixture-author'],
            'valuation': {'required': False},
        })
        self.review()
        self.close_review()
        status = resume_status(self.run)
        self.assertEqual((status['status'], status['gate']), ('COMPLETE', 'accept-focused'))

    def test_formal_valuation_intake_requires_and_freezes_margin_of_safety(self):
        criteria = self.parent / 'criteria.json'
        with self.assertRaisesRegex(ValueError, 'margin_of_safety'):
            initialize(self.parent, 'Valuation', 'SYNTHETIC', '2026-01-01',
                       review_scope='valuation', review_criteria=criteria)
        self.assertEqual(list(self.parent.glob('Valuation-*')), [])
        document = load(self.parent, 'criteria.json')
        document['criteria'].append({
            'id': 'margin_of_safety',
            'required_result': 'Recompute headroom from a comparable quote and conservative valuation.',
        })
        save(self.parent, 'criteria.json', document)
        run = initialize(self.parent, 'Valuation', 'SYNTHETIC', '2026-01-01',
                         review_scope='valuation', review_criteria=criteria)
        self.assertEqual((run / 'review-criteria.json').read_bytes(), criteria.read_bytes())
        self.assertEqual(load(run, 'run.json')['review_criteria_sha256'], fingerprint(run, 'review-criteria.json'))

    def test_legacy_valuation_cli_init_works_but_does_not_grant_focused_acceptance(self):
        result = subprocess.run(
            [sys.executable, '-B', str(SCRIPTS / 'research_run.py'), 'init',
             '--root', str(self.parent), '--company', 'Legacy valuation', '--symbol', 'SYNTHETIC',
             '--date', '2026-01-01', '--review-scope', 'valuation'],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        legacy_run = Path(result.stdout.strip())
        self.assertEqual(load(legacy_run, 'run.json')['review_scope'], 'valuation')
        self.assertTrue(self.acceptance(1, 'BLOCKED', run=legacy_run)['issues'])


if __name__ == '__main__':
    unittest.main()
