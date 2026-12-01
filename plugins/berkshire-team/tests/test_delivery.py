import json
from hashlib import sha256
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from make_delivery_examples import example, load, save, review, SCRIPTS, ROLES
from research_run import checkpoint, update_progress
from test_equity_bridge import bridge_fixture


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

    def test_malformed_valuation_contract_produces_a_structured_block(self):
        contract = load(self.root, 'delivery.json')
        for value in (None, [], 'valuation.json'):
            with self.subTest(valuation=value):
                contract['valuation'] = value
                save(self.root, 'delivery.json', contract)
                result = self.run_gate('BLOCKED')
                self.assertTrue(any(issue['check'] == 'contract'
                                    and issue['artifact'] == 'delivery.json'
                                    and issue['reason'] == 'valuation must be an object'
                                    for issue in result['issues']))

    def test_model_expression_errors_identify_the_check(self):
        manifest = load(self.root, 'valuation.json')
        check = manifest['checks'][0]
        for expression, message in (
            ('lambda', 'invalid expression syntax'),
            ('revenue * missing', "undefined variable 'missing'"),
            ('revenue * multiple / 0', 'division by zero'),
            ('revenue * multiple * 0 / 0', 'undefined decimal arithmetic'),
        ):
            with self.subTest(expression=expression):
                check['expression'] = expression
                save(self.root, 'valuation.json', manifest)
                review(self.root)
                result = self.run_gate('BLOCKED')
                reasons = [issue['reason'] for issue in result['issues'] if issue['check'] == 'model']
                self.assertEqual(len(reasons), 1)
                self.assertIn(check['name'], reasons[0])
                self.assertIn(message, reasons[0])

    def test_blocked_research_returns_to_origin_with_stage_requirements(self):
        def stage(value):
            update_progress(self.root, 'stage', stage=value, note='Synthetic transition', next_action='Continue')

        update_progress(self.root, 'start', question='Test recovery', next_action='Dispatch')
        stage('research')
        stage('blocked')
        self.assertEqual(load(self.root, 'run.json')['progress']['blocked_from'], 'research')
        with self.assertRaisesRegex(ValueError, 'invalid workflow transition'):
            stage('valuation')
        stage('research')
        state = load(self.root, 'run.json')
        self.assertEqual(state['progress']['stage'], 'research')
        self.assertEqual(state['roles']['business_analyst']['status'], 'complete')

    def test_contract_blocks_delivery_if_declared_terminal_check_is_missing(self):
        contract = load(self.root, 'delivery.json')
        contract['valuation']['required_terminal_checks'] = [
            dict(file='valuation-result.json', pointer='/value', valuation_method='reinvestment_terminal'),
        ]
        save(self.root, 'delivery.json', contract)
        review(self.root)
        data = self.run_gate('BLOCKED')
        self.assertTrue(any('required terminal check missing' in issue['reason'] for issue in data['issues']))

    def test_qualitative_brief_cannot_claim_required_terminal_check(self):
        root = example(self.temp.name, 'qualitative')
        save(root, 'valuation-result.json', {'value': 1000})
        contract = load(root, 'delivery.json')
        contract['valuation']['required_terminal_checks'] = [
            dict(file='valuation-result.json', pointer='/value', valuation_method='reinvestment_terminal'),
        ]
        save(root, 'delivery.json', contract)
        review(root)
        result = self.run_gate('BLOCKED', root)
        self.assertTrue(any('requires valuation.required=true' in issue['reason'] for issue in result['issues']))

    def test_supplemental_methods_are_current_recomputed_and_bound(self):
        from valuation_methods import calculate

        state = load(self.root, 'run.json')
        state.update(run_id=self.root.name, valuation_methods_protocol=1)
        save(self.root, 'run.json', state)
        data = self.run_gate('BLOCKED')
        self.assertTrue(any(issue['check'] == 'valuation_methods' for issue in data['issues']))

        capital = dict(normalized_nopat='100', depreciation_amortization='10',
                       maintenance_capex='15', maintenance_lease_cost='5',
                       maintenance_nwc_investment='0', sbc_adjustment='2',
                       wacc='0.1', capital_bridge='20', shares='5')
        ledger = load(self.root, 'evidence.json')
        ledger['claims'].extend(dict(id=key, kind='assumption', reported_value=value,
                                     rationale='Illustrative assumptions for the synthetic test.')
                                for key, value in capital.items())
        save(self.root, 'evidence.json', ledger)
        unavailable = dict(status='insufficient_evidence', reason='The fixture has no comparable data.',
                           attempted_sources=['Synthetic scenario source'])
        methods = dict(
            owner_earnings_epv=dict(status='ready', evidence_ids=list(capital),
                                    input_claims={'/' + key: key for key in capital}, **capital),
            sotp=unavailable, forward_comps=unavailable,
        )
        payload = dict(schema_version=1, run_id=self.root.name, as_of=state['as_of'],
                       currency='USD', amount_unit='millions', methods=methods)
        with (self.root/'report.md').open('a') as report:
            report.write('\n[Supplemental methods](valuation-methods.json)\n')
        input_file = 'valuation-methods-input.json'
        output_file = 'valuation-methods.json'
        save(self.root, input_file, payload)
        save(self.root, output_file, calculate(payload))
        review(self.root)
        data = self.run_gate('COMPLETE')
        self.assertEqual(data['valuation_methods']['owner_earnings_epv']['status'], 'computed')
        self.assertEqual(data['valuation_methods']['sotp']['status'], 'insufficient_evidence')
        self.assertTrue({input_file, output_file} <= {row['path'] for row in data['dependencies']})

        report = self.root / 'report.md'
        output_link = '[Supplemental methods](valuation-methods.json)'
        report.write_text(report.read_text().replace(output_link, '[Supporting files](attachments.md)'))
        attachment = self.root / 'attachments.md'
        attachment.write_text(output_link + '\n')
        review(self.root)
        self.run_gate('COMPLETE')
        for placeholder in ('Five-method link is missing.', '[Unused]: valuation-methods.json', '!' + output_link):
            with self.subTest(attachment_content=placeholder):
                attachment.write_text(placeholder + '\n')
                review(self.root)
                data = self.run_gate('BLOCKED')
                self.assertTrue(any('linked attachments must reference' in issue['reason'] for issue in data['issues']))
        attachment.write_text(output_link + '\n')

        record = load(self.root, output_file)
        del record['methods']['sotp']
        save(self.root, output_file, record)
        review(self.root)
        data = self.run_gate('BLOCKED')
        self.assertTrue(any('differ from recomputation' in issue['reason'] for issue in data['issues']))

        payload['methods']['owner_earnings_epv']['maintenance_capex'] = '16'
        save(self.root, input_file, payload)
        save(self.root, output_file, calculate(payload))
        review(self.root)
        data = self.run_gate('BLOCKED')
        self.assertTrue(any('differs from evidence claim maintenance_capex' in issue['reason']
                            for issue in data['issues']))

        payload['methods']['owner_earnings_epv']['maintenance_capex'] = '15'
        payload['methods']['owner_earnings_epv']['input_claims']['/normalized_nopat'] = 'revenue'
        payload['methods']['owner_earnings_epv']['evidence_ids'].append('revenue')
        payload['amount_unit'] = 'billions'
        save(self.root, input_file, payload)
        save(self.root, output_file, calculate(payload))
        review(self.root)
        data = self.run_gate('BLOCKED')
        self.assertTrue(any('different currency or units' in issue['reason'] for issue in data['issues']))

    def test_legacy_valuation_update_can_opt_in_without_affecting_qualitative_runs(self):
        contract = load(self.root, 'delivery.json')
        contract['valuation']['method_review'] = True
        save(self.root, 'delivery.json', contract)
        self.assertTrue(any(issue['check'] == 'valuation_methods'
                            for issue in self.run_gate('BLOCKED')['issues']))

        root = example(self.temp.name, 'qualitative')
        state = load(root, 'run.json')
        state.update(run_id=root.name, valuation_methods_protocol=2)
        save(root, 'run.json', state)
        review(root)
        self.run_gate('COMPLETE', root)

    def test_current_protocol_requires_fcff_dcf_and_pe_cards(self):
        from decimal import Decimal
        from delivery_model import pointer
        from test_valuation_fcff_dcf import sample as dcf_input
        from test_valuation_forward_pe import pe_input
        from valuation_methods import calculate, numeric_input_paths

        state = load(self.root, 'run.json')
        state.update(run_id=self.root.name, valuation_methods_protocol=2)
        save(self.root, 'run.json', state)
        missing = dict(status='insufficient_evidence', reason='Synthetic case omits these inputs.',
                       attempted_sources=['Synthetic valuation data'])
        payload = dict(schema_version=1, run_id=self.root.name, as_of=state['as_of'],
                       currency='USD', amount_unit='millions',
                       methods=dict(owner_earnings_epv=missing, sotp=missing, forward_comps=missing))
        input_file, output_file = 'valuation-methods-input.json', 'valuation-methods.json'
        with (self.root/'report.md').open('a') as report:
            report.write('\n[Valuation methods](valuation-methods.json)\n')
        save(self.root, input_file, payload)
        save(self.root, output_file, calculate(payload))
        review(self.root)
        self.assertTrue(any('schema_version 2 is required' in issue['reason']
                            for issue in self.run_gate('BLOCKED')['issues']))
        payload['schema_version'] = 2
        payload['methods']['fcff_dcf'] = missing
        save(self.root, input_file, payload)
        review(self.root)
        self.assertTrue(any('missing forward_pe' in issue['reason']
                            for issue in self.run_gate('BLOCKED')['issues']))
        payload['methods']['forward_pe'] = missing
        save(self.root, input_file, payload)
        save(self.root, output_file, calculate(payload))
        review(self.root)
        self.assertEqual(set(self.run_gate('COMPLETE')['valuation_methods']), set(payload['methods']))

        pe = pe_input()
        for record in (pe, *pe['peers']):
            record['market_as_of'] = state['as_of']
        payload['methods']['fcff_dcf'] = dcf_input()
        payload['methods']['forward_pe'] = dict(pe, status='ready')
        save(self.root, input_file, payload)
        ledger = load(self.root, 'evidence.json')
        for name in ('fcff_dcf', 'forward_pe'):
            entry = payload['methods'][name]
            links = {path: name + path for path in numeric_input_paths(name, entry)}
            entry.update(input_claims=links, evidence_ids=sorted(links.values()))
            for path, identifier in links.items():
                value = pointer(self.root, dict(file=input_file, pointer='/methods/' + name + path))
                ledger['claims'].append(dict(id=identifier, kind='assumption', reported_value=str(value),
                                             rationale='Illustrative synthetic valuation scenario.'))
            for peer in entry.get('peers', []):
                peer['evidence_ids'] = entry['evidence_ids']
        save(self.root, 'evidence.json', ledger)
        save(self.root, input_file, payload)
        save(self.root, output_file, calculate(payload))
        review(self.root)
        output = self.run_gate('COMPLETE')['valuation_methods']
        self.assertEqual(Decimal(output['forward_pe']['values']['per_share']), 119)
        self.assertEqual([Decimal(row['fcff']) for row in output['fcff_dcf']['values']['forecast']], [-20, 30])

    def test_linked_cash_flows_and_equity_check_run_through_delivery_cli(self):
        values = dict(nopat='125', g='0.05', roic='0.25', wacc='0.25', years='1',
                      pv_explicit='120', non_operating_assets='50', non_equity_claims='70', shares='5')
        manifest, claims, required = bridge_fixture(self.root, values, '400', '100')
        ledger = load(self.root, 'evidence.json')
        ledger['claims'].extend(claims['claims'])
        save(self.root, 'evidence.json', ledger)
        save(self.root, 'valuation.json', manifest)
        contract = load(self.root, 'delivery.json')
        contract['valuation']['required_valuation_checks'] = [required]
        save(self.root, 'delivery.json', contract)
        review(self.root)
        result = self.run_gate('COMPLETE')
        self.assertEqual(float(result['model_checks'][-1]['recomputed']), 100)
        manifest['checks'][0]['scenario'] = 'different'
        save(self.root, 'valuation.json', manifest)
        review(self.root)
        result = self.run_gate('BLOCKED')
        self.assertTrue(any('scenario does not match' in issue['reason'] for issue in result['issues']))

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
                     position_before='Original estimate', position_after='Unchanged',
                     change_trigger='Observe FY2026 report', source_locator='FY2025 report, page 10')
                for issue in ('multiple', 'revenue')])
            checkpoint(self.root, role, 'complete',
                       [file, side+'-opening.md', side+'-questions.json', side+'-replies.json'], 'Filed', agent)
        self.add_controlled_debates()
        stage('valuation')
        with self.assertRaisesRegex(ValueError, 'debate-ruling.md'):
            stage('review')
        for file in ('debate-ruling.md', 'leader-feedback.md'):
            (self.root/file).write_text('Synthetic decision and follow-up.', encoding='utf-8')
        contract = load(self.root, 'delivery.json')
        contract['participants'].extend(['fixture-bull', 'fixture-bear'])
        save(self.root, 'delivery.json', contract)
        from research_conditions import record_conditions
        conditions = [{
            'dispute_id': issue, 'parameter': issue, 'period': 'FY2027',
            'metric': 'operating_cash_flow', 'metric_kind': 'operating',
            'unit': 'USD million', 'measurement_basis': 'Reported operating cash flow', 'observation_period': 'FY2027', 'period_end': '2027-12-31',
            'deadline': '2028-03-01', 'operator': '>=', 'threshold': 10,
            'if_met': 'Revisit the ruled model driver',
            'evidence': {'source': 'source.md', 'locator': 'line 1', 'local_file': 'source.md'},
        } for issue in ('multiple', 'revenue')]
        save(self.root, 'condition-input.json', conditions)
        record_conditions(self.root, self.root / 'condition-input.json')
        stage('review')
        stage('blocked')
        self.assertEqual(load(self.root, 'run.json')['progress']['blocked_from'], 'review')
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
        self.assertTrue(any('matches its verdict' in i['reason'] for i in self.run_gate('BLOCKED')['issues']))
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
                verdict='unresolved', driver=driver, impact_unit='per_share', base_check=baseline['name'],
                counter_check=key, adopted_input=str(inputs[driver]),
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

    def test_objective_gap_in_linked_attachment_and_stale_review(self):
        root = example(self.temp.name, 'limited')
        report = root / 'report.md'
        attachment = root / 'attachments.md'
        prose, *gap_text = report.read_text().splitlines()
        attachment.write_text('\n'.join(gap_text) + '\n')
        notes_link = '[Evidence notes](attachments.md)'
        placeholders = ('', '\n[Unused]: attachments.md', ' !' + notes_link,
                        '\n<!-- ' + notes_link + ' -->', '\n~~~md\n' + notes_link + '\n~~~~',
                        '\n    ' + notes_link, ' ' + chr(96) + notes_link + chr(96))
        for placeholder in placeholders:
            with self.subTest(report_content=placeholder):
                report.write_text(prose + placeholder + '\n')
                review(root)
                data = self.run_gate('BLOCKED', root)
                self.assertTrue(any('linked attachments must include gap' in issue['reason'] for issue in data['issues']))
        report.write_text(prose + ' [Evidence notes](attachments.md)\n')
        review(root)
        data = self.run_gate('LIMITED', root)
        self.assertIn('attachments.md', {row['path'] for row in data['dependencies']})
        attachment.write_text(attachment.read_text() + 'Edited after review.\n')
        data = self.run_gate('BLOCKED', root)
        self.assertTrue(any(issue['check'] == 'review.binding' for issue in data['issues']))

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
        for name in ('report.md','evidence.json','model.py','inputs.json','valuation-result.json','source.md','review.md','review.json','delivery.json','challenges.json'):
            with self.subTest(file=name):
                original=(self.root/name).read_bytes();(self.root/name).write_bytes(original+b'\n')
                data = self.run_gate('BLOCKED')
                issue = next(i for i in data['issues'] if i['check'] == 'review.binding')
                self.assertEqual(issue['details']['changed'], [name])
                (self.root/name).write_bytes(original)
        self.run_gate('COMPLETE')

    def test_diagnose_stale_review_reports_both_hashes_without_changes(self):
        from test_review_feedback import feedback_fixture

        contract = load(self.root, 'delivery.json')
        contract['independent_review_required'] = True
        save(self.root, 'delivery.json', contract)
        feedback_fixture(self.root)
        review(self.root)
        self.run_gate('COMPLETE')
        path = self.root / 'report.md'
        expected = sha256(path.read_bytes()).hexdigest()
        path.write_bytes(path.read_bytes() + b'\nSubstantive scope update.\n')
        current = sha256(path.read_bytes()).hexdigest()
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}

        command = [sys.executable, str(SCRIPTS/'delivery_gate.py'), '--run', str(self.root), '--json']
        plain = subprocess.run(command, capture_output=True, text=True)
        diagnosed = subprocess.run([*command, '--diagnose'], capture_output=True, text=True)
        self.assertEqual(diagnosed.returncode, 1)
        self.assertEqual(plain.stdout, diagnosed.stdout)
        self.assertIn('run.json review checkpoint · report.md', diagnosed.stderr)
        self.assertIn('review.json reviewed_files · report.md', diagnosed.stderr)
        self.assertIn('Recorded SHA-256  ' + expected, diagnosed.stderr)
        self.assertIn('Current SHA-256   ' + current, diagnosed.stderr)
        self.assertIn('Checkpoint only after actual independent confirmation', diagnosed.stderr)
        snapshot = next(line.strip() for line in diagnosed.stderr.splitlines() if ' review-snapshot --run ' in line)
        result = subprocess.run(shlex.split(snapshot), capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout)['reviewed_files']['report.md'], current)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_diagnose_names_invalid_pointer_and_failed_arithmetic(self):
        root = self.root
        manifest = load(root, 'valuation.json')
        manifest['checks'][0]['expected']['pointer'] = '/absent'
        save(root, 'valuation.json', manifest)
        command = [sys.executable, str(SCRIPTS/'delivery_gate.py'), '--run', str(root), '--diagnose']
        diagnosed = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(diagnosed.returncode, 1)
        self.assertIn('Model field valuation-result.json#/absent', diagnosed.stdout)
        self.assertIn('Check · illustrative value', diagnosed.stdout)
        self.assertIn('Manifest field · expected', diagnosed.stdout)
        self.assertEqual(diagnosed.stderr, '')

        manifest['checks'][0]['expected']['pointer'] = '/value'
        save(root, 'valuation.json', manifest)
        save(root, 'valuation-result.json', {'value': 1200})
        diagnosed = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(diagnosed.returncode, 1)
        self.assertIn('Model field valuation-result.json#/value', diagnosed.stdout)
        self.assertIn('Recorded 1200 · recomputed 1000 · difference -200', diagnosed.stdout)

    def test_missing_empty_corrupt_and_broken_references_block(self):
        for name,content in [('model.py',None),('inputs.json',None),('inputs.json',b''),('inputs.json',b'{bad'),('model.py',b'def broken('),
                             ('review.md',None),('review.md',b'   '),('report.md',b'[missing](missing.md)'),('inputs.json',b'{"revenue":100,"revenue":200}')]:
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
        data = self.run_gate('BLOCKED')
        issue = next(i for i in data['issues'] if i['check'] == 'model')
        self.assertIn('recomputation mismatch', issue['reason'])
        self.assertEqual(issue['details']['recomputed'], '1000')
        self.assertEqual(issue['details']['recorded'], '1200')
        self.assertEqual(issue['details']['delta'], '-200')
        self.assertEqual(issue['details']['absolute_tolerance'], '0.000001')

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
        save(self.root,'valuation.json',manifest);review(self.root)
        details = next(i['details'] for i in self.run_gate('BLOCKED')['issues'] if i['check'] == 'model')
        self.assertEqual(details['field'], 'key_inputs')
        self.assertEqual(details['reference']['pointer'], '/missing')
        (self.root/'valuation.json').write_bytes(original)
        manifest = load(self.root, 'valuation.json')
        manifest['checks'][0]['expected']['pointer'] = '/misplaced'
        save(self.root, 'valuation.json', manifest)
        details = next(i['details'] for i in self.run_gate('BLOCKED')['issues'] if i['check'] == 'model')
        self.assertEqual(details['model_check'], manifest['checks'][0]['name'])
        self.assertEqual(details['reference'], {'file': 'valuation-result.json', 'pointer': '/misplaced'})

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
