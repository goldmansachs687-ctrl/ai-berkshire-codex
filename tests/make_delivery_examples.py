"""Deterministic synthetic examples. Never label these as real research/review."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT/'plugins/berkshire-team/skills/berkshire-team/scripts'
sys.path.insert(0, str(SCRIPTS))
from research_run import ROLES, initialize, checkpoint
from review_feedback import review_snapshot
from valuation_methods import calculate


def save(root, name, value):
    (root/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def load(root, name):
    return json.loads((root/name).read_text(encoding='utf-8'))


def review(root):
    """Simulate a fresh independent review of the current fictional inputs."""
    state, contract = load(root, 'run.json'), load(root, 'delivery.json')
    finding = dict(id='source-unit', severity='minor', location='source.md',
                   issue='The report should identify the source units.',
                   suggestion='Cite the original source containing the year and USD unit.',
                   evidence='source.md preserves FY2025 revenue in USD million.')
    save(root, 'review-feedback.json', dict(
        schema_version=1, reviewer_id='fixture-reviewer',
        checks=['Compare the dated revenue and units with the synthetic source.'],
        findings=[finding]))
    save(root, 'review-resolution.json', dict(
        schema_version=1, participants=contract['participants'],
        feedback_sha256=sha256((root/'review-feedback.json').read_bytes()).hexdigest(),
        resolutions=[dict(id='source-unit', disposition='implemented', rationale='The source records the amount and units.',
                          location='source.md, line 1')]))
    final = load(root, 'review.json')
    final.update(review_snapshot(root, state, contract),
                 resolution_sha256=sha256((root/'review-resolution.json').read_bytes()).hexdigest(),
                 confirmed_findings=[dict(id='source-unit', note='Checked the retained source and the units.')])
    save(root, 'review.json', final)
    checkpoint(root, 'independent_review', 'complete', ['review.md'],
               'Synthetic reviewer checked supplied model, evidence, scope and counterevidence.', 'fixture-reviewer')


def add_valuation_methods(root):
    """Supply one reproducible economic valuation and explain the four unavailable comparisons."""
    capital = dict(normalized_nopat=12, depreciation_amortization=2, maintenance_capex=2,
                   maintenance_nwc_investment=0, maintenance_lease_cost=0, sbc_adjustment=0,
                   wacc='0.10', capital_bridge=0, shares=10)
    rationale = 'Synthetic scenario assumption for this EPV check.'
    ledger = load(root, 'evidence.json')
    ledger['claims'].extend(dict(id='epv_' + name, kind='assumption', reported_value=value, rationale=rationale)
                            for name, value in capital.items())
    save(root, 'evidence.json', ledger)
    claims = {'/' + name: 'epv_' + name for name in capital}
    methods = {'owner_earnings_epv': dict(status='ready', evidence_ids=list(claims.values()),
                                         input_claims=claims, **capital)}
    for name, reason in {
        'fcff_dcf': 'The synthetic disclosure gives no annual revenue or cash flow forecast.',
        'sotp': 'The synthetic disclosure contains no separate segment results.',
        'forward_comps': 'The synthetic disclosure contains no peer EBIT or free cash flow.',
        'forward_pe': 'The synthetic disclosure contains no normalized forecast EPS or peer share prices.',
    }.items():
        methods[name] = dict(status='insufficient_evidence', reason=reason,
                             attempted_sources=['source.md, line 1 and the synthetic fixture inputs'])
    inputs = dict(schema_version=2, run_id=root.name, as_of=load(root, 'run.json')['as_of'],
                  currency='USD', amount_unit='millions', methods=methods)
    save(root, 'valuation-methods-input.json', inputs)
    save(root, 'valuation-methods.json', calculate(inputs))
    with (root/'report.md').open('a', encoding='utf-8') as report:
        report.write('\nSynthetic zero-growth EPV: USD 12 per share. '
                     '[Five valuation methods](valuation-methods.json)\n')


def example(parent, mode='complete'):
    root = initialize(parent, mode, 'SYNTHETIC', '2026-01-01')
    (root/'source.md').write_text('Synthetic source: FY2025 revenue USD million 100. Not investment data.\n')
    (root/'report.md').write_text('Synthetic research. Revenue 100; illustrative value 1000. [Source](source.md)\n')
    (root/'review.md').write_text('Synthetic independent review: arithmetic recomputed, sources and counterevidence inspected.\n')
    dims = dict(metric='revenue', unit='million', currency='USD', period='FY2025', basis='GAAP')
    observation = dict(dims, value=100, source='source.md', locator='line 1', accessed_at='2026-01-01', origin_group='synthetic')
    fact = dict(dims, id='revenue', reported_value=100, observations=[observation])
    save(root, 'evidence.json', dict(required_claims=['revenue'], claims=[fact,
         dict(id='multiple', kind='assumption', reported_value=10, rationale='Synthetic scenario assumption, not a historical fact.')]))
    for role in ROLES[:-1]:
        name = role+'.md'
        (root/name).write_text('Synthetic '+role+' findings and counterarguments. [Source](source.md)\n')
        checkpoint(root, role, 'complete', [name], 'Synthetic role work recorded', 'fixture-'+role)
    save(root, 'challenges.json', dict(questions=[dict(question='Is the input comparable?', response='FY2025 USD million GAAP checked.', evidence=['source.md'])],
         disagreements=[], no_material_disagreements_reason='Synthetic normalized source matches; no material divergence found.'))
    (root/'model.py').write_text('import json\nfrom pathlib import Path\np = Path(__file__).parent\nx = json.loads((p / "inputs.json").read_text())\nprint(x["revenue"] * x["multiple"])\n')
    save(root, 'inputs.json', dict(revenue=100, multiple=10))
    save(root, 'valuation-result.json', dict(value=1000))
    save(root, 'valuation.json', dict(models=['model.py'], inputs=['inputs.json'], outputs=['valuation-result.json'],
        reproduce='python3 model.py; compare stdout to valuation-result.json /value',
        key_inputs=[dict(file='inputs.json', pointer='/revenue', claim_id='revenue'),
                    dict(file='inputs.json', pointer='/multiple', claim_id='multiple', rationale='Synthetic illustrative multiple')],
        checks=[dict(name='illustrative value', expression='revenue * multiple', variables={
                    'revenue':dict(file='inputs.json', pointer='/revenue'), 'multiple':dict(file='inputs.json', pointer='/multiple')},
                    expected=dict(file='valuation-result.json', pointer='/value'))]))
    save(root, 'delivery.json', dict(schema_version=1, research_type='full', applicable_roles=list(ROLES[:-1]),
         participants=['fixture-'+r for r in ROLES[:-1]], minimum_claims=['revenue'], conclusion_claims=['revenue'],
         challenges='challenges.json', valuation=dict(required=True, manifest='valuation.json'), limitations=[], dependencies=[]))
    save(root, 'review.json', dict(reviewer_id='fixture-reviewer', decision='COMPLETE', acknowledged_limitations=[],
         checks={k:'Synthetic review of '+k+' and its boundaries.' for k in ('workflow','evidence','model','scope','counterevidence')}))
    if mode == 'limited':
        ledger=load(root,'evidence.json')
        ledger['required_claims'].append('history')
        ledger['claims'].append(dict(dims, id='history', reported_value=None, observations=[]))
        save(root,'evidence.json',ledger)
        contract=load(root,'delivery.json')
        gap=dict(claim_id='history', reason='objective_unavailable', attempted_sources=['Synthetic archived filing search'],
                 impact='Long history comparison unavailable.', prohibited_conclusions='No conclusion about ten-year stability.', disclosure='Historical data objectively unavailable in this fixture.')
        contract['limitations']=[gap];save(root,'delivery.json',contract)
        with (root/'report.md').open('a') as f:f.write('\n'.join(gap[k] for k in ('impact','prohibited_conclusions','disclosure'))+'\n')
        r=load(root,'review.json');r.update(decision='LIMITED',acknowledged_limitations=['history']);save(root,'review.json',r)
    if mode == 'qualitative':
        contract=load(root,'delivery.json');contract.update(research_type='qualitative_brief',scope_reason='Business overview only; no valuation conclusion.',
            applicable_roles=['business_analyst'],valuation=dict(required=False,reason='No quantitative valuation conclusions.'))
        save(root,'delivery.json',contract)
        (root/'report.md').write_text('Synthetic qualitative overview. Revenue 100. [Source](source.md)\n')
        for name in ('model.py','inputs.json','valuation-result.json','valuation.json'): (root/name).unlink()
    if mode != 'qualitative':
        add_valuation_methods(root)
    if mode == 'blocked':
        state=load(root,'run.json')
        for role in ROLES[:-1]:state['roles'][role].update(status='pending',artifacts=[])
        save(root,'run.json',state)
        save(root,'evidence.json',dict(required_claims=['revenue'],claims=[]))
    review(root)
    return root


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    print(json.dumps({kind:str(example(args.output,kind)) for kind in ('complete','limited','blocked','qualitative')},indent=2))
