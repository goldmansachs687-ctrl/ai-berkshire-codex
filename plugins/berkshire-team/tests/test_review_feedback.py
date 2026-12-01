from hashlib import sha256
import tempfile
import unittest

from make_delivery_examples import example, load, save
from delivery_gate import accept
from research_run import checkpoint, initialize, inspect
from review_feedback import load_contract, review_snapshot


def fingerprint(root, name):
    return sha256((root / name).read_bytes()).hexdigest()


def feedback_fixture(root, disposition='implemented', reviewer='fixture-reviewer'):
    save(root, 'review-feedback.json', {
        'schema_version': 1, 'reviewer_id': reviewer, 'checks': ['Verify the cash flow period.'],
        'findings': [{'id': 'period', 'severity': 'blocking', 'location': 'report.md',
                      'issue': 'Period absent', 'suggestion': 'Add the quarter to the table heading',
                      'evidence': 'Original statement header'}],
    })
    save(root, 'review-resolution.json', {
        'schema_version': 1, 'participants': ['leader'],
        'feedback_sha256': fingerprint(root, 'review-feedback.json'),
        'resolutions': [{'id': 'period', 'disposition': disposition, 'rationale': 'Corrected from the original table',
                         'location': 'report.md'}],
    })
    final = load(root, 'review.json') if (root / 'review.json').exists() else {}
    save(root, 'review.json', {
        **final, 'reviewer_id': reviewer, 'decision': 'COMPLETE',
        **review_snapshot(root, load(root, 'run.json'), load_contract(root)),
        'resolution_sha256': fingerprint(root, 'review-resolution.json'),
        'confirmed_findings': [{'id': 'period', 'note': 'The original filing matches the final draft.'}],
    })


class IndependentReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def complete(self, root, reviewer='fixture-reviewer'):
        checkpoint(root, 'independent_review', 'complete', ['review.md'], 'Independent check', reviewer)

    def test_standalone_missing_feedback_and_stale_model_fail(self):
        root = initialize(self.temp.name, 'Issuer', 'ISSUER', '2026-11-15', review_scope='valuation')
        for name in ('review.md', 'report.md'):
            (root / name).write_text('Independent review fixture')
        with self.assertRaisesRegex(ValueError, 'review-feedback.json'):
            self.complete(root)
        for name in ('valuation-methods-input.json', 'valuation-methods.json'):
            save(root, name, {'fixture': 'value'})
        feedback_fixture(root, disposition='declined')
        with self.assertRaisesRegex(ValueError, 'unresolved recommendation'):
            self.complete(root)
        feedback_fixture(root, reviewer='leader')
        with self.assertRaisesRegex(ValueError, 'distinct from all report participants'):
            self.complete(root, 'leader')
        feedback_fixture(root)
        self.complete(root)
        self.assertTrue(inspect(root)['roles']['independent_review']['resumable_complete'])
        save(root, 'valuation-methods.json', {'fixture': 'revised result'})
        self.assertFalse(inspect(root)['roles']['independent_review']['resumable_complete'])
        with self.assertRaisesRegex(ValueError, 'no longer matches valuation-methods.json'):
            self.complete(root)

    def test_report_attachment_and_research_date_stay_bound(self):
        root = initialize(self.temp.name, 'Issuer', 'ISSUER', '2026-11-15')
        (root / 'review.md').write_text('Checked source and model.')
        (root / 'report.md').write_text('See [notes](notes.md).')
        (root / 'notes.md').write_text('See [inputs](inputs.json).')
        save(root, 'inputs.json', {'role': 'final inputs'})
        feedback_fixture(root)
        self.complete(root)
        save(root, 'inputs.json', {'role': 'changed inputs'})
        self.assertFalse(inspect(root)['roles']['independent_review']['resumable_complete'])
        feedback_fixture(root)
        self.complete(root)
        state = load(root, 'run.json')
        state['as_of'] = '2026-11-16'
        save(root, 'run.json', state)
        with self.assertRaisesRegex(ValueError, 'identity and cutoff'):
            self.complete(root)

    def test_full_delivery_checks_responses_and_keeps_legacy_compatible(self):
        root = example(self.temp.name)
        self.assertEqual(accept(root)['status'], 'COMPLETE')
        contract = load(root, 'delivery.json')
        contract['independent_review_required'] = True
        save(root, 'delivery.json', contract)
        self.assertEqual(accept(root)['status'], 'BLOCKED')
        feedback_fixture(root)
        self.complete(root)
        self.assertEqual(accept(root)['status'], 'COMPLETE')
        final = load(root, 'review.json')
        final['confirmed_findings'] = []
        save(root, 'review.json', final)
        with self.assertRaisesRegex(ValueError, 'independent confirmation'):
            self.complete(root)
        self.assertEqual(accept(root)['status'], 'BLOCKED')

    def test_review_must_be_current_with_recheckpointed_role_artifact(self):
        root = example(self.temp.name)
        contract = load(root, 'delivery.json')
        contract['independent_review_required'] = True
        save(root, 'delivery.json', contract)
        feedback_fixture(root)
        self.complete(root)
        (root / 'business_analyst.md').write_text('New business finding after signoff.')
        checkpoint(root, 'business_analyst', 'complete', ['business_analyst.md'], 'Refreshed', 'fixture-business_analyst')
        with self.assertRaisesRegex(ValueError, 'no longer matches business_analyst.md'):
            self.complete(root)
        self.assertEqual(accept(root)['status'], 'BLOCKED')

    def test_no_findings_needs_a_specific_reason(self):
        root = initialize(self.temp.name, 'Issuer', 'ISSUER', '2026-11-15')
        for name in ('review.md', 'report.md'):
            (root / name).write_text('Independent review fixture')
        feedback_fixture(root)
        feedback = load(root, 'review-feedback.json')
        feedback['findings'] = []
        save(root, 'review-feedback.json', feedback)
        resolution = load(root, 'review-resolution.json')
        resolution.update(feedback_sha256=fingerprint(root, 'review-feedback.json'), resolutions=[])
        save(root, 'review-resolution.json', resolution)
        final = load(root, 'review.json')
        final.update(resolution_sha256=fingerprint(root, 'review-resolution.json'), confirmed_findings=[])
        save(root, 'review.json', final)
        with self.assertRaisesRegex(ValueError, 'no_findings_reason'):
            self.complete(root)
        feedback['no_findings_reason'] = 'Quarter and amount both matched the underlying statement.'
        save(root, 'review-feedback.json', feedback)
        resolution['feedback_sha256'] = fingerprint(root, 'review-feedback.json')
        save(root, 'review-resolution.json', resolution)
        final['resolution_sha256'] = fingerprint(root, 'review-resolution.json')
        save(root, 'review.json', final)
        self.complete(root)
        self.assertTrue(inspect(root)['roles']['independent_review']['resumable_complete'])
