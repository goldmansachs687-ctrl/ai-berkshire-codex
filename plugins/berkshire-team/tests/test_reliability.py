import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'
sys.path.insert(0, str(SCRIPTS))
from report_audit import extract_data_points
from audit_core import evaluate
from evidence_gate import audit
from knowledge import register, search, review
from research_run import initialize, checkpoint, inspect, resume_status, update_progress
from financial_rigor import verify_market_cap, cross_validate


def use_legacy_review(run):
    path = run/'run.json'
    state = json.loads(path.read_text())
    state.pop('independent_review_protocol')
    path.write_text(json.dumps(state))


def fact(**extra):
    result = dict(id='revenue', reported_value=100, fetched_value=100, fetched_source='filing.pdf p1')
    result.update(extra)
    return result


class AuditTests(unittest.TestCase):
    def test_empty_not_pass(self):
        self.assertEqual(evaluate([])['verdict'], 'INCOMPLETE')

    def test_missing_not_pass(self):
        self.assertEqual(evaluate([fact(fetched_value=None)])['verdict'], 'INCOMPLETE')

    def test_single_source_wrong_fails(self):
        self.assertEqual(evaluate([fact(fetched_value=80)])['verdict'], 'FAIL')

    def test_conflicting_second_fails(self):
        self.assertEqual(evaluate([fact(fetched_value2=80, fetched_source2='other')])['verdict'], 'FAIL')

    def test_unknown_reported_value_incomplete(self):
        self.assertEqual(evaluate([fact(reported_value=None)])['verdict'], 'INCOMPLETE')

    def test_table_empty_cells_preserve_period(self):
        points = extract_data_points('| Metric | FY2023 | FY2024 |\n|---|---|---|\n| Revenue | | 100 |')
        self.assertEqual(len(points), 1)
        self.assertIn('FY2024', points[0]['label'])

    def test_report_audit_ignores_dates_clocks_and_filing_reference_numbers(self):
        report = (
            '证据截止 18:27:27 · 行情采用 2026-11-17 美东常规收盘。\n'
            '| 指标 | 时点 | 合计 |\n'
            '| --- | --- | --- |\n'
            '| 资产负债表 | 2026-09-26 | 可出售证券合计 **1,369.35 亿美元** |\n'
            '| 常规收盘 | 2026-11-17 美东 16:00:01 | 351.91 美元/股 |\n'
            '| 待完成交易 | 10-Q 附注 8 | 9 月 26 日文件列示 1.5 亿美元现金 |\n'
            '| 票据发行 | 0001193125-26-354029 | 10 亿美元 |\n'
            'SEC 申报编号：0001193125-26-354029。\n'
        )
        points = extract_data_points(report)
        self.assertEqual([(point['label'], point['reported_value'], point['line_number'])
                          for point in points], [
            ('资产负债表 · 合计', 1369.35, 4),
            ('常规收盘 · 合计', 351.91, 5),
            ('待完成交易 · 合计', 1.5, 6),
            ('票据发行 · 合计', 10, 7),
        ])

    def test_extreme_decimals_are_structured_audit_failures(self):
        for row, reason in (
            (fact(reported_value='9E+999999', fetched_value='-9E+999999'), 'supported decimal range'),
            (fact(tolerance_pct='1e10000000'), 'tolerance must be between 0 and 5 percent'),
        ):
            with self.subTest(reason=reason):
                result = subprocess.run([sys.executable, '-B', str(SCRIPTS/'report_audit.py'), 'verdict',
                                         '--results', json.dumps([row]), '--output-json'],
                                        capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, 1, result.stderr)
                failure = json.loads(result.stdout)['fail_items'][0]
                self.assertIn(reason, failure['reason'])

    def test_source_missing_not_pass(self):
        self.assertEqual(evaluate([fact(fetched_source='')])['verdict'], 'INCOMPLETE')

    def test_negative_and_zero(self):
        self.assertEqual(evaluate([fact(reported_value=-100, fetched_value=-100)])['verdict'], 'PASS')
        self.assertEqual(evaluate([fact(reported_value=0, fetched_value=0)])['verdict'], 'PASS')
        self.assertEqual(evaluate([fact(reported_value=0, fetched_value=1)])['verdict'], 'FAIL')
        self.assertEqual(evaluate([fact(reported_value=0, fetched_value='1E-9999999')])['verdict'], 'FAIL')

    def test_nonfinite_and_boolean_fail(self):
        for value in ['NaN', 'Infinity', True, 'not a number']:
            with self.subTest(value=value):
                self.assertEqual(evaluate([fact(fetched_value=value)])['verdict'], 'FAIL')

    def test_duplicate_id_fails(self):
        self.assertEqual(evaluate([fact(), fact()])['verdict'], 'FAIL')

    def test_missing_required(self):
        self.assertEqual(evaluate([fact()], ['revenue', 'shares'])['verdict'], 'INCOMPLETE')

    def test_assumptions_not_facts(self):
        self.assertEqual(evaluate([fact(kind='assumption', rationale='scenario')])['verdict'], 'INCOMPLETE')
        result = evaluate([fact(), fact(id='pe', kind='assumption', rationale='sensitivity')])
        self.assertEqual(result['pass_count'], 1)
        self.assertEqual(result['excluded_count'], 1)

    def test_required_cannot_be_assumption(self):
        result = evaluate([fact(), fact(id='shares', kind='assumption', rationale='guess')], ['shares'])
        self.assertEqual(result['verdict'], 'INCOMPLETE')

    def test_independence_not_platform_count(self):
        row = fact(require_independent_sources=True, fetched_value2=100, fetched_source2='mirror', origin_group='issuer', origin_group2='issuer')
        self.assertEqual(evaluate([row])['verdict'], 'INCOMPLETE')
        row['origin_group2'] = 'independent-origin'
        self.assertEqual(evaluate([row])['verdict'], 'PASS')

    def test_same_source_url_cannot_count_twice(self):
        row = fact(fetched_source='https://example.org/filing#sales',
                   fetched_value2=100, fetched_source2='https://EXAMPLE.org/filing?utm_source=copy#income',
                   origin_group='issuer', origin_group2='another-label')
        for flag in ('require_independent_sources', 'require_second_source'):
            with self.subTest(flag=flag):
                self.assertEqual(evaluate([dict(row, **{flag: True})])['verdict'], 'INCOMPLETE')

    def test_cli_exit_codes_and_json(self):
        for records, code in [([], 2), ([fact()], 0), ([fact(fetched_value=80)], 1)]:
            result = subprocess.run([sys.executable, str(SCRIPTS/'report_audit.py'), 'verdict', '--results', json.dumps(records), '--output-json'], capture_output=True, text=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertIn('verdict', json.loads(result.stdout))


class EvidenceTests(unittest.TestCase):
    def ledger(self):
        dims = dict(metric='revenue', unit='million', currency='CNY', period='FY2025', basis='IFRS')
        observation = dict(dims, value=100, source='filing.pdf', locator='p1 revenue', accessed_at='2026-10-28', origin_group='issuer2025')
        return dict(required_claims=['revenue'], claims=[dict(dims, id='revenue', reported_value=100, observations=[observation])])

    def test_traceable_match(self):
        self.assertEqual(audit(self.ledger())['verdict'], 'PASS')

    def test_different_period_not_pass(self):
        data = self.ledger(); data['claims'][0]['observations'][0]['period'] = 'FY2024'
        self.assertEqual(audit(data)['verdict'], 'INCOMPLETE')

    def test_missing_locator_not_pass(self):
        data = self.ledger(); del data['claims'][0]['observations'][0]['locator']
        self.assertEqual(audit(data)['verdict'], 'INCOMPLETE')

    def test_fetched_field_cannot_bypass_metadata(self):
        data = self.ledger(); data['claims'][0].update(observations=[], fetched_value=100, fetched_source='fake')
        self.assertEqual(audit(data)['verdict'], 'INCOMPLETE')

    def test_no_declared_coverage_rejected(self):
        with self.assertRaises(ValueError): audit(dict(required_claims=[], claims=[]))

    def test_derived_requires_calculation(self):
        data = self.ledger(); data['claims'][0]['kind'] = 'derived'
        self.assertEqual(audit(data)['verdict'], 'INCOMPLETE')

    def test_document_hash_flags_mirror_with_different_origin_label(self):
        data = self.ledger()
        claim = data['claims'][0]
        claim['require_independent_sources'] = True
        original = claim['observations'][0]
        original['source_sha256'] = 'a' * 64
        mirror = dict(original, source='mirror.pdf', origin_group='another-label')
        claim['observations'].append(mirror)
        self.assertEqual(audit(data)['verdict'], 'INCOMPLETE')
        mirror['source_sha256'] = 'b' * 64
        self.assertEqual(audit(data)['verdict'], 'PASS')


class WorkflowTests(unittest.TestCase):
    def test_run_no_overwrite_and_artifact_integrity(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = initialize(temporary, '腾讯', '0700.HK', '2026-10-28')
            other = initialize(temporary, '腾讯', '0700.HK', '2026-10-28')
            self.assertNotEqual(run, other)
            with self.assertRaises(ValueError): checkpoint(run, 'business_analyst', 'complete', [], 'not done')
            (run/'business.md').write_text('first', encoding='utf-8')
            checkpoint(run, 'business_analyst', 'complete', ['business.md'], 'done')
            self.assertTrue(inspect(run)['roles']['business_analyst']['resumable_complete'])
            (run/'business.md').write_text('changed', encoding='utf-8')
            self.assertFalse(inspect(run)['roles']['business_analyst']['resumable_complete'])
            (run/'business.md').unlink()
            self.assertFalse(inspect(run)['roles']['business_analyst']['resumable_complete'])

    def test_review_invalidated_when_evidence_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = initialize(temporary, 'A', 'A', '2026-10-28')
            (run/'report.md').write_text('report')
            with self.assertRaises(ValueError): checkpoint(run, 'independent_review', 'complete', [], 'not done')
            with self.assertRaises(ValueError): checkpoint(run, 'independent_review', 'complete', ['report.md'], 'not done')
            (run/'review.md').write_text('review')
            use_legacy_review(run)
            checkpoint(run, 'independent_review', 'complete', ['review.md'], 'done', 'reviewer-agent')
            self.assertTrue(inspect(run)['roles']['independent_review']['resumable_complete'])
            (run/'evidence.json').write_text('{}')
            self.assertFalse(inspect(run)['roles']['independent_review']['resumable_complete'])

    def test_review_rejects_empty_missing_id_and_reused_researcher(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = initialize(temporary, 'A', 'A', '2026-10-28')
            (run/'report.md').write_text('report')
            (run/'review.md').write_text('   \n')
            with self.assertRaisesRegex(ValueError, 'empty review artifact'):
                checkpoint(run, 'independent_review', 'complete', ['review.md'], 'done', 'reviewer-agent')
            (run/'review.md').write_text('review')
            with self.assertRaisesRegex(ValueError, 'reviewer agent ID'):
                checkpoint(run, 'independent_review', 'complete', ['review.md'], 'done')
            (run/'business.md').write_text('business research')
            checkpoint(run, 'business_analyst', 'complete', ['business.md'], 'done', 'researcher-agent')
            with self.assertRaisesRegex(ValueError, 'must not be one of'):
                checkpoint(run, 'independent_review', 'complete', ['review.md'], 'done', 'researcher-agent')
            self.assertEqual(inspect(run)['roles']['independent_review']['status'], 'pending')

    def test_legacy_review_without_reviewer_is_not_resumable(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = initialize(temporary, 'A', 'A', '2026-10-28')
            (run/'report.md').write_text('report')
            (run/'review.md').write_text('review')
            use_legacy_review(run)
            checkpoint(run, 'independent_review', 'complete', ['review.md'], 'done', 'reviewer-agent')
            state = json.loads((run/'run.json').read_text())
            del state['roles']['independent_review']['agent_id']
            (run/'run.json').write_text(json.dumps(state))
            self.assertFalse(inspect(run)['roles']['independent_review']['resumable_complete'])

    def test_outside_artifact_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = initialize(temporary, 'A', 'A', '2026-10-28')
            (Path(temporary)/'outside.md').write_text('x')
            with self.assertRaises(ValueError): checkpoint(run, 'business_analyst', 'complete', ['../outside.md'], 'invalid')

    def test_progress_synchronizes_top_level_phase_and_next_action(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = initialize(temporary, 'A', 'A', '2026-10-28')
            update_progress(run, 'start', question='Question?', next_action='Start research')
            state = json.loads((run / 'run.json').read_text(encoding='utf-8'))
            self.assertEqual((state['phase'], state['next_action']), ('setup', 'Start research'))
            update_progress(run, 'stage', stage='research', note='Entering research', next_action='Run four roles')
            state = json.loads((run / 'run.json').read_text(encoding='utf-8'))
            self.assertEqual((state['phase'], state['next_action']), ('research', 'Run four roles'))
            update_progress(run, 'event', note='Role milestone', next_action='Prepare debate brief')
            state = json.loads((run / 'run.json').read_text(encoding='utf-8'))
            self.assertEqual((state['phase'], state['next_action']), ('research', 'Prepare debate brief'))

    def test_delivered_stage_records_summary_and_resume_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = initialize(temporary, '拼多多', 'PDD', '2026-11-24')
            update_progress(run, 'start', question='Low-price moat?', next_action='Research')
            update_progress(run, 'stage', stage='research', note='Start research', next_action='Debate')
            for index, role in enumerate(('business_analyst', 'financial_analyst', 'industry_researcher', 'risk_assessor')):
                artifact = f'{role}.md'
                (run / artifact).write_text(f'{role} notes', encoding='utf-8')
                checkpoint(run, role, 'running', [], 'working', f'agent-{index}')
                checkpoint(run, role, 'complete', [artifact], 'done', f'agent-{index}')
            (run / 'debate-basis.md').write_text('neutral facts', encoding='utf-8')
            update_progress(run, 'stage', stage='debate', note='Start debate', next_action='Exchange')
            for side, role in (('bull', 'bull_case'), ('bear', 'bear_case')):
                opening = f'{side}-opening.md'
                case = f'{side}-case.md'
                (run / opening).write_text(f'Independent {side} opening.', encoding='utf-8')
                (run / case).write_text(f'{side} case', encoding='utf-8')
                checkpoint(run, role, 'running', [], 'opening', f'debater-{side}')
                checkpoint(run, role, 'waiting', [opening], 'sealed', f'debater-{side}')
            for side, role in (('bull', 'bull_case'), ('bear', 'bear_case')):
                opposite = 'bear' if side == 'bull' else 'bull'
                opening = f'{side}-opening.md'
                questions = f'{side}-questions.json'
                (run / questions).write_text(json.dumps([
                    dict(dispute_id=issue, target=f'Independent {opposite} opening.', question='What changes your view?')
                    for issue in ('margin', 'cash')
                ]), encoding='utf-8')
                checkpoint(run, role, 'running', [], 'questioning', f'debater-{side}')
                checkpoint(run, role, 'waiting', [opening, questions], 'questions filed', f'debater-{side}')
            for side, role in (('bull', 'bull_case'), ('bear', 'bear_case')):
                opening = f'{side}-opening.md'
                questions = f'{side}-questions.json'
                replies = f'{side}-replies.json'
                case = f'{side}-case.md'
                (run / replies).write_text(json.dumps([
                    dict(dispute_id=issue, response='Observation', concession='Testable next quarter',
                         position_before='Initial', position_after='Retained',
                         change_trigger='Next Q4 release', source_locator='Q3 filing p.4')
                    for issue in ('margin', 'cash')
                ]), encoding='utf-8')
                checkpoint(run, role, 'running', [], 'replying', f'debater-{side}')
                checkpoint(run, role, 'complete', [case, opening, questions, replies], 'replied', f'debater-{side}')
            update_progress(run, 'stage', stage='valuation', note='Debate passed', next_action='Write report')
            self.assertEqual(resume_status(run)['status'], 'IN_PROGRESS')
            (run / 'report.md').write_text('# Report\n', encoding='utf-8')
            dims = dict(metric='revenue', unit='billion', currency='CNY', period='FY2025', basis='GAAP')
            obs = dict(dims, value=100, source='filing.pdf', locator='p1', accessed_at='2026-11-24', origin_group='sec')
            gap = dict(dims, id='temu_operating_profit', label='Temu 独立营业利润', reported_value=None, observations=[])
            ledger = dict(required_claims=['revenue', 'temu_operating_profit'],
                          claims=[dict(dims, id='revenue', reported_value=100, observations=[obs]), gap])
            (run / 'evidence.json').write_text(json.dumps(ledger, ensure_ascii=False), encoding='utf-8')
            (run / 'evidence-audit.json').write_text(json.dumps(audit(ledger), ensure_ascii=False), encoding='utf-8')
            update_progress(run, 'stage', stage='delivered', note='正式报告与117项核对已交付',
                            next_action='按下一季披露追踪营销费用与收费持续性')
            state = json.loads((run / 'run.json').read_text(encoding='utf-8'))
            self.assertEqual(state['phase'], 'delivered')
            self.assertEqual(state['delivery_summary']['status'], 'DELIVERED')
            self.assertEqual(state['delivery_summary']['disclosure_gaps'], ['temu_operating_profit: Temu 独立营业利润'])
            resumed = resume_status(run)
            self.assertEqual(resumed['status'], 'DELIVERED')
            self.assertEqual(resumed['stage'], 'delivered')
            self.assertEqual(resumed['report'], 'report.md')
            self.assertEqual(resumed['evidence_audit']['pass_count'], 1)
            self.assertEqual(resumed['limitations'], ['temu_operating_profit: Temu 独立营业利润'])

    def test_registry_and_changed_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); library = root/'library'
            file = root/'notes.md'; file.write_text('第3页\n维护性资本开支\n直接影响所有者收益\n', encoding='utf-8')
            row = register(library, file, 'My notes', 'note')
            self.assertEqual(row['reviewed_sections'], [])
            self.assertEqual(len(search(library, '资本开支')['matches']), 1)
            self.assertEqual(len(search(library, '资本开支 所有者收益')['matches']), 1)
            review(library, row['id'], 'p3', 'read context')
            file.write_text('new content', encoding='utf-8')
            self.assertEqual(search(library, 'new')['matches'], [])
            updated = register(library, file, 'My notes', 'note')
            self.assertEqual(updated['reviewed_sections'], [])

    def test_pdf_registration_does_not_claim_read(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); file = root/'book.pdf'; file.write_bytes(b'%PDF test fixture')
            row = register(root/'library', file, 'Book', 'book')
            self.assertEqual(row['state'], 'registered')
            result = search(root/'library', 'Book')
            self.assertFalse(result['matches'])
            self.assertTrue(result['unavailable'])

    def test_non_utf8_rejected_before_registry_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); file = root/'bad.md'; file.write_bytes(b'\xff')
            with self.assertRaises(UnicodeDecodeError): register(root/'library', file, 'Bad', 'note')
            self.assertFalse((root/'library/manifest.json').exists())


class RigorTests(unittest.TestCase):
    def quiet(self, fn, *args):
        with contextlib.redirect_stdout(io.StringIO()): return fn(*args)

    def test_marketcap_discrepancy_and_zero(self):
        self.assertFalse(self.quiet(verify_market_cap, 10, 100, 980))
        self.assertFalse(self.quiet(verify_market_cap, 10, 100, 0))
        self.assertTrue(self.quiet(verify_market_cap, 10, 100, 1000))

    def test_negative_median_and_zero_cannot_pass(self):
        self.assertFalse(self.quiet(cross_validate, 'loss', {'a': -100, 'b': -120})['all_consistent'])
        self.assertFalse(self.quiet(cross_validate, 'loss', {'a': -1, 'b': 1})['all_consistent'])
        with self.assertRaises(ValueError): self.quiet(cross_validate, 'revenue', {'one': 100})


if __name__ == '__main__': unittest.main()
