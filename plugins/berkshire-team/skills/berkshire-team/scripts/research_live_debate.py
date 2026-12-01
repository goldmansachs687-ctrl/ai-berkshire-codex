"""Dispatch and resume real Codex debaters with LangGraph."""
import hashlib
import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path
from threading import Lock
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from audit_core import number
import research_progress as progress
from debate_codex import WorkerFailure, codex_turn
from delivery_dependencies import read_file
from research_exchange import (
    FOLLOW_UP, FOLLOW_UP_FIELDS, FOLLOW_UP_REPLIES, QUESTIONS, REPLIES, by_dispute,
    check_follow_up_reply, check_transcript, final_positions, opposing_role, ready, replies, text_fields,
)
from research_run import checkpoint, digest, inspect, save, update_progress

BRIEF = 'debate-brief.json'
FOLLOW_UP_REQUEST = 'debate-follow-up-request.json'
SIDES = dict(zip(progress.DEBATERS, ('bull', 'bear')))
FIELDS = {
    'opening': ('position', 'source_locator', 'counterevidence', 'change_trigger'),
    'questions': ('target', 'question'),
    'replies': ('response', 'concession', 'position_before', 'position_after',
                'change_trigger', 'source_locator', 'evidence_id', 'request_reason'),
    'review': ('strongest_evidence', 'directness', 'independent_judgment', 'assumption_impact',
               'decision', 'target', 'instruction', 'evidence_id'),
    'revision': ('response', 'position_after', 'source_locator'),
    'follow_up': FOLLOW_UP_FIELDS,
}
INSTRUCTIONS = {
    'opening': '独立给出同口径预测或区间，指出最强反证及改判条件。把事实、假设和压力情景分开。'
               '只从给定的中性事实和争点出发。每栏最多两句。',
    'questions': '每个争点提出一条最可能改变判断的质询。target 必须逐字引用对手开篇中的连续原文，'
                 '包括必要的标点。追问能区分两种解释的披露或数量级。',
    'replies': '逐项直接回答对手的原始问题，说明让步、预测前后和改判条件。'
               '如果某个已列来源能补一个具体缺口，填写 evidence_id 和 request_reason。否则两栏留空。每栏最多两句。',
    'review': '独立复核双方原始问答与补证，指出证据能支持的判断和对估值输入的影响。'
              '分别写明双方答复后的参数和期间，列出未来一至两个季度能区分双方的披露。'
              'accept 表示本轮证据和问答已核清，允许两方保持分歧。不要替双方选一个采用值。'
              '若两方仍有影响估值的分歧，且已登记材料可以区分两边，可用 follow_up、target=both，'
              '填写 evidence_id，并在 instruction 写交给双方的同一个具体问题。仅在材料标明允许时使用。'
              '若需要明确的单方补答，填 revise，target 填 bull 或 bear，'
              'instruction 写可执行的补答要求。若证据确实不可得，允许保留未决，指出条件。'
              '通过时必须填写 decision=accept、target=none，instruction 和 evidence_id 留空。'
              'decision 和 target 始终照填这些英文协议值，不翻译。每栏最多两句。',
    'revision': '只处理复核员退回的争点。引用原始定位，说明答复后的预测和理由。每栏最多两句。',
    'follow_up': '回答共同追问。position_before 逐字复制材料中的本方原预测。decision 为 update 或 retain。'
                 '写明追问后的预测、适用期间、估值参数、证据定位与仍会改判的条件。证据不足时保留预测，可以与对方继续有分歧。',
}


class DebateState(TypedDict, total=False):
    brief_hash: str
    cycle: int
    decision: str
    follow_ups: list


class Debate:
    def __init__(self, root, worker):
        self.root = root
        self.worker = worker
        self.lock = Lock()  # Serialize progress and checkpoint updates across this graph's workers.
        self.brief = read_file(root, BRIEF)[2]
        language = self.brief.get('output_language', 'Simplified Chinese')
        if not isinstance(language, str) or not language.strip():
            raise ValueError('output_language must be a nonempty language name')
        self.output_language = language.strip()
        self.issues = by_dispute(self.brief['issues'], ('topic',))
        state = self.read('run.json') if (root / 'run.json').exists() else {}
        self.parallel = state.get('progress', {}).get('debate_protocol', 0) >= 6
        if self.parallel:
            for issue in self.issues.values():
                text_fields(issue, ('driver', 'period', 'unit'))
        if not isinstance(self.brief['facts'], str) or not self.brief['facts'].strip():
            raise ValueError('debate brief requires neutral facts')
        self.sources = self.brief['sources']
        if not isinstance(self.sources, dict):
            raise ValueError('debate brief sources must be an object')
        for item in self.sources.values():
            if not all(isinstance(item[key], str) and item[key].strip()
                       for key in ('path', 'description')):
                raise ValueError('each source needs a local file and description')
            first, last = item['first_line'], item['last_line']
            if type(first) is not int or type(last) is not int or not 1 <= first <= last <= first + 60:
                raise ValueError('source line ranges must be positive and at most 61 lines')
        self.receipts = root / '.debate-graph'
        self.receipts.mkdir(exist_ok=True)

    def read(self, name):
        _, text, parsed = read_file(self.root, name)
        return parsed if parsed is not None else text

    def event(self, note, next_action='', role=None):
        with self.lock:
            update_progress(self.root, 'event', note=note[:500], next_action=next_action, role=role)

    def note_role(self, role, status, files, note, agent_id):
        with self.lock:
            checkpoint(self.root, role, status, files, note, agent_id)

    def turn(self, step, role, inputs, issues, session=None, receipt_id=None):
        receipt = self.receipts / ((receipt_id or f'{step}-{role}') + '.json')
        session_file = receipt.with_suffix('.session.json')
        if receipt.exists():
            result = self.read(str(receipt.relative_to(self.root)))
        else:
            if session_file.exists():
                saved_session = self.read(str(session_file.relative_to(self.root)))['agent_id']
                if session and session != saved_session:
                    raise ValueError('saved debate session does not match the original worker')
                session = saved_session

            def started(agent_id):
                if session and agent_id != session:
                    raise ValueError('debate turn must resume the original worker')
                save(session_file, {'agent_id': agent_id})
                if role in SIDES:
                    self.note_role(role, 'running', [], {
                        'opening': '根据中性底稿独立预测，提交后再看对手意见',
                        'questions': '已收到对手原始开篇，准备质询',
                        'replies': '已收到对手原始问题，逐条答复',
                        'revision': '复核退回，按具体要求补答',
                        'follow_up': '已收到双方共同的补证和追问',
                    }[step], agent_id)
                else:
                    self.event('已启动独立复核智能体')

            label = {'bull_case': '多方', 'bear_case': '空方'}.get(role, '独立复核员')
            try:
                instruction = (
                    f'你是伯克希尔的{label}。{INSTRUCTIONS[step]}\n'
                    f'Output language: {self.output_language}. Write all original prose in this language. '
                    'Keep verbatim quotes, source locators, IDs, and schema values unchanged.'
                )
                fields = ('dispute_id', *FIELDS[step])
                if self.parallel and step in {'opening', 'replies', 'revision', 'follow_up'}:
                    inputs = dict(inputs, model_definitions=[self.issues[key] for key in sorted(issues)])
                    if 'period' not in fields:
                        fields += ('period',)
                    fields += ('input_low', 'input_high', 'input_gap')
                    instruction += ('\n按给定 driver、unit 填写本方预测的有效期间 period 及两个十进制端点。'
                                    '题中的 period 是共同建模参照期，本方证据支持其他期间时按实际期间填。'
                                    '点估计填相同值。能量化时 input_gap 留空；证据不足时两端留空，'
                                    '在 input_gap 写明估计还缺什么。原始预测期间以外的外推交给估值环节。')
                result = self.worker(instruction, inputs, fields, session, started)
                if session and result['agent_id'] != session:
                    raise ValueError('debate turn must resume the original worker')
                self.validate(step, inputs, result, issues)
            except (ValueError, OSError) as exc:
                if isinstance(exc, WorkerFailure):
                    save(receipt.with_suffix('.failure.json'), {
                        'role': role, 'step': step, 'session_recorded': session_file.exists(),
                        **exc.details,
                    })
                if role in SIDES and session_file.exists():
                    agent = self.read(str(session_file.relative_to(self.root)))['agent_id']
                    detail = f'（{exc}）' if isinstance(exc, WorkerFailure) else ''
                    self.note_role(role, 'failed', [], f'{step} 执行中断{detail}，等待恢复', agent)
                elif isinstance(exc, WorkerFailure):
                    self.event(f'{label}的{step}执行中断（{exc}）', '核对失败记录后续跑辩论')
                raise ValueError(f'{label}的{step}未完成：{exc}') from exc
            save(receipt, result)
        return result, {row['dispute_id']: row for row in result['rows']}

    def validate(self, step, inputs, result, issues):
        optional = {'evidence_id', 'request_reason', 'instruction'}
        rows = by_dispute(result['rows'], tuple(key for key in FIELDS[step] if key not in optional))
        if rows.keys() != set(issues):
            raise ValueError(f'{step} must respond once to each assigned dispute')
        for row in rows.values():
            if self.parallel and step in {'opening', 'replies', 'revision', 'follow_up'}:
                text_fields(row, ('period',))
                low, high, gap = (row.get(key) for key in ('input_low', 'input_high', 'input_gap'))
                if not all(isinstance(field, str) for field in (low, high, gap)):
                    raise ValueError('each side must supply its model range or evidence gap')
                if gap.strip():
                    if low.strip() or high.strip():
                        raise ValueError('a missing estimate cannot also specify model endpoints')
                elif number(low) > number(high):
                    raise ValueError('model range endpoints are reversed')
                if step == 'follow_up' and row['decision'] == 'retain':
                    prior = inputs['prior_inputs'][row['dispute_id']]
                    if row['period'].strip() != prior['period'].strip():
                        raise ValueError('retaining a prediction must preserve its original period')
                    if bool(prior['input_gap'].strip()) != bool(gap.strip()) or (
                            not gap.strip() and (number(low), number(high)) != (
                                number(prior['input_low']), number(prior['input_high']))):
                        raise ValueError('retaining a prediction must preserve its original range')
            if step == 'questions' and row['target'].strip() not in inputs['opposing_opening']:
                raise ValueError('question must quote the opposing opening verbatim')
            if step == 'review':
                if (row['decision'], row['target']) not in {('accept', 'none'), ('revise', 'bull'),
                                                           ('revise', 'bear'), ('follow_up', 'both')}:
                    raise ValueError('review decision and target are inconsistent')
                if row['decision'] in {'revise', 'follow_up'} and not row['instruction'].strip():
                    raise ValueError('review revision needs a concrete instruction')
                if row['decision'] == 'follow_up' and not inputs.get('allow_follow_up'):
                    raise ValueError('the shared follow-up round is already closed')
                if row['decision'] == 'follow_up' and not isinstance(row.get('evidence_id'), str):
                    raise ValueError('follow-up evidence ID must be a string')
            if step == 'follow_up':
                check_follow_up_reply(row, inputs['prior_predictions'][row['dispute_id']])

    def open(self, state, role):
        result, rows = self.turn('opening', role, {'facts': self.brief['facts'], 'issues': list(self.issues.values())},
                                 self.issues)
        name = progress.OPENINGS[role]
        sections = []
        for issue, row in rows.items():
            heading = f'## {issue}\n\n{row["position"]}'
            if self.parallel:
                definition = self.issues[issue]
                value = row['input_gap'].strip() or f'{row["input_low"]}–{row["input_high"]}'
                heading += f'\n\n{definition["driver"]} ({row["period"]}, {definition["unit"]}): {value}'
            sections.append(heading + f'\n\n依据 {row["source_locator"]}\n\n反证 {row["counterevidence"]}'
                            f'\n\n改判条件 {row["change_trigger"]}')
        opening = '\n\n'.join(sections)
        self.publish(role, 'waiting', [name], '独立预测已封存', result, text=(name, opening))
        return {}

    def publish(self, role, status, names, note, result, *, text=None, data=None):
        with self.lock:
            record = inspect(self.root)['roles'][role]
            if record['status'] == status and set(names) <= {item['path'] for item in record['artifacts']}:
                if record['integrity_issues']:
                    raise ValueError('recorded debate submission changed: ' + role)
                return
            if record['status'] != 'running':
                checkpoint(self.root, role, 'running', [], '恢复已收到的提交', result['agent_id'])
            if text:
                name, content = text
                (self.root / name).write_text(content + '\n', encoding='utf-8')
            if data:
                name, content = data
                save(self.root / name, content)
            checkpoint(self.root, role, status, names, note, result['agent_id'])

    def question(self, state, role):
        roles = inspect(self.root)['roles']
        if ready(self.root, roles, role) not in {'questions', 'replies'}:
            raise ValueError('opposing opening is not ready')
        result, _ = self.turn('questions', role,
                              {'issues': list(self.issues.values()), 'opposing_opening': self.read(progress.OPENINGS[opposing_role(role)])},
                              self.issues, roles[role]['agent_id'])
        self.publish(role, 'waiting', [progress.OPENINGS[role], QUESTIONS[role]], '已提交引用对手原话的质询',
                     result, data=(QUESTIONS[role], result['rows']))
        return {}

    def reply(self, state, role):
        roles = inspect(self.root)['roles']
        if ready(self.root, roles, role) != 'replies':
            raise ValueError('opposing questions are not ready')
        sources = {key: value['description'] for key, value in self.sources.items()}
        result, rows = self.turn('replies', role, {'questions': self.read(QUESTIONS[opposing_role(role)]),
                                                  'available_sources': sources},
                                 self.issues, roles[role]['agent_id'])
        name = progress.DEBATE_OUTPUTS[role]
        text = '\n\n'.join(f'## {issue}\n\n{row["response"]}\n\n{row["position_after"]}'
                            for issue, row in rows.items())
        self.publish(role, 'complete', [progress.OPENINGS[role], QUESTIONS[role], REPLIES[role], name],
                     '已直接回复对手并登记改判条件', result, text=(name, text), data=(REPLIES[role], result['rows']))
        return {}

    def excerpt(self, key):
        item = self.sources.get(key)
        if not item:
            return None
        try:
            data, text, _ = read_file(self.root, item['path'])
        except (OSError, ValueError):
            return None
        first, last = item['first_line'], item['last_line']
        lines = text.splitlines()
        if last <= len(lines):
            excerpt = '\n'.join(lines[first - 1:last])[:12000]
            if excerpt.strip():
                return dict(source=key, file=item['path'], first_line=first, last_line=last,
                            excerpt=excerpt, sha256=hashlib.sha256(data).hexdigest())
        return None

    def collect(self, state):
        if (self.root / 'debate-evidence.json').exists():
            return {}
        requests = []
        for role in SIDES:
            for issue, row in replies(self.root, role).items():
                if not row['evidence_id'] and not row['request_reason']:
                    continue
                key = row['evidence_id']
                response = {'dispute_id': issue, 'role': role, 'source': key,
                            'request': row['request_reason'], 'status': 'unavailable'}
                excerpt = self.excerpt(key)
                if excerpt:
                    response.update(status='retrieved', **excerpt)
                requests.append(response)
                self.event(f'{progress.LABELS[role]}请求补证：{row["request_reason"]}。'
                           + ('已定位到指定材料。' if response['status'] == 'retrieved' else '可用资料中未找到。'))
        save(self.root / 'debate-evidence.json', {'requests': requests})
        return {}

    def follow_up_plan(self, rows):
        if (self.root / FOLLOW_UP_REQUEST).exists():
            leader = by_dispute(self.read(FOLLOW_UP_REQUEST), ('question', 'evidence_id', 'reason'))
        else:
            leader = {}
        requests = {}
        for issue, row in rows.items():
            if row['decision'] == 'follow_up':
                requests[issue] = dict(dispute_id=issue, question=row['instruction'],
                                       evidence_id=row.get('evidence_id', ''), reason=row['assumption_impact'],
                                       requested_by='reviewer')
        requests.update({issue: {key: row[key] for key in ('dispute_id', 'question', 'evidence_id', 'reason')}
                         | {'requested_by': 'leader'} for issue, row in leader.items()})
        prior = {role: replies(self.root, role) for role in SIDES}
        result = []
        for issue, request in sorted(requests.items()):
            if issue not in self.issues:
                raise ValueError('follow-up must address an existing debate dispute: ' + issue)
            if request['requested_by'] == 'leader' and request['evidence_id'] not in self.sources:
                raise ValueError('leader follow-up needs a source ID registered in debate-brief.json')
            predictions = {side: prior[role][issue]['position_after'] for role, side in SIDES.items()}
            if len(set(predictions.values())) < 2:
                raise ValueError('follow-up requires two distinct prior predictions: ' + issue)
            evidence = self.excerpt(request['evidence_id'])
            result.append(dict(request, evidence=evidence, predictions=predictions,
                               status='asked' if evidence else 'deferred'))
        return result

    def review(self, state):
        cycle = state['cycle']
        session = None
        if cycle:
            session = self.read('debate-review-pass-0.json')['agent_id']
            inputs = {'prior_review': self.read('debate-review-pass-0.json')['rows'],
                      'revisions': [self.read(name) for side in SIDES.values()
                                    if (self.root / (name := f'{side}-revision.json')).exists()]}
            if state.get('follow_ups'):
                inputs['follow_ups'] = state['follow_ups']
                inputs['allow_follow_up'] = False
                inputs['shared_answers'] = {name: self.read(name) for name in FOLLOW_UP_REPLIES.values()
                                            if (self.root / name).exists()}
        else:
            inputs = {'facts': self.brief['facts'], 'issues': list(self.issues.values()),
                      'submissions': {name: self.read(name) for role in SIDES
                                      for name in (progress.OPENINGS[role], QUESTIONS[role], REPLIES[role])},
                      'retrieved': self.read('debate-evidence.json'), 'allow_follow_up': True,
                      'available_sources': {key: item['description'] for key, item in self.sources.items()},
                      'leader_requests': self.read(FOLLOW_UP_REQUEST) if (self.root / FOLLOW_UP_REQUEST).exists() else []}
        result, rows = self.turn('review', 'reviewer', inputs, self.issues, session, f'review-{cycle}')
        if result['agent_id'] in {record.get('agent_id') for record in inspect(self.root)['roles'].values()}:
            raise ValueError('debate reviewer must be independent of every research role')
        save(self.root / f'debate-review-pass-{cycle}.json', result)
        follow_ups = self.follow_up_plan(rows) if not cycle else state.get('follow_ups', [])
        decision = 'revise' if any(row['decision'] == 'revise' for row in rows.values()) else 'accept'
        if not cycle and any(item['status'] == 'asked' for item in follow_ups):
            self.event('双方首答已保存，将把相同问题与证据发给原辩手。')
        else:
            self.event(f'独立复核第 {cycle + 1} 次判定：' + ('退回指定争点。' if decision == 'revise' else '通过本轮辩论。'))
        return {'decision': decision, 'follow_ups': follow_ups}

    def revise(self, state):
        prior = self.read('debate-review-pass-0.json')['rows']
        evidence = self.read('debate-evidence.json')
        follow_ups = state.get('follow_ups', [])
        shared = [item for item in follow_ups if item['status'] == 'asked']
        covered = {item['dispute_id'] for item in follow_ups}
        for item in shared:
            source = item['evidence']
            if self.excerpt(source['source']) != source:
                raise ValueError('follow-up evidence changed after the shared question was recorded')
        roles = inspect(self.root)['roles']
        for role, name in REPLIES.items():
            if {'path': name, 'sha256': digest(self.root / name)} not in roles[role]['artifacts']:
                raise ValueError('the original reply changed before the follow-up: ' + name)
        for role, side in SIDES.items():
            if not shared:
                break
            record = inspect(self.root)['roles'][role]
            name = FOLLOW_UP_REPLIES[role]
            inputs = {'shared_questions': [{key: item[key] for key in ('dispute_id', 'question', 'evidence')}
                                           for item in shared],
                      'prior_predictions': {item['dispute_id']: item['predictions'][side] for item in shared}}
            if self.parallel:
                role_replies = replies(self.root, role)
                inputs['prior_inputs'] = {
                    issue: {key: role_replies[issue][key] for key in ('period', 'input_low', 'input_high', 'input_gap')}
                    for issue in inputs['prior_predictions']}
            result, _ = self.turn('follow_up', role, inputs, inputs['prior_predictions'], record['agent_id'])
            names = list(dict.fromkeys([item['path'] for item in record['artifacts']] + [name]))
            self.publish(role, 'complete', names, '已提交共同追问的答复', result,
                         data=(name, result['rows']))
        for role, side in SIDES.items():
            assigned = [row for row in prior if row['target'] == side and row['dispute_id'] not in covered]
            if not assigned:
                continue
            name = f'{side}-revision.json'
            self.event(f'自动转交给{progress.LABELS[role]}：{assigned[0]["instruction"]}', '等待被退回的争点补答')
            record = inspect(self.root)['roles'][role]
            result, _ = self.turn('revision', role, {'review': assigned, 'retrieved': evidence},
                                  {row['dispute_id'] for row in assigned}, record['agent_id'])
            names = [item['path'] for item in record['artifacts'] if item['path'] != name] + [name]
            self.publish(role, 'complete', names, '已提交独立复核要求的补答', result,
                         data=(name, result['rows']))
        return {'cycle': 1}

    def finish(self, state):
        records, lines = [], ['# 多空交锋', '']
        for issue in self.issues:
            lines += [f'## {self.issues[issue]["topic"]}', '']
            for role, side in SIDES.items():
                opponent = opposing_role(role)
                question = next(row['question'] for row in self.read(QUESTIONS[role]) if row['dispute_id'] == issue)
                reply = replies(self.root, opponent)[issue]
                records.append(dict(dispute_id=issue, **{'from': side}, to=SIDES[opponent],
                                    question=question, response=reply['response'], concession=reply['concession'],
                                    evidence=[progress.OPENINGS[role], progress.DEBATE_OUTPUTS[opponent]]))
                lines += [f'**{progress.LABELS[role]}质询**　{question}', '', f'**答复**　{reply["response"]}', '',
                          f'**承认的限制**　{reply["concession"]}', '', f'**改判条件**　{reply["change_trigger"]}', '']
        check_transcript(self.root, inspect(self.root)['roles'], set(self.issues), records)
        save(self.root / 'debate-transcript.json', records)
        links = [BRIEF, 'debate-evidence.json', 'debate-review-pass-0.json']
        if self.parallel:
            save(self.root / 'debate-positions.json', final_positions(self.root, self.issues, inspect(self.root)['roles']))
            links.append('debate-positions.json')
        if state['cycle']:
            links += ['debate-review-pass-1.json', *(name for side in SIDES.values()
                                                     if (self.root / (name := f'{side}-revision.json')).exists())]
        follow_ups = state.get('follow_ups', [])
        if follow_ups:
            names = [name for name in FOLLOW_UP_REPLIES.values() if (self.root / name).exists()]
            review = f'debate-review-pass-{state["cycle"]}.json'
            save(self.root / FOLLOW_UP, {'requests': follow_ups,
                                        'dependencies': [*names, 'debate-review-pass-0.json', review]})
            lines += ['## 定向追问 / Targeted follow-up', '']
            for item in follow_ups:
                lines += [f'### {item["dispute_id"]}', '', item['question'], '', item['status'], '']
                for name in names:
                    for row in self.read(name):
                        if row['dispute_id'] == item['dispute_id']:
                            lines += [f'**{name.split("-")[0]}**', '',
                                      ' · '.join(row[key] for key in FIELDS['follow_up']), '']
                judgment = next(row for row in self.read(review)['rows'] if row['dispute_id'] == item['dispute_id'])
                lines += ['**独立复核 / Independent review**', '', judgment['independent_judgment'], '',
                          judgment['assumption_impact'], '']
            links.append(FOLLOW_UP)
        lines += [' · '.join(f'[{name}]({name})' for name in links)]
        (self.root / 'cross-examination.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        if inspect(self.root)['progress']['stage'] == 'debate':
            if state['decision'] == 'accept':
                update_progress(self.root, 'stage', stage='valuation', note='多空交锋经独立复核通过',
                                next_action='财务角色分别复算双方参数与价值差额，负责人列出可区分两方的披露')
            else:
                update_progress(self.root, 'stage', stage='blocked', note='补答后的辩论仍被独立复核退回',
                                next_action='查看复核意见，补充新证据后再安排修订')
        return {}

    def graph(self, saver, pause_after_replies=False):
        graph = StateGraph(DebateState)
        graph.add_node('collect_evidence', self.collect)
        graph.add_node('independent_review', self.review)
        graph.add_node('targeted_revision', self.revise)
        graph.add_node('finish', self.finish)
        previous = START
        for step, action in (('opening', self.open), ('questions', self.question), ('replies', self.reply)):
            nodes = []
            for role, side in SIDES.items():
                name = f'{side}_{step}'
                graph.add_node(name, partial(action, role=role))
                graph.add_edge(previous, name)
                nodes.append(name)
            join = f'{step}_complete'
            graph.add_node(join, lambda state: {})
            graph.add_edge(nodes, join)
            previous = join
        graph.add_edge(previous, 'collect_evidence')
        graph.add_edge('collect_evidence', 'independent_review')
        graph.add_conditional_edges('independent_review',
                                    lambda s: 'targeted_revision' if not s['cycle'] and
                                    (s['decision'] == 'revise' or s.get('follow_ups')) else 'finish',
                                    ['targeted_revision', 'finish'])
        graph.add_edge('targeted_revision', 'independent_review')
        graph.add_edge('finish', END)
        return graph.compile(checkpointer=saver, interrupt_before=['collect_evidence'] if pause_after_replies else None)


def run_live_debate(directory, *, resume=False, worker=codex_turn, pause_after_replies=False,
                    effort=None, timeout=None):
    root = Path(directory).resolve()
    if not (root / 'run.json').is_file():
        raise ValueError('initialize a research run before dispatching the debate')
    if worker is codex_turn and (effort is not None or timeout is not None):
        worker = partial(codex_turn, effort=effort, timeout=timeout)
    # A write transaction excludes other invocations using the same run, across threads or processes.
    with closing(sqlite3.connect(root / '.debate-graph.lock', timeout=0)) as lock:
        try:
            lock.execute('BEGIN IMMEDIATE')
        except sqlite3.OperationalError as exc:
            raise ValueError('another invocation owns the live debate') from exc
        debate = Debate(root, worker)
        manifest_hash = digest(root / BRIEF)
        config = {'configurable': {'thread_id': 'berkshire-live-debate'}, 'max_concurrency': 2}
        with tracing_context(enabled=False), SqliteSaver.from_conn_string(str(root / '.debate-graph' / 'state.sqlite3')) as saver:
            if resume and pause_after_replies:
                raise ValueError('set pause_after_replies only when starting a debate')
            graph = debate.graph(saver, pause_after_replies)
            snapshot = graph.get_state(config)
            if resume:
                if not snapshot.values or snapshot.values['brief_hash'] != manifest_hash:
                    raise ValueError('the debate checkpoint is missing or the brief changed')
                initial = None
            else:
                if snapshot.values:
                    raise ValueError('the debate already has a checkpoint; use --resume')
                state = inspect(root)
                if state['progress'].get('debate_protocol', 0) < 4 or state['progress']['stage'] not in {'research', 'debate'}:
                    raise ValueError('live debate requires a protocol 4 research run ready for debate')
                if any(state['roles'][role]['status'] != 'pending' for role in SIDES):
                    raise ValueError('start LangGraph before the manual debate has dispatched workers')
                if state['progress']['stage'] == 'research':
                    update_progress(root, 'stage', stage='debate', note='LangGraph 接管多空调度',
                                    next_action='并行派出两位辩手，封存独立预测')
                initial = {'brief_hash': manifest_hash, 'cycle': 0}
            result = graph.invoke(initial, config, durability='sync') if initial is not None or snapshot.next else snapshot.values
        if 'decision' not in result:
            return {'scope': 'debate', 'status': 'PAUSED', 'stage': 'debate',
                    'dashboard': str(root / 'progress.html')}
        output = {'scope': 'debate', 'status': 'COMPLETE' if result['decision'] == 'accept' else 'BLOCKED',
                  'revision_rounds': result['cycle'], 'stage': inspect(root)['progress']['stage'],
                  'dashboard': str(root / 'progress.html'), 'transcript': str(root / 'cross-examination.md'),
                  'review': str(root / f'debate-review-pass-{result["cycle"]}.json')}
        if result.get('follow_ups'):
            output['follow_up'] = str(root / FOLLOW_UP)
        if not (root / 'debate-graph-result.json').exists() or debate.read('debate-graph-result.json') != output:
            save(root / 'debate-graph-result.json', output)
        return output
