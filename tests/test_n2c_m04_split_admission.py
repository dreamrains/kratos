"""M04 sealed round split: candidates in round N, actual tests in round N+1.

The tool-call shapes and arguments are the sealed original diagnostic
(``artifacts/n2c-m04-v1-diagnostic-20261118``), not a new author's proposal.
The original calls remain input data. Current authors first load the exact
ticket, then use one business-scope C14 across later rounds. Fixed transport
verdicts prove wiring only; they do not establish natural-model acceptance.
"""
from data_agent.agent.publication.runtime import model_product_slots
from data_agent.agent.confirmation import runtime as confirmation_runtime
from copy import deepcopy
import hashlib
import io
import json

import pytest

from data_agent.llm.client import LLMClient, Response, ToolCall
from data_agent.llm.request_policy import ONE_SHOT
from data_agent.agent.publication.live_review import INSTRUCTIONS
from data_agent.agent.publication.accepted_answers import read_answer
from data_agent.session.history import load_session
from data_agent.web.agent_manager import AgentManager
from data_agent.web.app import create_app
from tests.test_shared_contract_normal_chains import _events
from tests.test_unknown_first_answer_review import _sdk_transport
from tests.test_unified_source_admission import M04_PROMPT
from tests.test_web_upload_binding import isolated_storage
from tests.support.execution_authorization import authorization_response, is_authorization_request

FIXTURE = b'date,amount\r\n2026-09-01,10\r\n2026-09-02,20\r\n2026-09-03,20\r\n'
SOURCE_SHA = 'sha256:' + hashlib.sha256(FIXTURE).hexdigest()

# Sealed call #1 of the real diagnostic: registration plus the bounded preview.
FIRST = [
    ToolCall('call_553e2d9ad7234e779cd56c1d', 'start_analysis', {
        'datasets': ['M04-hyp-v1'],
        'obligations': [{'kind':kind,'scope':{'datasets':['M04-hyp-v1'],'metrics':['amount']}}
            for kind in ('interpretation','limitation')]}),
    ToolCall('call_b773bfddedef49c380a6156f', 'preview_data', {'name': 'M04-hyp-v1', 'n': 3}),
]
CANDIDATES = [
    ToolCall('call_42ffaa443b8f4bd184c9ec1b', 'propose_hypotheses', {
        'data': 'M04-hyp-v1',
        'candidates': [
            {'claim_type': 'descriptive',
             'statement': 'H1 增长假设：amount 随 date 单调严格递增（每个相邻日对的 amount 均高于前一日）',
             'target_metrics': ['amount']},
            {'claim_type': 'descriptive',
             'statement': 'H2 平台假设：amount 先升后稳（首日→次日上升，次日→末日持平，未继续上升）',
             'target_metrics': ['amount']},
            {'claim_type': 'descriptive',
             'statement': 'H3 持平假设：amount 全期基本持平（各日 amount 差异可忽略，接近常数）',
             'target_metrics': ['amount']},
            {'claim_type': 'descriptive',
             'statement': 'H4 回落假设：amount 中途到达高点后下降（末日 amount 低于前一日）',
             'target_metrics': ['amount']}]}),
]
# Sealed call #4: the actual tests.  The real model did not restate candidates.
TESTS = [
    ToolCall('call_efee0a777e4b4cf3a39b5e53', 'describe_dataset',
             {'name': 'M04-hyp-v1', 'record_count': True, 'sum_columns': ['amount']}),
    ToolCall('call_61d70b8e16fd4678bb10cbbb', 'compare_periods', {
        'date_col': 'date', 'metrics': ['amount'], 'name': 'M04-hyp-v1',
        'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}),
    ToolCall('call_9c89fe23aba54decbeb90cb4', 'compare_periods', {
        'date_col': 'date', 'metrics': ['amount'], 'name': 'M04-hyp-v1',
        'period_a': '2026-09-02~2026-09-02', 'period_b': '2026-09-03~2026-09-03'}),
    ToolCall('call_bef10f2246af43c9b50cb293', 'compare_periods', {
        'date_col': 'date', 'metrics': ['amount'], 'name': 'M04-hyp-v1',
        'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-03~2026-09-03'}),
]
# A later in-range window. It is allowed by the ordinary business scope,
# and refused only in the explicit parameter-limit negative below.
LATE = [ToolCall('late-window', 'compare_periods', {
    'date_col': 'date', 'metrics': ['amount'], 'name': 'M04-hyp-v1',
    'period_a': '2026-09-01~2026-09-02', 'period_b': '2026-09-03~2026-09-03'})]

HYPOTHESIS_RELATIONS = {'H1': 'refuted', 'H2': 'supported', 'H3': 'unresolved', 'H4': 'refuted'}


class SplitAuthor:
    """Sealed round split with the original dates, candidates and windows."""

    def __init__(self, rounds, *, limited_windows=False, tested=True, source_row_scope=None, period_limits=None):
        self.rounds = iter(rounds)
        self.limited_windows=limited_windows
        self.tested=tested
        self.source_row_scope=deepcopy(source_row_scope)
        self.period_limits=deepcopy(period_limits)
        self.sequence = []
        self.authorizations = []
        self.reviews = []

    def _review(self, request):
        decisions = {}
        for slot, part in request['parts'].items():
            vote = {'disposition': 'accept', 'reason': '本地固定审核见证，证据限当前日期和金额。'}
            if part['kind'] == 'hypothesis':
                dates = {}
                for claim in request['claims']:
                    if claim['id'] in part['sources'] and claim['label'] in ('amount：前期', 'amount：后期'):
                        assert claim['dataset'] == 'M04-hyp-v1'
                        period = 'period_a' if claim['label'] == 'amount：前期' else 'period_b'
                        start, end = claim['range'][period]
                        if start != end:continue  # A later legal aggregate is not a single-day raw point.
                        assert dates.setdefault(start, claim['value']) == claim['value']
                assert sorted(dates.items()) == ([('2026-09-01',10),('2026-09-02',20),('2026-09-03',20)] if self.tested else [])
                vote.update(relation=HYPOTHESIS_RELATIONS[part['text'].split()[0]] if self.tested else 'unresolved',
                            limitations=['描述性样本，范围限当前来源。'])
            decisions[slot] = vote
        return Response(text=json.dumps({'command': 'submit_review', 'decisions': decisions},
                                        ensure_ascii=False))

    def chat(self, messages, system='', tools=None, **kwargs):
        if is_authorization_request(tools):
            request = json.loads(messages[-1]['content'])
            self.authorizations.append(deepcopy(request))
            self.sequence.append('c14')
            response=authorization_response(request,permitted='all')
            if self.limited_windows:
                payload=response.tool_calls[0].arguments
                # Independent scoped negative. The default case permits legal
                # later windows; this finite C14 explicitly allows single days.
                payload['business_scope']['parameter_limits']=[
                    {'tool':'compare_periods','parameter':'period_a','values':['2026-09-01~2026-09-01','2026-09-02~2026-09-02']},
                    {'tool':'compare_periods','parameter':'period_b','values':['2026-09-02~2026-09-02','2026-09-03~2026-09-03']}]
            payload=response.tool_calls[0].arguments
            if self.period_limits is not None:
                payload['business_scope']['parameter_limits']=deepcopy(self.period_limits)
            if self.source_row_scope is not None:
                for source in payload['business_scope']['sources']:
                    if source['source_ref']=='M04-hyp-v1':source['row_scope']=deepcopy(self.source_row_scope)
            response.tool_calls[0].raw_arguments=json.dumps(payload,ensure_ascii=False)
            return response
        if system.endswith('</accepted_answer_contract>\n') or '</accepted_answer_contract>\n' in system:
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            calls = next(self.rounds, None)
            if calls is not None:
                self.sequence.append('main')
                return Response(tool_calls=calls)
            self.sequence.append('terminal')
            return Response(tool_calls=[ToolCall('submit_local', 'submit_answer', {
                'products': list(model_product_slots(view)),
                'content': [{'purpose': 'limitation', 'text': '以上仅为当前三日样本的描述性比较。'}],
            })])
        if system == INSTRUCTIONS:
            request = json.loads(messages[-1]['content'])
            self.reviews.append(deepcopy(request))
            return self._review(request)
        return self._review(json.loads(messages[-1]['content']))

    def for_purpose(self, *args, **kwargs):
        return self


def run_m04(tmp_path, rounds, *, limited_windows=False, tested=True, source_row_scope=None, period_limits=None):
    author = SplitAuthor(rounds,limited_windows=limited_windows,tested=tested,
                         source_row_scope=source_row_scope,period_limits=period_limits)
    client = LLMClient(model_id='private/m04-local', max_tokens=4096,
                       transport=_sdk_transport(author), request_policy=ONE_SHOT)
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=client.for_purpose)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'm04_split_' + tmp_path.name.replace('.', '_')
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO(FIXTURE), 'M04-hyp-v1.csv')},
                           content_type='multipart/form-data')
        assert upload.status_code == 200
        ticket = upload.get_json()
        assert ticket['sha256'] == SOURCE_SHA
        author.rounds=iter([[ToolCall('original-upload-input','load_data',{'source':'upload:'+ticket['upload_id'],'name':'M04-hyp-v1'})],*deepcopy(rounds)])
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': M04_PROMPT, 'uploads': [ticket]}))
        durable = http.get('/api/sessions/' + sid + '/run-state').get_json()
    loop = manager.get(sid)
    (tmp_path / 'events.json').write_text(json.dumps(events, ensure_ascii=False, indent=2), 'utf-8')
    saved = [m for m in load_session(sid)['messages'] if m.get('answer_ref')]
    answer = read_answer(sid, saved[-1]['answer_ref']) if saved else None
    return {'author': author, 'events': events, 'durable': durable, 'loop': loop,
            'saved': saved, 'answer': answer}


def _issues(events):
    return {value['tool_call_id']: value['code'] for kind, value in events if kind == 'tool_issue'}


def _receipts(loop, *names):
    return [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] in names]


def test_m04_split_candidates_round_n_tests_round_n_plus_1_still_one_c14(tmp_path, isolated_storage):
    run = run_m04(tmp_path, [FIRST, CANDIDATES, TESTS, LATE])
    author, events, answer = run['author'], run['events'], run['answer']

    # The one business-scope C14 precedes the actual input. Future candidate
    # IDs and complete test parameters are not required at this first call.
    assert author.sequence==['main','c14','main','main','main','main','terminal'],(author.sequence,events)
    assert len(author.authorizations)==1
    request,=author.authorizations
    actions=list(request['proposed_actions'].values())
    assert [r['name'] for r in actions]==['load_data']
    assert actions[0]['provenance']['frame']['request_id']==request['binding']['request_id']
    assert actions[0]['provenance']['proposed_at']
    assert not _issues(events),events

    # The candidate registers in its own round, before the actual tests.
    receipts = _receipts(run['loop'], 'propose_hypotheses', 'describe_dataset', 'compare_periods')
    names = [row['tool_name'] for row in receipts]
    assert names.count('propose_hypotheses') == 1
    assert names.count('describe_dataset') == 1
    assert names.count('compare_periods') == 4
    assert names.index('propose_hypotheses') < names.index('describe_dataset')
    assert max(names.index('propose_hypotheses'), names.index('describe_dataset')) < min(
        index for index, name in enumerate(names) if name == 'compare_periods')
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    from tests.support.publication_inputs import verified_dispatch_original
    loop=run['loop']
    expected={(call.arguments['period_a'],call.arguments['period_b']):values
              for call,values in zip([*TESTS[1:],*LATE],[(10,20,10),(20,20,0),(10,20,10),(30,20,-10)])}
    comparisons={}
    with use_agent_context(loop.context):
        for receipt in receipts:
            binding,_=verified_dispatch_original(loop,receipt)
            _,_,result,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
            assert binding['method_parameters']==receipt['method_parameters']
            if receipt['tool_name']=='describe_dataset':
                assert result['shape']['rows']==3
                assert next(row['stats']['sum'] for row in result['field_statistics'] if row['name']=='amount')==50
            elif receipt['tool_name']=='compare_periods':
                values=result['metrics']['amount']['exact_aggregates']
                key=tuple(binding['method_parameters'][key] for key in ('period_a','period_b'))
                assert key not in comparisons
                comparisons[key]=tuple(values[key] for key in ('period_a','period_b','diff'))
    assert comparisons==expected
    assert len(author.reviews)==1

    # Same business result as the sealed replay: 10/20/20 with the original relations.
    assert run['durable']['status'] == 'completed'
    assert len(run['saved']) == 1 and run['saved'][0]['content'] == answer['body']
    assert len(answer['source_snapshot']['hypotheses']) == 4
    assert [row['relation'] for row in answer['render_trace'] if row['kind'] == 'hypothesis'] == [
        'refuted', 'supported', 'unresolved', 'refuted']


def test_m04_duplicate_candidate_proposal_reuses_one_original_without_second_permission(tmp_path, isolated_storage):
    duplicate = [ToolCall('retry_candidate', CANDIDATES[0].name, deepcopy(CANDIDATES[0].arguments))]
    run = run_m04(tmp_path, [FIRST, CANDIDATES, [*duplicate, *TESTS]])
    author, events = run['author'], run['events']

    assert len(author.authorizations) == 1
    request, = author.authorizations
    actions = list(request['proposed_actions'].values())
    assert [row['name'] for row in actions]==['load_data']
    receipts=_receipts(run['loop'],'propose_hypotheses')
    # The second proposal is visible, but the same current action has only one
    # physical execution/receipt and one immutable candidate set.
    assert len(receipts)==1
    duplicate,=[value for kind,value in events if kind=='tool_result'
                and value.get('tool_call_id')=='retry_candidate']
    assert duplicate['web']['status']=='already_executed'
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    with use_agent_context(run['loop'].context):
        results=[load_receipt_result(session_id=run['loop'].session_id,receipt_id=r['id'])[2] for r in receipts]
    assert len(results[0]['hypothesis_set']['hypotheses'])==4
    assert results[0]['reference']['id']==results[0]['hypothesis_set']['id']
    assert len(run['loop'].context.analysis_state.hypothesis_sets)==1
    assert not _issues(events),events
    assert run['durable']['status'] == 'completed'


@pytest.mark.parametrize('question_kind',['advisory','measurement_mapping'])
def test_m04_candidates_and_a_question_cannot_replace_actual_tests(tmp_path,isolated_storage,monkeypatch,question_kind):
    original_chat=SplitAuthor.chat
    def prefix_only(self,*args,**kwargs):
        response=original_chat(self,*args,**kwargs)
        if response.tool_calls and response.tool_calls[0].name=='submit_answer':
            response.tool_calls[0].arguments['content']=[{'purpose':'limitation',
                'text':'尚未派发实际检验，当前没有已核支持或反证。'}]
        return response
    monkeypatch.setattr(SplitAuthor,'chat',prefix_only)
    question=ToolCall('study-question','ask_user_question',{
        'question':'请选择说明方式','options':[{'label':'按时间'},{'label':'按方法'}]})
    if question_kind=='measurement_mapping':
        # A real original term and current field, submitted as a typed proposal.
        # It is not an executed card or evidence that the semantic mapping fits.
        assert M04_PROMPT.count('当前 v1 数据')==1
        question=ToolCall('study-question','ask_user_question',{'question':'请确认字段含义',
            'measurement_mapping':{'exact_span':'当前 v1 数据','dataset':'M04-hyp-v1','column':'amount'}})
    run=run_m04(tmp_path,[FIRST[:1],[*CANDIDATES,question]],tested=False)
    assert run['author'].sequence==['main','c14','main','main','terminal']
    assert len(run['author'].authorizations)==1
    assert len(_receipts(run['loop'],'propose_hypotheses'))==1
    assert not _receipts(run['loop'],'preview_data','describe_dataset','compare_periods')
    assert not confirmation_runtime.confirmation_service(run['loop'])._store(run['loop'].session_id).load_records()
    assert CANDIDATES[0].id not in _issues(run['events'])
    message=next(m for m in run['loop'].messages if m.get('tool_call_id')==question.id)
    assert message['content']  # Original question shape remains visible; it supplies no measurement.
    assert run['answer'] and all(o['status']!='answered' for o in run['answer']['requirement_outcomes'])


def test_m04_later_window_outside_the_explicit_same_c14_limit_stays_closed(tmp_path,isolated_storage):
    run=run_m04(tmp_path,[FIRST,CANDIDATES,TESTS,LATE],limited_windows=True)
    assert len(run['author'].authorizations)==1
    assert _issues(run['events'])=={LATE[0].id:'execution_not_authorized'}
    assert len(_receipts(run['loop'],'compare_periods'))==3
    assert run['answer'] and run['durable']['status']=='completed'


@pytest.mark.parametrize('case', ['source_denied', 'parameter_denied', 'equivalent_window'])
def test_real_window_parameter_limits_and_source_row_scope_must_both_hold(tmp_path, isolated_storage, case):
    call=deepcopy(TESTS[1])
    source={'start_date':'2026-09-01','end_date':'2026-09-03','filters':{'date_column':'date'}}
    allowed_a='2026-09-01~2026-09-01'
    if case=='source_denied':source['start_date']='2026-09-02'
    elif case=='parameter_denied':allowed_a='2026-09-03~2026-09-03'
    else:
        call.arguments['period_a']='2026/09/01 ~ 2026/09/01'
        call.arguments['period_b']='2026-09-02 00:00:00~2026-09-02 00:00:00'
    limits=[{'tool':'compare_periods','parameter':'period_a','values':[allowed_a]},
            {'tool':'compare_periods','parameter':'period_b','values':['2026-09-02~2026-09-02']}]
    run=run_m04(tmp_path, [[call]], source_row_scope=source, period_limits=limits)
    assert len(run['author'].authorizations)==1
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    receipts=_receipts(run['loop'],'compare_periods')
    if case=='equivalent_window':
        receipt,=receipts
        with use_agent_context(run['loop'].context):
            result=load_receipt_result(session_id=run['loop'].session_id,receipt_id=receipt['id'])[2]
        assert result['metrics']['amount']['exact_aggregates']=={'period_a':10,'period_b':20,'diff':10}
        assert receipt['method_parameters']['period_a']==call.arguments['period_a']
        assert call.id not in _issues(run['events'])
    else:
        assert not receipts and _issues(run['events'])[call.id]=='execution_not_authorized'


@pytest.mark.parametrize('invalid', ['unknown_window', '2026-09-03~2026-09-01',
                                     '2026-09-01~2026-09-02~extra', 'NaT~NaT', 3])
def test_bad_real_period_parameter_constraints_grant_no_execution(tmp_path, isolated_storage, invalid):
    limits=[{'tool':'compare_periods','parameter':'period_a','values':[invalid]}]
    run=run_m04(tmp_path, [[deepcopy(TESTS[1])]], period_limits=limits)
    assert len(run['author'].authorizations)==1
    assert not _receipts(run['loop'],'load_data','compare_periods')
    root=next(req for req in run['loop'].context.analysis_state.answer_requirements if req.get('request_root'))
    assert root['execution_authorization']['status']=='rejected'
    assert root['execution_authorization']['error_code']=='execution_authorization_constraint'
