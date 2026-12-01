from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import example, load, save
from debate_codex import WorkerFailure
try:
    from research_live_debate import run_live_debate
except ModuleNotFoundError as exc:
    if exc.name not in ('langgraph', 'langgraph.checkpoint', 'langgraph.checkpoint.sqlite', 'langsmith'):
        raise
    MISSING_DEBATE_DEPENDENCY = exc.name
else:
    MISSING_DEBATE_DEPENDENCY = None
from research_exchange import check_follow_up
from research_conditions import record_conditions
from research_debate import check_debate
from research_run import inspect, update_progress


@unittest.skipIf(MISSING_DEBATE_DEPENDENCY, f'Requires optional debate dependency: {MISSING_DEBATE_DEPENDENCY}')
class SharedFollowUp(unittest.TestCase):
    def test_an_opening_failure_before_session_registration_remains_diagnostic(self):
        def worker(*_args):
            raise WorkerFailure('nonzero_exit', exit_code=2, diagnostic='sandbox_or_filesystem')

        with TemporaryDirectory() as temporary:
            root = example(temporary)
            update_progress(root, 'start', question='Synthetic fixture', next_action='Debate')
            update_progress(root, 'stage', stage='research', note='Synthetic research done', next_action='Debate')
            (root / 'debate-basis.md').write_text('Synthetic setup.\n', encoding='utf-8')
            save(root, 'debate-brief.json', {'facts': 'Synthetic', 'sources': {},
                 'issues': [{'dispute_id': 'fixture', 'topic': 'A synthetic issue'}]})
            with self.assertRaisesRegex(ValueError, 'nonzero_exit.*sandbox_or_filesystem'):
                run_live_debate(root, worker=worker)
            receipts = list((root / '.debate-graph').glob('opening-*.failure.json'))
            self.assertTrue(receipts)
            for receipt in receipts:
                failure = load(receipt.parent, receipt.name)
                self.assertIn(failure['role'], {'bull_case', 'bear_case'})
                self.assertEqual(failure, {
                    'role': failure['role'], 'step': 'opening', 'session_recorded': False,
                    'reason': 'nonzero_exit', 'exit_code': 2, 'diagnostic': 'sandbox_or_filesystem',
                })
                self.assertEqual(inspect(root)['roles'][failure['role']]['status'], 'pending')

    def test_shared_question_resumes_original_workers_and_is_idempotent(self):
        with TemporaryDirectory() as temporary:
            self.run_case(temporary, requested_by='leader', available=True, interrupt=True)

    def test_reviewer_can_request_shared_follow_up(self):
        with TemporaryDirectory() as temporary:
            self.run_case(temporary, requested_by='reviewer', available=True)

    def test_unavailable_material_defers_without_dispatch(self):
        with TemporaryDirectory() as temporary:
            self.run_case(temporary, requested_by='reviewer', available=False)

    def test_parallel_inputs_survive_the_two_sided_follow_up_and_resume(self):
        with TemporaryDirectory() as temporary:
            self.run_case(temporary, requested_by='reviewer', available=True, parallel=True)

    def run_case(self, temporary, requested_by, available, interrupt=False, parallel=False):
        root = example(temporary)
        issues = ('cloud_growth', 'capital_efficiency')
        if parallel:
            state = load(root, 'run.json')
            state['debate_protocol'] = 6
            save(root, 'run.json', state)
        update_progress(root, 'start', question='Alphabet fixture', next_action='Read')
        update_progress(root, 'stage', stage='research', note='Research done', next_action='Debate')
        (root / 'debate-basis.md').write_text('Frozen Alphabet operating assumptions.\n')
        if available:
            (root / 'capital-evidence.md').write_text('Simulated matched-cohort incremental sales to capital: 1.2.\n')
        save(root, 'debate-brief.json', {
            'facts': 'Controlled test using fictional disclosure and the frozen Alphabet debate topics.',
            'output_language': 'English',
            'issues': [{'dispute_id': issue, 'topic': issue, 'driver': issue, 'period': 'Y2', 'unit': 'ratio'}
                       for issue in issues],
            'sources': {'cohort': {'path': 'capital-evidence.md', 'description': 'Simulated cohort',
                                   'first_line': 1, 'last_line': 1}},
        })
        question = 'Does the matched cohort support changing middle-period incremental sales to capital?'
        calls, shared = [], []
        interrupted = False

        def worker(instruction, inputs, fields, session, started):
            nonlocal interrupted
            side = 'bull' if '多方' in instruction else 'bear' if '空方' in instruction else 'reviewer'
            if 'counterevidence' in fields:
                step = 'opening'
            elif 'concession' in fields:
                step = 'replies'
            elif 'change_trigger' in fields:
                step = 'follow_up'
            elif 'question' in fields:
                step = 'questions'
            else:
                step = 'review'
                self.assertIn('decision=accept、target=none', instruction)
            if step not in {'opening', 'review'} or (step == 'review' and 'prior_review' in inputs):
                self.assertEqual(session, side)
            started(side)
            calls.append((side, step))
            if step == 'follow_up':
                shared.append((side, inputs['shared_questions']))
                if interrupt and side == 'bear' and not interrupted:
                    interrupted = True
                    raise WorkerFailure('timeout')
            rows = []
            assigned = ('capital_efficiency',) if step == 'follow_up' else issues
            for issue in assigned:
                row = dict.fromkeys(fields, 'fixture')
                row['dispute_id'] = issue
                if 'input_low' in fields:
                    self.assertIn('model_definitions', inputs)
                    low = '1.2' if step == 'follow_up' and side == 'bull' else '1' if side == 'bull' else '0.7'
                    row.update(input_low=low, input_high=low, input_gap='')
                if step == 'opening':
                    row.update(position=f'{side} initial prediction for {issue}')
                elif step == 'questions':
                    opposing = 'bear' if side == 'bull' else 'bull'
                    row.update(target=f'{opposing} initial prediction for {issue}', question='What would change this?')
                elif step == 'replies':
                    row.update(position_after=f'{side} original prediction for {issue}', evidence_id='', request_reason='')
                elif step == 'follow_up':
                    prior = inputs['prior_predictions'][issue]
                    row.update(position_before=prior, position_after=prior if side == 'bear' else 'S/C 1.2',
                               decision='retain' if side == 'bear' else 'update', parameter='mid_sales_to_capital',
                               period='Y4–Y12', source_locator='capital-evidence.md:1')
                elif requested_by == 'reviewer' and inputs.get('allow_follow_up') and issue == 'capital_efficiency':
                    row.update(decision='follow_up', target='both', instruction=question, evidence_id='cohort')
                else:
                    row.update(decision='accept', target='none', instruction='', evidence_id='')
                if 'input_low' in fields:
                    row['period'] = 'Y2–Y3' if side == 'bull' else 'Y3–Y5'
                    if side == 'bear' and issue == 'cloud_growth':
                        row.update(input_low='', input_high='', input_gap='Comparable renewal cohorts are missing.')
                rows.append(row)
            return {'agent_id': side, 'rows': rows}

        if requested_by == 'leader':
            paused = run_live_debate(root, worker=worker, pause_after_replies=True)
            self.assertEqual(paused['status'], 'PAUSED')
            save(root, 'debate-follow-up-request.json', [{'dispute_id': 'capital_efficiency', 'question': question,
                                                          'reason': 'Distinguishes valuation inputs', 'evidence_id': 'cohort'}])
            with self.assertRaisesRegex(ValueError, 'reason=timeout'):
                run_live_debate(root, resume=True, worker=worker)
            self.assertEqual(load(root / '.debate-graph', 'follow_up-bear_case.failure.json'), {
                'role': 'bear_case', 'step': 'follow_up', 'session_recorded': True, 'reason': 'timeout',
            })
            self.assertEqual(inspect(root)['roles']['bear_case']['status'], 'failed')
            completed = ('bull-opening.md', 'bear-opening.md', 'bull-questions.json', 'bear-questions.json',
                         'bull-replies.json', 'bear-replies.json', 'bull-follow-up.json')
            before = {name: (root / name).read_bytes() for name in completed}
            call_count = len(calls)
            output = run_live_debate(root, resume=True, worker=worker)
            self.assertEqual(calls[call_count:], [('bear', 'follow_up'), ('reviewer', 'review')])
            self.assertEqual({name: (root / name).read_bytes() for name in completed}, before)
        else:
            output = run_live_debate(root, worker=worker)
        self.assertEqual(output['status'], 'COMPLETE')
        self.assertEqual(output['revision_rounds'], 1)
        if parallel:
            positions = load(root, 'debate-positions.json')
            self.assertEqual(positions['capital_efficiency']['bull']['low'], '1.2')
            self.assertEqual(positions['capital_efficiency']['bear']['low'], '0.7')
            self.assertEqual(positions['capital_efficiency']['comparison_period'], 'Y2')
            self.assertEqual(positions['capital_efficiency']['bull']['period'], 'Y2–Y3')
            self.assertEqual(positions['capital_efficiency']['bear']['period'], 'Y3–Y5')
            self.assertEqual(positions['cloud_growth']['bull']['source'], 'bull-replies.json')
            self.assertEqual(positions['capital_efficiency']['bull']['source'], 'bull-follow-up.json')
        request = check_follow_up(root, inspect(root)['roles'], set(issues))['capital_efficiency']
        self.assertEqual(request['requested_by'], requested_by)
        self.assertEqual(request['status'], 'asked' if available else 'deferred')
        self.assertEqual(request['question'], question)
        if available:
            self.assertEqual([side for side, _ in shared], ['bull', 'bear'] + (['bear'] if interrupt else []))
            self.assertTrue(all(items == shared[0][1] for _, items in shared))
            self.assertEqual(load(root, 'bull-follow-up.json')[0]['decision'], 'update')
            self.assertEqual(load(root, 'bear-follow-up.json')[0]['decision'], 'retain')
        else:
            self.assertFalse(shared)
        count = len(calls)
        tracked = ('debate-follow-up.json', 'cross-examination.md', 'run.json')
        original = {name: (root / name).read_bytes() for name in tracked}
        self.assertEqual(run_live_debate(root, resume=True, worker=worker), output)
        self.assertEqual(len(calls), count)
        self.assertEqual({name: (root / name).read_bytes() for name in tracked}, original)
        if parallel:
            self.check_partial_valuation(root, issues, positions)

    def check_partial_valuation(self, root, issues, positions):
        challenge = {'questions': load(root, 'debate-transcript.json'), 'disagreements': []}
        checks, recomputed, model_inputs, conditions = [], [], {}, []
        for issue in issues:
            dispute = dict(id=issue, metric=issue, material=True, driver=issue, verdict='parallel',
                           test='Next disclosed cohort', impact_unit='per_share', side_inputs={},
                           period_mapping={'bull': 'Use the overlap in Y2 and revert after Y3.',
                                           'bear': 'Use the common assumption until Y3, then revert after Y5.'})
            for side, key in [('bull', 'base_check'), ('bear', 'counter_check')]:
                view = positions[issue][side]
                dispute[side] = view['position']
                dispute['side_inputs'][side] = view['low'] or None
                if view['gap']:
                    continue
                name = side + '_' + issue
                dispute[key] = name
                model_inputs[name] = view['low']
                pointer = {'file': 'side-inputs.json', 'pointer': '/' + name}
                checks.append(dict(name=name, expression=f'{issue} * 10', variables={issue: pointer},
                                   expected={'file': 'result.json', 'pointer': '/' + name}))
                recomputed.append(dict(name=name, recomputed=str(float(view['low']) * 10)))
            challenge['disagreements'].append(dispute)
            conditions.append(dict(dispute_id=issue, parameter=issue, period='Y2', metric=issue, unit='ratio',
                                   observation_period='FY2027', measurement_basis='Comparable cohorts', metric_kind='operating',
                                   period_end='2027-12-31', deadline='2028-03-01', operator='>=', threshold='1',
                                   if_met='Revisit bear range.', if_not_met='Revisit bull range.', if_missing='Hold both.',
                                   evidence=dict(source='source.md', locator='Synthetic filing')))
        save(root, 'side-inputs.json', model_inputs)
        save(root, 'challenges.json', challenge)
        save(root, 'conditions-input.json', conditions)
        registered = record_conditions(root, root / 'conditions-input.json')
        self.assertEqual(registered['conditions'][0]['final_positions']['bear']['period'], 'Y3–Y5')
        def verify():
            return check_debate(root, load(root, 'run.json'), challenge, dict(checks=checks), recomputed)
        partial, complete = verify()
        self.assertEqual(partial['bull_per_share'], '10.0')
        self.assertIsNone(partial['bear_per_share'])
        self.assertIsNone(partial['bull_minus_bear_per_share'])
        self.assertEqual(float(complete['bull_minus_bear_per_share']), 5)
        cloud = challenge['disagreements'][0]
        mapping = cloud['period_mapping'].pop('bull')
        save(root, 'challenges.json', challenge)
        with self.assertRaisesRegex(ValueError, 'bull'):
            verify()
        cloud['period_mapping']['bull'] = mapping
        save(root, 'challenges.json', challenge)
        positions['cloud_growth']['bear']['period'] = 'Y2'
        save(root, 'debate-positions.json', positions)
        with self.assertRaisesRegex(ValueError, 'original submissions'):
            verify()
        cloud['counter_check'] = 'bull_cloud_growth'
        with self.assertRaisesRegex(ValueError, 'without an estimate'):
            verify()
