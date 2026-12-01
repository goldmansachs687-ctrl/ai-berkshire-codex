import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from make_delivery_examples import example, load, save, review, SCRIPTS, ROLES
from research_run import checkpoint, update_progress
from research_conditions import record_conditions
from research_exchange import final_positions


# Each side submits its own synthetic estimate and forecast horizon.
DEBATE_INPUTS = {
    "multiple": {"bull": "10", "bear": "9", "unit": "times"},
    "revenue": {"bull": "100", "bear": "110", "unit": "USD million"},
}


class DeliveryCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = example(self.temp.name)

    def run_gate(self, status, root=None):
        root = root or self.root
        result = subprocess.run([sys.executable, str(SCRIPTS/'delivery_gate.py'), '--run', str(root), '--json'], capture_output=True, text=True)
        data = json.loads(result.stdout)
        self.assertEqual(data['status'], status, data)
        self.assertEqual(result.returncode, {'COMPLETE':0,'LIMITED':2,'BLOCKED':1}[status], result.stderr)
        return data

    def test_tracked_debate_and_feedback_are_required_and_bound(self):
        def stage(value):
            update_progress(self.root, 'stage', stage=value, note='Synthetic transition', next_action='Continue')

        update_progress(self.root, 'start', question='Synthetic <question>', next_action='Dispatch',
                        display_timezone='Asia/Hong_Kong')
        page = self.root/'progress.html'
        self.assertIn('Synthetic &lt;question&gt;', page.read_text(encoding='utf-8'))
        inode = page.stat().st_ino
        stage('research')
        self.assertEqual(page.stat().st_ino, inode)
        with self.assertRaisesRegex(ValueError, 'debate-basis.md'):
            stage('debate')
        (self.root/'debate-basis.md').write_text('Frozen comparable assumptions and issues.', encoding='utf-8')
        stage('debate')
        with self.assertRaisesRegex(ValueError, 'two valid debate'):
            stage('valuation')
        issues = {key: dict(dispute_id=key, topic=key, driver=key, period='FY2026', unit=values['unit'])
                  for key, values in DEBATE_INPUTS.items()}
        save(self.root, 'debate-brief.json', dict(facts='Synthetic historical revenue and scenario assumptions.',
             sources={'filing': dict(path='source.md', description='Fictional disclosure', first_line=1, last_line=1)},
             issues=list(issues.values())))
        roles = {'bull_case': 'bull-case.md', 'bear_case': 'bear-case.md'}
        checkpoint(self.root, 'bull_case', 'running', [], 'Opening', 'fixture-bull')
        with self.assertRaisesRegex(ValueError, 'bull-opening.md'):
            checkpoint(self.root, 'bull_case', 'waiting', [], 'No opening', 'fixture-bull')
        (self.root/'bull-opening.md').write_text('Independent bull opening.', encoding='utf-8')
        checkpoint(self.root, 'bull_case', 'waiting', ['bull-opening.md'], 'Waiting for exchange', 'fixture-bull')
        with self.assertRaises((ValueError, FileNotFoundError)):
            checkpoint(self.root, 'bull_case', 'running', [], 'Premature exchange', 'fixture-bull')
        self.assertIn('<b>0</b> 个子智能体运行中', page.read_text(encoding='utf-8'))
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            checkpoint(self.root, 'bear_case', 'running', [], 'Cannot share identity', 'fixture-bull')
        (self.root/'bear-opening.md').write_text('Independent bear opening.', encoding='utf-8')
        checkpoint(self.root, 'bear_case', 'running', [], 'Opening', 'fixture-bear')
        checkpoint(self.root, 'bear_case', 'waiting', ['bear-opening.md'], 'Waiting', 'fixture-bear')
        for role, file in roles.items():
            side = role.split('_')[0]
            opposite = 'bear' if side == 'bull' else 'bull'
            agent = 'fixture-' + side
            checkpoint(self.root, role, 'running', [], 'Question round', agent)
            (self.root/file).write_text('Synthetic case and opposing response.', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'question sets'):
                checkpoint(self.root, role, 'complete', [file, side+'-opening.md'], 'Skipped round', agent)
            save(self.root, side+'-questions.json', [
                dict(dispute_id=issue, target=f'Independent {opposite} opening.',
                     question='What would change your view?') for issue in ('multiple', 'revenue')])
            checkpoint(self.root, role, 'waiting', [side+'-opening.md', side+'-questions.json'],
                       'Questions filed', agent)
            if side == 'bull':
                with self.assertRaisesRegex(ValueError, 'bear-questions.json'):
                    checkpoint(self.root, role, 'running', [], 'Premature reply', agent)
        for role, file in roles.items():
            side = role.split('_')[0]
            agent = 'fixture-' + side
            checkpoint(self.root, role, 'running', [], 'Reply round', agent)
            save(self.root, side+'-replies.json', [
                dict(dispute_id=issue, response='A new observation.', concession='Testable only later.',
                     position_before='Opening estimate', position_after=DEBATE_INPUTS[issue][side],
                     period='FY2026', input_low=DEBATE_INPUTS[issue][side], input_high=DEBATE_INPUTS[issue][side],
                     input_gap='',
                     change_trigger='Observe FY2026 report', source_locator='FY2025 report, page 10')
                for issue in ('multiple', 'revenue')])
            checkpoint(self.root, role, 'complete',
                       [file, side+'-opening.md', side+'-questions.json', side+'-replies.json'], 'Filed', agent)
        save(self.root, 'debate-positions.json', final_positions(self.root, issues, load(self.root, 'run.json')['roles']))
        self.add_controlled_debates()
        stage('valuation')
        with self.assertRaisesRegex(ValueError, 'debate-ruling.md'):
            stage('review')
        for file in ('debate-ruling.md', 'leader-feedback.md'):
            (self.root/file).write_text('Synthetic decision and follow-up.', encoding='utf-8')
        contract = load(self.root, 'delivery.json')
        contract['participants'].extend(['fixture-bull', 'fixture-bear'])
        save(self.root, 'delivery.json', contract)
        conditions = [dict(
            dispute_id=driver, parameter=driver, period='FY2026', metric='reported_revenue',
            metric_kind='operating', unit='USD million', measurement_basis='FY2026 GAAP revenue',
            observation_period='FY2026', period_end='2026-12-31', deadline='2027-03-01',
            operator='>=', threshold='105', if_met='Compare realized growth with the 110 forecast.',
            if_not_met='Revisit the price multiple against the slower revenue outcome.',
            if_missing='Keep both estimates until the next fictional disclosure.',
            evidence=dict(source='source.md', locator='line 1', local_file='source.md'),
        ) for driver in DEBATE_INPUTS]
        save(self.root, 'conditions-input.json', conditions)
        registered = record_conditions(self.root, self.root/'conditions-input.json')
        self.assertEqual({item['dispute_id'] for item in registered['conditions']}, set(DEBATE_INPUTS))
        stage('review')
        with self.assertRaisesRegex(ValueError, 'BLOCKED'):
            stage('complete')
        checkpoint(self.root, 'independent_review', 'running', [], 'Independent review', 'fixture-reviewer')
        audit = load(self.root, 'review.json')
        audit['debate_judgments'] = [
            dict(dispute_id=issue, strongest_evidence='FY2025 annual filing',
                 directness='Answers the data limitation', independent_judgment='Retain until disclosure',
                 assumption_impact='Sensitivity validated', decision='revise')
            for issue in ('multiple', 'revenue')]
        save(self.root, 'review.json', audit)
        review(self.root)
        self.assertTrue(any('requires debate revision' in i['reason'] for i in self.run_gate('BLOCKED')['issues']))
        for judgment in audit['debate_judgments']:
            judgment['decision'] = 'accept'
        save(self.root, 'review.json', audit)
        checkpoint(self.root, 'independent_review', 'running', [], 'Review revised decision', 'fixture-reviewer')
        review(self.root)
        stage('complete')
        self.assertIn('href="./leader-feedback.md"', page.read_text(encoding='utf-8'))
        self.assertNotIn('http-equiv="refresh"', page.read_text(encoding='utf-8'))
        verified = self.run_gate('COMPLETE')
        self.assertEqual([x['delta'] for x in verified['debate_checks']], ['-100', '100'])
        for result in verified['debate_checks']:
            expected = DEBATE_INPUTS[result['id']]
            self.assertEqual(result['side_inputs'], {side: expected[side] for side in ('bull', 'bear')})
            self.assertEqual(int(result['bull_per_share']) - int(result['bear_per_share']),
                             int(result['bull_minus_bear_per_share']))
        self.assertIn('最近登记', page.read_text(encoding='utf-8'))
        state_script = (self.root/'progress-state.js').read_text(encoding='utf-8')
        self.assertTrue(state_script.startswith('window.berkshireProgress('))
        self.assertIn('"terminal": true', state_script)
        challenges = load(self.root, 'challenges.json')
        questions = challenges['questions']
        challenges['questions'] = questions[:-1]
        save(self.root, 'challenges.json', challenges)
        self.assertTrue(any('both directions' in i['reason'] for i in self.run_gate('BLOCKED')['issues']))
        challenges['questions'] = questions
        original = questions[0]['response']
        questions[0]['response'] = 'Leader paraphrase presented as original.'
        save(self.root, 'challenges.json', challenges)
        self.assertTrue(any('transcript differs' in i['reason'] for i in self.run_gate('BLOCKED')['issues']))
        questions[0]['response'] = original
        save(self.root, 'challenges.json', challenges)
        original = challenges['disagreements'][0]['verdict']
        challenges['disagreements'][0]['verdict'] = 'update'
        save(self.root, 'challenges.json', challenges)
        self.assertTrue(any('independent bull and bear model inputs' in i['reason'] for i in self.run_gate('BLOCKED')['issues']))
        challenges['disagreements'][0]['verdict'] = original
        save(self.root, 'challenges.json', challenges)
        model = load(self.root, 'valuation.json')
        model['checks'][2]['variables']['multiple'] = model['checks'][1]['variables']['multiple']
        save(self.root, 'valuation.json', model)
        outputs = load(self.root, 'valuation-result.json')
        outputs['alternate_revenue'] = 990
        save(self.root, 'valuation-result.json', outputs)
        self.assertTrue(any('only the stated driver' in i['reason'] for i in self.run_gate('BLOCKED')['issues']))
        (self.root/'leader-feedback.md').write_text('Changed feedback.', encoding='utf-8')
        self.run_gate('BLOCKED')
        stage('valuation')
        self.assertNotIn('href="./leader-feedback.md"', page.read_text(encoding='utf-8'))
        self.assertEqual(load(self.root, 'run.json')['roles']['independent_review']['status'], 'pending')

    def add_controlled_debates(self):
        manifest = load(self.root, 'valuation.json')
        ledger = load(self.root, 'evidence.json')
        inputs = load(self.root, 'inputs.json')
        outputs = load(self.root, 'valuation-result.json')
        questions, disagreements = [], []
        for driver, alternate, result in [('multiple', 9, 900), ('revenue', 110, 1100)]:
            key = 'alternate_' + driver
            inputs[key], outputs[key] = alternate, result
            rationale = 'Synthetic competing assumption.'
            ledger['claims'].append(dict(id=key, kind='assumption', reported_value=alternate, rationale=rationale))
            manifest['key_inputs'].append(dict(file='inputs.json', pointer='/'+key, claim_id=key, rationale=rationale))
            baseline = manifest['checks'][0]
            variables = dict(baseline['variables'], **{driver:dict(file='inputs.json', pointer='/'+key)})
            manifest['checks'].append(dict(name=key, expression=baseline['expression'], variables=variables,
                                          expected=dict(file='valuation-result.json', pointer='/'+key)))
            disagreements.append(dict(id=driver, question=driver, metric=driver+' FY2026 USD or multiple',
                material=True, status='resolved', resolution='Compare same model inputs.', evidence=['source.md'],
                bull='Upper assumption', bear='Lower assumption', test='Observe FY2026 report.',
                verdict='parallel', driver=driver, impact_unit='per_share', base_check=baseline['name'],
                counter_check=key, side_inputs={side: DEBATE_INPUTS[driver][side] for side in ('bull', 'bear')},
                decisive_evidence='Available filings support retaining the base pending disclosure.'))
            for sender, receiver in [('bull','bear'), ('bear','bull')]:
                questions.append({'question':'What would change your view?', 'response':'A new observation.',
                                  'from':sender, 'to':receiver, 'dispute_id':driver, 'concession':'Testable only later.',
                                  'evidence':[sender+'-opening.md', receiver+'-case.md']})
        for name, data in [('valuation.json',manifest), ('evidence.json',ledger), ('inputs.json',inputs),
                           ('valuation-result.json',outputs), ('challenges.json',dict(questions=questions, disagreements=disagreements))]:
            save(self.root, name, data)

    def test_complete_real_cli(self):
        data=self.run_gate('COMPLETE')
        self.assertEqual(data['evidence_gate']['verdict'],'PASS')
        self.assertEqual(data['model_checks'][0]['recomputed'],'1000')
        self.assertEqual(data['valuation_methods']['owner_earnings_epv']['values']['per_share'], '12')
        self.assertEqual({name for name, row in data['valuation_methods'].items()
                          if row['status'] == 'insufficient_evidence'},
                         {'sotp', 'forward_comps', 'fcff_dcf', 'forward_pe'})
        for file in ('review-feedback.json', 'review-resolution.json', 'valuation-methods-input.json',
                     'valuation-methods.json'):
            self.assertIn(file, {row['path'] for row in data['dependencies']})
        result=subprocess.run([sys.executable,str(SCRIPTS/'delivery_gate.py'),'--run',str(self.root)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0);self.assertIn('COMPLETE (exit 0)',result.stdout)

    def test_pending_empty_evidence_fake_complete_review_blocked(self):
        data=self.run_gate('BLOCKED',example(self.temp.name,'blocked'))
        self.assertEqual(data['evidence_gate']['verdict'],'INCOMPLETE')
        self.assertTrue(any(i['check']=='workflow.business_analyst' for i in data['issues']))

    def test_objective_gap_limited_real_cli(self):
        data=self.run_gate('LIMITED',example(self.temp.name,'limited'))
        self.assertEqual(data['evidence_gate']['verdict'],'INCOMPLETE')
        self.assertEqual(data['issues'][0]['severity'],'limitation')

    def test_conflicting_sources_cannot_be_limited(self):
        ledger=load(self.root,'evidence.json');obs=dict(ledger['claims'][0]['observations'][0],value=80,source='https://example.org/other')
        ledger['claims'][0]['observations'].append(obs);save(self.root,'evidence.json',ledger);review(self.root)
        data=self.run_gate('BLOCKED');self.assertEqual(data['evidence_gate']['verdict'],'FAIL')

    def test_reconciled_period_currency_basis_can_complete(self):
        ledger=load(self.root,'evidence.json');obs=dict(ledger['claims'][0]['observations'][0],source='https://example.org/other',
            normalization='FY2025 revenue EUR million 80 converted at documented 1.25 USD/EUR; same GAAP basis.',local_file='reconciliation.json')
        ledger['claims'][0]['observations'].append(obs)
        save(self.root,'reconciliation.json',dict(original_value=80,original_currency='EUR',normalized_value=100,rate=1.25,period='FY2025',basis='GAAP'))
        save(self.root,'evidence.json',ledger)
        challenge=load(self.root,'challenges.json');challenge['disagreements']=[dict(material=True,status='resolved',resolution='Period and basis match; currency converted with preserved record.',evidence=['reconciliation.json'])]
        save(self.root,'challenges.json',challenge);review(self.root);self.run_gate('COMPLETE')
        (self.root/'reconciliation.json').unlink();self.run_gate('BLOCKED')

    def test_each_content_change_invalidates_review(self):
        for name in ('report.md','evidence.json','model.py','inputs.json','valuation-result.json','source.md','review.md','review.json','review-feedback.json','review-resolution.json','delivery.json','challenges.json',
                     'valuation-methods-input.json','valuation-methods.json'):
            with self.subTest(file=name):
                original=(self.root/name).read_bytes();(self.root/name).write_bytes(original+b'\n')
                data=self.run_gate('BLOCKED');self.assertTrue(any(i['check']=='review.binding' for i in data['issues']))
                (self.root/name).write_bytes(original)
        self.run_gate('COMPLETE')

    def test_missing_empty_corrupt_and_broken_references_block(self):
        for name,content in [('model.py',None),('inputs.json',None),('inputs.json',b''),('inputs.json',b'{bad'),('model.py',b'def broken('),
                             ('review.md',b'   '),('report.md',b'[missing](missing.md)'),('inputs.json',b'{"revenue":100,"revenue":200}')]:
            with self.subTest(file=name,content=content):
                original=(self.root/name).read_bytes()
                if content is None:(self.root/name).unlink()
                else:(self.root/name).write_bytes(content)
                data=self.run_gate('BLOCKED');self.assertTrue(any(name in i['reason'] or i['check'] in ('dependencies','model','review') for i in data['issues']))
                (self.root/name).write_bytes(original)

    def test_reviewer_same_as_participant_or_missing_records(self):
        state=load(self.root,'run.json');state['roles']['independent_review']['agent_id']='fixture-business_analyst';save(self.root,'run.json',state)
        self.run_gate('BLOCKED')
        (self.root/'review.json').unlink();self.run_gate('BLOCKED')

    def test_missing_reviewer_checkpoint_rejected(self):
        result=subprocess.run([sys.executable,str(SCRIPTS/'research_run.py'),'checkpoint','--run',str(self.root),'--role','independent_review','--status','complete','--file','review.md','--note','reviewed'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0);self.assertIn('reviewer agent ID',result.stderr)

    def test_review_checkpoint_automatically_binds_model_inputs(self):
        state=load(self.root,'run.json');record=state['roles']['independent_review']
        paths={a['path'] for a in record['artifacts']}
        self.assertTrue({'model.py','inputs.json','valuation.json','valuation-result.json','source.md'} <= paths)
        result=subprocess.run([sys.executable,str(SCRIPTS/'research_run.py'),'checkpoint','--run',str(self.root),'--role','independent_review','--status','complete','--file','review.md','--note','Synthetic explicit re-review','--agent-id','fixture-reviewer'],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr);self.run_gate('COMPLETE')

    def test_stable_read_only_and_output_not_dependency(self):
        before={p.name:p.read_bytes() for p in self.root.iterdir()}
        first=self.run_gate('COMPLETE')
        (self.root/'delivery-result.json').write_text(json.dumps(first))
        self.assertEqual(first,self.run_gate('COMPLETE'))
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir() if p.name!='delivery-result.json'})
        state=load(self.root,'run.json');state['updated_at']='different time';save(self.root,'run.json',state)
        self.assertEqual(first,self.run_gate('COMPLETE'))

    def test_dependency_list_and_role_identity_changes_invalidate_review(self):
        state=load(self.root,'run.json');state['roles']['business_analyst']['agent_id']='other';save(self.root,'run.json',state)
        self.run_gate('BLOCKED')

    def test_research_cutoff_change_invalidates_review(self):
        state=load(self.root,'run.json');state['as_of']='2026-02-01';save(self.root,'run.json',state)
        self.run_gate('BLOCKED')

    def test_qualitative_brief_needs_no_model(self):
        self.run_gate('COMPLETE',example(self.temp.name,'qualitative'))

    def test_unknown_used_number_and_other_incomplete_block(self):
        for mutation in ('locator','unknown','required_absent','reclassified'):
            with self.subTest(mutation=mutation):
                ledger=load(self.root,'evidence.json');original=json.loads(json.dumps(ledger))
                if mutation=='locator':del ledger['claims'][0]['observations'][0]['locator']
                elif mutation=='unknown':ledger['claims'][0]['reported_value']=None
                elif mutation=='required_absent':ledger['required_claims'].append('missing')
                else:ledger['claims'][0].update(kind='assumption',rationale='fake')
                save(self.root,'evidence.json',ledger);review(self.root);self.run_gate('BLOCKED')
                save(self.root,'evidence.json',original);review(self.root)

    def test_model_recomputed_not_handwritten_passed(self):
        save(self.root,'valuation-result.json',dict(value=1200,status='passed'));review(self.root)
        data=self.run_gate('BLOCKED');self.assertTrue(any('recomputation mismatch' in i['reason'] for i in data['issues']))

    def test_major_unresolved_conflict_blocks_even_evidence_pass(self):
        c=load(self.root,'challenges.json');c['disagreements']=[dict(material=True,status='open',resolution='',evidence=['source.md'])]
        save(self.root,'challenges.json',c);review(self.root)
        data=self.run_gate('BLOCKED');self.assertEqual(data['evidence_gate']['verdict'],'PASS')

    def test_limited_missing_disclosure_or_review_ack_blocks(self):
        root=example(self.temp.name,'limited');r=load(root,'review.json');r['acknowledged_limitations']=[];save(root,'review.json',r);review(root)
        self.run_gate('BLOCKED',root)

    def test_full_research_cannot_disable_model(self):
        c=load(self.root,'delivery.json');c['valuation']=dict(required=False,reason='skip');save(self.root,'delivery.json',c);review(self.root)
        self.run_gate('BLOCKED')

    def test_symlink_and_output_dependency_rejected(self):
        (self.root/'inputs.json').rename(self.root/'actual.json');(self.root/'inputs.json').symlink_to('actual.json')
        self.run_gate('BLOCKED')

    def test_qualitative_scope_cannot_hide_numeric_valuation(self):
        root=example(self.temp.name,'qualitative')
        for report in ('Synthetic fair value 100 USD. [Source](source.md)\n',
                       '目标价\n每股 500 美元。\n',
                       '| **目标价** | $500 |\n'):
            with self.subTest(report=report):
                (root/'report.md').write_text(report, encoding='utf-8')
                review(root)
                data = self.run_gate('BLOCKED', root)
                self.assertTrue(any(i['check'] == 'model' for i in data['issues']))

    def test_valuation_disclaimer_with_historical_figures_is_qualitative(self):
        root = example(self.temp.name, 'qualitative')
        (root/'report.md').write_text('本简报不提供估值；2025 年现金收益为 50 百万美元。\n', encoding='utf-8')
        review(root)
        self.run_gate('COMPLETE', root)

    def test_null_claim_with_conflicting_observations_is_not_an_objective_gap(self):
        root = example(self.temp.name, 'limited')
        ledger = load(root, 'evidence.json')
        history = next(c for c in ledger['claims'] if c['id'] == 'history')
        observation = ledger['claims'][0]['observations'][0]
        history['observations'] = [dict(observation, value=80, source='https://example.org/first'),
                                   dict(observation, value=160, source='https://example.org/second')]
        history['reported_value'] = 80
        save(root, 'evidence.json', ledger)
        review(root)
        self.assertEqual(self.run_gate('BLOCKED', root)['evidence_gate']['verdict'], 'FAIL')
        history['reported_value'] = None
        save(root, 'evidence.json', ledger)
        review(root)
        data = self.run_gate('BLOCKED', root)
        self.assertEqual(data['evidence_gate']['verdict'], 'INCOMPLETE')
        self.assertTrue(any('history: source values already exist' in i['reason'] for i in data['issues']))

    def test_blank_and_non_text_challenge_records_block(self):
        challenge = load(self.root, 'challenges.json')
        for record in (dict(question=' \t ', response='\n '), dict(question=True, response=42)):
            with self.subTest(record=record):
                challenge['questions'][0].update(record)
                save(self.root, 'challenges.json', challenge)
                review(self.root)
                data = self.run_gate('BLOCKED')
                self.assertTrue(any(i['check'] == 'challenges' for i in data['issues']))

    def test_html_source_is_bound_and_change_or_deletion_blocks(self):
        source = self.root/'filing.html'
        source.write_text('<html><p>Revenue 100</p></html>', encoding='utf-8')
        ledger = load(self.root, 'evidence.json')
        ledger['claims'][0]['observations'][0]['source'] = source.name
        save(self.root, 'evidence.json', ledger)
        review(self.root)
        data = self.run_gate('COMPLETE')
        self.assertIn(source.name, {dep['path'] for dep in data['dependencies']})
        source.write_text('<html><p>Revenue 50</p></html>', encoding='utf-8')
        self.run_gate('BLOCKED')
        source.unlink()
        self.run_gate('BLOCKED')

    def test_unrecognized_local_source_is_not_silently_ignored(self):
        source = self.root/'filing.unknown'
        source.write_text('Revenue 100', encoding='utf-8')
        ledger = load(self.root, 'evidence.json')
        ledger['claims'][0]['observations'][0]['source'] = source.name
        save(self.root, 'evidence.json', ledger)
        data = self.run_gate('BLOCKED')
        self.assertTrue(any('unsupported dependency format' in i['reason'] for i in data['issues']))

    def test_resolved_challenge_can_link_to_parent_inside_run(self):
        notes = self.root/'notes'
        notes.mkdir()
        reconciliation = notes/'reconciliation.md'
        reconciliation.write_text('Reconciled period and units. [Original](../source.md)\n', encoding='utf-8')
        challenge = load(self.root, 'challenges.json')
        challenge['disagreements'] = [dict(material=True, status='resolved', resolution='Same reporting period.',
                                           evidence=['notes/reconciliation.md'])]
        save(self.root, 'challenges.json', challenge)
        review(self.root)
        data = self.run_gate('COMPLETE')
        paths = {dep['path'] for dep in data['dependencies']}
        self.assertIn('source.md', paths)
        self.assertFalse(any('..' in Path(path).parts for path in paths))
        for target, reason in (('../../source.md', 'path must stay inside run'),
                               ('alias/../../source.md', 'symlink dependency forbidden')):
            with self.subTest(target=target):
                if target.startswith('alias'):
                    (notes/'alias').symlink_to(self.root, target_is_directory=True)
                reconciliation.write_text(f'[Original]({target})\n', encoding='utf-8')
                blocked = self.run_gate('BLOCKED')
                self.assertTrue(any(reason in i['reason'] for i in blocked['issues']))

    def test_missing_key_input_and_invalid_pointer_block(self):
        original=(self.root/'valuation.json').read_bytes()
        manifest=load(self.root,'valuation.json');manifest['key_inputs']=[]
        save(self.root,'valuation.json',manifest);review(self.root);self.run_gate('BLOCKED')
        (self.root/'valuation.json').write_bytes(original)
        manifest=load(self.root,'valuation.json');manifest['key_inputs'][0]['pointer']='/missing'
        save(self.root,'valuation.json',manifest);review(self.root);self.run_gate('BLOCKED')

    def test_recursive_dependency_change_and_removal_block(self):
        manifest=load(self.root,'valuation.json');manifest['dependencies']=['calibration.json']
        save(self.root,'calibration.json',dict(dependencies=['calibration-source.md'],note='Synthetic calibration'))
        (self.root/'calibration-source.md').write_text('Source for calibration.')
        save(self.root,'valuation.json',manifest);review(self.root);self.run_gate('COMPLETE')
        (self.root/'calibration-source.md').write_text('Replaced calibration source.');self.run_gate('BLOCKED')
        (self.root/'calibration-source.md').unlink();self.run_gate('BLOCKED')

    def test_acceptance_output_cannot_be_declared_as_dependency(self):
        save(self.root,'delivery-result.json',dict(status='COMPLETE'))
        c=load(self.root,'delivery.json');c['dependencies']=['delivery-result.json'];save(self.root,'delivery.json',c)
        self.run_gate('BLOCKED')

    def test_invalid_source_reference_and_local_digest_block(self):
        ledger=load(self.root,'evidence.json');original=json.loads(json.dumps(ledger))
        ledger['claims'][0]['observations'][0]['source']='https://'
        save(self.root,'evidence.json',ledger);self.run_gate('BLOCKED')
        original['claims'][0]['observations'][0].update(local_file='source.md',source_sha256='a'*64)
        save(self.root,'evidence.json',original);self.run_gate('BLOCKED')

    def test_malformed_run_and_contract_fail_closed(self):
        for name, value in [('run.json',{'roles':[]}),('delivery.json',{'schema_version':1,'valuation':None})]:
            with self.subTest(file=name):
                old=(self.root/name).read_bytes();save(self.root,name,value);self.run_gate('BLOCKED');(self.root/name).write_bytes(old)


if __name__=='__main__':unittest.main()
