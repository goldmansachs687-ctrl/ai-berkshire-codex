from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import example, load, save
from research_conditions import conditions_from, record_conditions, revisit_conditions, verify_conditions
from research_run import initialize, inspect


class DebateConditions(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = Path(temporary.name)
        self.prior = example(self.history)
        self.current = initialize(self.history, 'complete', 'SYNTHETIC', '2028-03-01',
                                  evidence_cutoff='2028-03-01T12:00:00+08:00')
        challenge = load(self.prior, 'challenges.json')
        challenge['disagreements'] = [
            dict(id=issue, material=True, driver=driver, bull='Increase', bear='Retain',
                 verdict='retain', adopted_input=adopted)
            for issue, driver, adopted in [('capital_efficiency', 'efficiency', '0.9'), ('cloud_growth', 'rate', '0')]
        ]
        save(self.prior, 'challenges.json', challenge)
        self.rows = [dict(dispute_id=issue, parameter=driver, period='Y4–Y12', metric=metric,
                          metric_kind='operating', unit='ratio', measurement_basis='Matched operating cohorts', observation_period='FY2027',
                          period_end='2027-12-31', deadline='2028-03-01', operator='>=', threshold=1.2,
                          if_met='Reconsider the related operating assumption.',
                          evidence=dict(source='source.md', locator='line 1'))
                     for issue, driver, metric in [('capital_efficiency', 'efficiency', 'incremental_sales_to_capital'),
                                                    ('cloud_growth', 'rate', 'fulfilled_incremental_cloud_contract_share')]]
        self.input = self.prior / 'conditions-input.json'
        save(self.prior, self.input.name, self.rows)

    def observations(self, **overrides):
        return dict(condition_id=self.prior.name + '/capital_efficiency', value='1.2',
                    metric=self.rows[0]['metric'], unit='ratio', measurement_basis='Matched operating cohorts', observation_period='FY2027',
                    available_at='2028-02-25T17:00:00-05:00', availability_basis='public_release',
                    availability_locator='press release publication time',
                    evidence=dict(source='https://example.com/filing', locator='Note 4'),
                    assumption_impact='Review the mid-period efficiency assumption.') | overrides

    def revisit(self, directory, rows):
        save(directory, 'observations-input.json', rows)
        return revisit_conditions(directory, self.history, directory / 'observations-input.json')

    def test_legacy_read_and_immutable_registration(self):
        self.assertEqual(revisit_conditions(self.current, self.history),
                         {'conditions': [], 'observations': [], 'prior_observations': []})
        self.assertEqual(inspect(self.prior)['symbol'], 'SYNTHETIC')
        first = record_conditions(self.prior, self.input)
        saved = (self.prior / 'debate-conditions.json').read_bytes()
        self.assertEqual(record_conditions(self.prior, self.input), first)
        self.assertEqual((self.prior / 'debate-conditions.json').read_bytes(), saved)
        self.rows[0]['threshold'] = 1.1
        save(self.prior, self.input.name, self.rows)
        with self.assertRaisesRegex(ValueError, 'frozen'):
            record_conditions(self.prior, self.input)

    def test_revisit_four_statuses_and_repeat(self):
        record_conditions(self.prior, self.input)
        cloud = dict(condition_id=self.prior.name + '/cloud_growth', value=None,
                     reason='No year-by-year attribution in the published filing.',
                     evidence=dict(source='https://example.com/filing', locator='Note 4'),
                     available_at='2028-02-25T17:00:00-05:00', availability_basis='public_release',
                     availability_locator='press release publication time',
                     assumption_impact='Keep original Cloud path.')
        data = self.revisit(self.current, [self.observations(), cloud])
        self.assertEqual([row['status'] for row in data['observations']], ['met', 'insufficient_disclosure'])
        self.assertEqual(data['observations'][0]['condition']['adopted_input'], '0.9')
        self.assertEqual(data['observations'][0]['origin']['as_of'], '2026-01-01')
        saved = (self.current / 'debate-revisit.json').read_bytes()
        self.assertEqual(self.revisit(self.current, [self.observations(), cloud]), data)
        self.assertEqual((self.current / 'debate-revisit.json').read_bytes(), saved)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            self.revisit(self.current, [self.observations(value='1.1')])
        early = initialize(self.history, 'complete', 'SYNTHETIC', '2027-09-01')
        self.assertEqual(self.revisit(early, [cloud])['observations'][0]['status'], 'not_due')
        next_run = initialize(self.history, 'complete', 'SYNTHETIC', '2028-03-02')
        self.assertEqual({row['status'] for row in revisit_conditions(next_run, self.history)['prior_observations']},
                         {'met', 'insufficient_disclosure', 'not_due'})
        self.assertEqual(self.revisit(next_run, [self.observations(value='1.19')])['observations'][0]['status'],
                         'not_met')

    def test_parallel_conditions_round_trip_without_a_delivery_contract_or_adopted_input(self):
        (self.prior / 'delivery.json').unlink()
        challenge = load(self.prior, 'challenges.json')
        for issue in challenge['disagreements']:
            issue.pop('adopted_input')
            issue.update(verdict='parallel', side_inputs={'bull': '1.3', 'bear': '0.8'})
        save(self.prior, 'challenges.json', challenge)
        for row in self.rows:
            row.update(if_not_met='Recheck the efficiency case.', if_missing='Keep both views open.')
        save(self.prior, self.input.name, self.rows)
        registered = record_conditions(self.prior, self.input)
        self.assertEqual(registered['conditions'][0]['side_inputs'], {'bull': '1.3', 'bear': '0.8'})
        self.assertNotIn('adopted_input', registered['conditions'][0])
        verify_conditions(self.prior, challenge['disagreements'])
        challenge['disagreements'][0]['side_inputs']['bear'] = '0.7'
        with self.assertRaisesRegex(ValueError, 'independent model inputs'):
            verify_conditions(self.prior, challenge['disagreements'])
        observed = self.revisit(self.current, [self.observations(value='1.1')])['observations'][0]
        self.assertEqual(observed['status'], 'not_met')
        self.assertEqual(observed['condition']['if_not_met'], self.rows[0]['if_not_met'])

    def test_only_actual_debater_ranges_and_gaps_can_supply_representative_inputs(self):
        challenge = load(self.prior, 'challenges.json')
        positions = {}
        for row, dispute in zip(self.rows, challenge['disagreements']):
            row.update(if_not_met='Revisit the model.', if_missing='Keep both views.')
            dispute.pop('adopted_input')
            dispute.update(verdict='parallel', side_inputs={'bull': '1.2', 'bear': None})
            positions[dispute['id']] = dict(
                driver=row['parameter'], comparison_period=row['period'], unit='ratio',
                bull=dict(period=row['period'], low='1.1', high='1.3', gap=''),
                bear=dict(period='Y3–Y5', low='', high='', gap='Comparable cohorts are missing.'))
        save(self.prior, 'debate-positions.json', positions)
        save(self.prior, 'challenges.json', challenge)
        self.assertIsNone(conditions_from(self.prior, self.rows)['conditions'][0]['side_inputs']['bear'])
        issue = challenge['disagreements'][0]
        for side, value, error in [('bull', '1.4', 'outside'), ('bear', '0.8', 'missing debater estimate')]:
            original = issue['side_inputs'][side]
            issue['side_inputs'][side] = value
            save(self.prior, 'challenges.json', challenge)
            with self.assertRaisesRegex(ValueError, error):
                conditions_from(self.prior, self.rows)
            issue['side_inputs'][side] = original

    def test_rejects_price_proxy_lookahead_and_wrong_issuer(self):
        self.rows[0]['metric'] = 'share_price_return'
        save(self.prior, self.input.name, self.rows)
        with self.assertRaisesRegex(ValueError, 'operating metric'):
            record_conditions(self.prior, self.input)
        self.rows[0]['metric'] = 'incremental_sales_to_capital'
        save(self.prior, self.input.name, self.rows)
        record_conditions(self.prior, self.input)
        with self.assertRaisesRegex(ValueError, 'original metric'):
            self.revisit(self.current, [self.observations(metric='share_price_return')])
        with self.assertRaisesRegex(ValueError, 'original measurement_basis'):
            self.revisit(self.current, [self.observations(measurement_basis='Cash capex only')])
        with self.assertRaisesRegex(ValueError, 'public evidence'):
            self.revisit(self.current, [self.observations(available_at='2028-03-01T13:00:00+08:00')])
        with self.assertRaisesRegex(ValueError, 'public evidence'):
            self.revisit(self.current, [self.observations(availability_basis='sec_acceptance')])
        wrong = initialize(self.history, 'Another issuer', 'SYNTHETIC', '2028-03-02')
        self.assertEqual(revisit_conditions(wrong, self.history)['conditions'], [])

    def test_cik_matches_same_issuer_across_symbols_and_output_languages(self):
        prior = load(self.prior, 'run.json')
        prior['cik'] = '1652044'
        save(self.prior, 'run.json', prior)
        record_conditions(self.prior, self.input)
        next_run = initialize(self.history, 'Alphabet', 'GOOG', '2028-03-02', cik='0001652044')
        self.assertEqual(len(revisit_conditions(next_run, self.history)['conditions']), 2)

    def test_modern_full_research_conditions_under_review_are_not_inherited(self):
        record_conditions(self.prior, self.input)
        self.assertEqual(len(revisit_conditions(self.current, self.history)['conditions']), 2)
        state = load(self.prior, 'run.json')
        state['progress'] = {'stage': 'review', 'debate_protocol': 5}
        state['roles']['independent_review']['status'] = 'running'
        save(self.prior, 'run.json', state)
        original = (self.prior / 'debate-conditions.json').read_bytes()
        self.assertEqual(revisit_conditions(self.current, self.history)['conditions'], [])
        self.assertEqual((self.prior / 'debate-conditions.json').read_bytes(), original)

    def test_revisit_under_review_cannot_supply_inherited_observation(self):
        record_conditions(self.prior, self.input)
        self.revisit(self.current, [self.observations()])
        following = initialize(self.history, 'complete', 'SYNTHETIC', '2028-03-02')
        self.assertEqual(len(revisit_conditions(following, self.history)['prior_observations']), 1)
        state = load(self.current, 'run.json')
        state['progress'] = {'stage': 'review', 'debate_protocol': 5}
        state['roles']['independent_review']['status'] = 'running'
        save(self.current, 'run.json', state)
        result = revisit_conditions(following, self.history)
        self.assertEqual(len(result['conditions']), 2)
        self.assertEqual(result['prior_observations'], [])
