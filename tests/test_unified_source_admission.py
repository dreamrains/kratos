"""Unified source and action admission against the sealed 11-15 proposal shapes.

The 8fb5051 diagnostic originals showed C14 approving the model's real
registration proposals while the host's obligation binding silently dropped
them: M02 quoted unnamed-operand action clauses, M04 quoted a recognized
clause only in part, and M05 quoted the measurement suffix of the recognized
order summary. These witnesses pin the unified binding, the two same-batch
dependency negatives, and the matching positive read.
"""
import io
import json

import pytest

from tests.test_n2_publication_simplification import MATRIX, ReceiptAuthor, sealed_file, curve_registration, hypothesis_registration
from tests.test_n2_request_delivery import RemainingReview
from tests.test_shared_contract_normal_chains import _app, _answer, _events
from tests.test_web_upload_binding import isolated_storage
from tests.support.publication_runtime import published_refs

M05_PROMPT = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M05']['prompts'][0]
SUFFIX_QUOTE = '明确计算并列出订单记录数与 amount 总额'
# The exact obligation list C14 #0019 approved in the sealed batch.
SEALED_M05_OBLIGATIONS = [
    {'dataset': 'M01-sales', 'source_text': SUFFIX_QUOTE,
     'scope': {'datasets': ['M01-sales'], 'quantity': 'rows'}},
    {'dataset': 'M01-sales', 'source_text': SUFFIX_QUOTE,
     'scope': {'datasets': ['M01-sales'], 'metrics': ['amount'], 'quantity': 'sum'}},
]


M05_OBLIGATIONS=[{'kind':'measurement','source_ref':{'message_ref':'$original_message',
    'start':M05_PROMPT.index(SUFFIX_QUOTE),'end':M05_PROMPT.index(SUFFIX_QUOTE)+len(SUFFIX_QUOTE)},
    'scope':row['scope']} for row in SEALED_M05_OBLIGATIONS]


def _author(actions, choose=None, content=(), *, authorization_permissions='none'):
    return ReceiptAuthor(actions, choose or (lambda row: False), content, authorization_permissions=authorization_permissions)


def _upload(http, name):
    raw = sealed_file(name + '.csv')
    response = http.post('/api/upload', data={'file': (io.BytesIO(raw), name + '.csv')},
                         content_type='multipart/form-data')
    assert response.status_code == 200
    return response.get_json()


def _run(http, manager, sid, prompt, author, review, uploads=()):
    review.review_originals.add(prompt)
    loop = manager.get(sid)
    if loop is None:
        # The app factory resolves the current session lazily.
        manager._client_factory = lambda **_: author
        manager._auxiliary_client_factory = lambda: review
    else:
        loop.client, loop.auxiliary_llm_client = author, review
    events = _events(http.post('/api/chat', json={
        'session_id': sid, 'message': prompt, 'uploads': list(uploads)}))
    assert not author.errors, author.errors
    return events, manager.get(sid)


def _current_root(state, request_id):
    return next(r for r in state.answer_requirements if r.get('request_root')
                and r.get('source_message_ref') == request_id)


def _last_request_id(loop):
    return next(m['request_id'] for m in reversed(loop.messages)
                if m.get('role') == 'user' and m.get('request_id'))


def _turn_receipts(state, root_id, *names):
    return [r for r in state.tool_receipts
            if r['request_requirement_id'] == root_id and r['tool_name'] in names]


@pytest.mark.parametrize('measure', [False, True])
def test_attachment_can_stay_unused_or_support_independent_calculation(tmp_path, isolated_storage, measure):
    concept = 'p值是在零假设及模型假设成立时，得到当前或更极端观测结果的概率。'
    question = '请解释 p 值的含义。'
    original = (M05_PROMPT + '\n另外，' if measure else '本附件只作备用，本轮不要读取或计算。') + question
    actions = [('start_analysis', {'datasets': ['M01-sales'], 'obligations': M05_OBLIGATIONS}),
               ('describe_dataset', {'name': 'M01-sales', 'record_count': True, 'sum_columns': ['amount']})] if measure else []
    author = _author(actions,lambda row:row.get('target',{}).get('statistic') in {'rows','sum'},
        content=[{'purpose': 'knowledge', 'text': concept}], authorization_permissions='all')
    review = RemainingReview(texts=[concept],proposals=M05_OBLIGATIONS if measure else [], authorization_permissions='all')
    review.authorization_permissions = 'all' if measure else 'none'
    app, manager = _app(author, review)
    with app.test_client() as http:
        ticket = _upload(http, 'M01-sales')
        author.tickets = {'M01-sales': ticket} if measure else {}
        events, loop = _run(http, manager, 'attached_concept', original, author, review, [ticket])
        _, _, answer = _answer(http, manager, 'attached_concept', events)
    assert len(review.authorization_requests)==int(measure) and len(review.wire) == 1
    assert concept in answer['body'] and [o['status'] for o in answer['requirement_outcomes']] == ['answered']
    receipts = loop.context.analysis_state.tool_receipts
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert [r['tool_name'] for r in receipts if r['tool_name']!='tool_search'] == (
        ['load_data','start_analysis', 'describe_dataset'] if measure else [])
    assert {c['value'] for c in claims} == ({12, 120} if measure else set())


@pytest.mark.parametrize('omission', [None, 'execution', 'answer'])
def test_sealed_m05_suffix_obligation_registers_and_reads_this_turns_object(tmp_path, isolated_storage, omission):
    app, manager = _app(_author([], authorization_permissions='all'), RemainingReview(authorization_permissions='all'))
    sid = 'unified_m05_suffix_' + tmp_path.name
    obligations = M05_OBLIGATIONS[:1] if omission == 'execution' else M05_OBLIGATIONS
    columns = [] if omission == 'execution' else ['amount']
    actions = [('start_analysis', {'datasets': ['M01-sales'], 'obligations': obligations}),
               ('describe_dataset', {'name': 'M01-sales', 'record_count': True, 'sum_columns': columns})]
    selected = set() if omission == 'answer' else {'rows'}
    if omission is None:
        selected.add('sum')
    author = _author(actions, lambda row: row.get('target', {}).get('statistic') in selected,
                     [{'purpose': 'limitation', 'text': '本轮只覆盖当前快照；amount 单位未知。'}], authorization_permissions='all')
    class OriginalM05Review(RemainingReview):
        def review_live(self,view):
            response=super().review_live(view)
            if omission=='execution':
                from data_agent.llm.client import Response
                document=json.loads(response.text)
                for slot,part in view['parts'].items():
                    if part['kind']=='request' and part.get('purpose')!='business_obligation':
                        document['decisions'][slot]={'disposition':'gap','reason':'原问要求的amount合计尚未执行。'}
                return Response(text=json.dumps(document,ensure_ascii=False))
            return response
    review = OriginalM05Review(texts=['本轮只覆盖当前快照；amount 单位未知。'],proposals=obligations, authorization_permissions='all')
    review.authorization_permissions = 'all'
    with app.test_client() as http:
        ticket = _upload(http, 'M01-sales')
        author.tickets = {'M01-sales': ticket}
        events, loop = _run(http, manager, sid, M05_PROMPT, author, review, [ticket])
        _, _, answer = _answer(http, manager, sid, events)
        state = loop.context.analysis_state
        root = _current_root(state, _last_request_id(loop))
        # The suffix quote binds the established order-summary duties.
        assert set(root['source_data_identities']) == {'M01-sales'}
        measurements=[row['delivery']['scope'] for row in root['request_obligations']]
        assert {(m['quantity'],tuple(m.get('metrics',[]))) for m in measurements}==({('rows',())} if omission=='execution' else {('rows',()),('sum',('amount',))})
        receipt, = _turn_receipts(state, root['id'], 'describe_dataset')
        assert receipt['arguments']['sum_columns'] == columns
        assert _turn_receipts(state, root['id'], 'start_analysis')
        products = [c['value'] for c in answer['source_snapshot']['claims']
                    if c['id'] in published_refs(answer, 'claim')]
        outcome, = answer['requirement_outcomes']
        assert len(review.wire) == 1
        if omission == 'execution':
            assert set(products) == {12}
            assert outcome['status'] == 'partial'
            assert 'amount' in answer['body'] and '合计' in answer['body']
        else:
            assert set(products) == {12, 120}
            assert outcome['status'] == 'answered'


def test_same_batch_registration_of_a_does_not_read_out_of_scope_b(tmp_path):
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data
    from data_agent.tools.registry import registry
    app, manager = _app(_author([], authorization_permissions='all'), RemainingReview(authorization_permissions='all'))
    sid = 'unified_out_of_scope_b_' + tmp_path.name
    with app.test_client() as http:
        old = _upload(http, 'M03-source-1')
        seed_author = _author([], content=[{'purpose': 'knowledge', 'text': '附件已收到并保持备用；本轮不执行分析。'}], authorization_permissions='all')
        seed_review = RemainingReview(texts=['附件已收到并保持备用；本轮不执行分析。'], authorization_permissions='all')
        seed_review.authorization_permissions = 'none'
        seeded=manager.get_or_create(session_id=sid)
        persist_original_data(seeded,'M03-source-1',pd.read_csv(io.BytesIO(sealed_file('M03-source-1.csv'))))
        events, loop = _run(http, manager, sid, '这个文件只是备用，先不分析，直接确认收到。',
                            seed_author, seed_review, [old])
        _answer(http, manager, sid, events)
        assert 'M03-source-1' in loop.context.workspace._publication_source_identities()

        actions = [('start_analysis', {'datasets': ['M01-sales'], 'obligations': M05_OBLIGATIONS}),
                   ('preview_data', {'name': 'M03-source-1', 'n': 5})]
        author = _author(actions, authorization_permissions='all')
        review = RemainingReview(authorization_permissions='all')
        review.authorization_permissions = 'all'
        ticket = _upload(http, 'M01-sales')
        review.authorization_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':sorted({registry.get(name).execution_domain for name in ('load_data','start_analysis','preview_data')}),'fields':None,'row_scope':None,'allow_derived':True} for _source_name in ['M01-sales']],
        'operations':sorted({registry.get(name).execution_domain for name in ('load_data','start_analysis','preview_data')}),
        'parameter_limits':[],
        'files':[{'path':'upload:'+ticket['upload_id'],'sha256':'sha256:'+ticket['sha256'].removeprefix('sha256:')}],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
        review.expected_result_available=False
        from tests.support.publication_runtime import review_proposal_shape
        from data_agent.agent.publication.contracts import encode
        review.review_proposals.update(encode(review_proposal_shape(p)) for p in M05_OBLIGATIONS)
        author.tickets = {'M01-sales': ticket}
        events, loop = _run(http, manager, sid, M05_PROMPT, author, review, [ticket])
        # The rejected preview leaves this turn's formal answer with named gaps.
        _, _, answer = _answer(http, manager, sid, events)
        assert all(row['status']!='answered' for row in answer['requirement_outcomes'])
        state = loop.context.analysis_state
        root = _current_root(state, _last_request_id(loop))
        # A's legal registration is preserved and executed.
        assert set(root['source_data_identities']) == {'M01-sales'}
        assert 'business_request' in root
        # B's presence in the workspace does not qualify it for a C14 slot
        # or dispatch in A's bound request.
        assert len(review.authorization_requests)==1
        assert _turn_receipts(state, root['id'], 'preview_data') == []
        reads_of_b = [r for r in state.tool_receipts if r['request_requirement_id'] == root['id']
                      and 'M03-source-1' in json.dumps(r.get('data_identities', {}))]
        assert reads_of_b == []



@pytest.mark.parametrize('ask_first', [False, True], ids=['independent-first', 'question-first'])
def test_confirmation_batch_does_not_admit_known_wrong_source(tmp_path, isolated_storage, ask_first):
    from data_agent.llm.client import Response, ToolCall

    comparison = ('compare_periods', {'name': 'M01-sales', 'date_col': 'date', 'metrics': ['amount'],
        'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'})
    wrong = ('preview_data', {'name': 'M03-source-1', 'n': 2})
    question = ('ask_user_question', {'question': '活动成本口径是否计入渠道成本？',
        'options': [{'label': '仅活动成本', 'value': 'campaign'}, {'label': '含渠道成本', 'value': 'channel'}]})
    batch = [question, wrong, comparison] if ask_first else [comparison, wrong, question]

    class Author(ReceiptAuthor):
        sent = False

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system and not self.actions and not self.sent:
                offered = {tool.get('function', tool)['name'] for tool in tools}
                missing = [name for name, _ in batch if name not in offered]
                if missing:
                    return Response(tool_calls=[ToolCall('discover_' + missing[0], 'tool_search',
                                                         {'keyword': missing[0]})])
                self.sent = True
                return Response(tool_calls=[ToolCall(f'admission_{i}', name, args)
                                            for i, (name, args) in enumerate(batch)])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    app, manager = _app(_author([], authorization_permissions='all'), RemainingReview(authorization_permissions='all'))
    sid = 'unified_confirm_batch_' + tmp_path.name
    with app.test_client() as http:
        standby = _upload(http, 'M03-source-1')
        seed = _author([], content=[{'purpose': 'knowledge', 'text': '附件已收到，保持备用。'}], authorization_permissions='all')
        seed.tickets = {'M03-source-1': standby}
        events, _ = _run(http, manager, sid, '这个文件只作备用，先不要分析。', seed, RemainingReview(texts=['附件已收到，保持备用。'], authorization_permissions='all'), [standby])
        _answer(http, manager, sid, events)
        ticket = _upload(http, 'M01-sales')
        author = Author([('start_analysis', {'datasets': ['M01-sales']})],
                        lambda row: row.get('target', {}).get('tool') == 'compare_periods', authorization_permissions='all')
        author.tickets = {'M01-sales': ticket}
        review = RemainingReview(authorization_permissions='all')
        review.authorization_permissions = 'all'
        review.authorization_source_refs=['M01-sales']
        prompt = ('请计算 M01-sales.csv 的记录数。另对比该表 9 月 1 日和 9 月 2 日的 amount；'
                  '活动成本是否计入渠道成本，请向我确认。\n分析文件: M01-sales.csv')
        events, loop = _run(http, manager, sid, prompt, author, review, [ticket])
    assert author.sent
    root = _current_root(loop.context.analysis_state, _last_request_id(loop))
    assert set(root['source_data_identities']) == {'M01-sales'}
    assert _turn_receipts(loop.context.analysis_state, root['id'], 'preview_data') == []
    (tmp_path / 'confirmation-batch-http.json').write_text(json.dumps({
        'prompt': prompt, 'events': events, 'requests': review.authorization_requests,
    }, ensure_ascii=False), encoding='utf-8')
    c14, = review.authorization_requests
    actions = list(c14['proposed_actions'].values())
    assert any(a['name'] == 'compare_periods' and a['action']['arguments']['name'] == 'M01-sales' for a in actions)
    assert not any(action['name'] == 'preview_data' for action in actions)
    assert _turn_receipts(loop.context.analysis_state, root['id'], 'compare_periods')


@pytest.mark.parametrize('allow_preview',[False,True])
def test_failed_optional_registration_cannot_replace_current_preview_permission(tmp_path,allow_preview):
    app, manager = _app(_author([], authorization_permissions='all'), RemainingReview(authorization_permissions='all'))
    sid = 'unified_failed_registration_' + tmp_path.name
    with app.test_client() as http:
        ticket = _upload(http, 'M01-sales')
        first = _author([('start_analysis', {'datasets': ['M01-sales'], 'obligations': M05_OBLIGATIONS}),
                         ('describe_dataset', {'name': 'M01-sales', 'record_count': True, 'sum_columns': ['amount']})],
                        lambda row: row.get('target', {}).get('statistic') in {'rows', 'sum'},
                        [{'purpose': 'interpretation', 'text': '首答完成。'}], authorization_permissions='all')
        first_review = RemainingReview(texts=['首答完成。'],proposals=M05_OBLIGATIONS, authorization_permissions='all')
        first_review.authorization_permissions = 'all'
        first.tickets = {'M01-sales': ticket}
        events, loop = _run(http, manager, sid, M05_PROMPT, first, first_review, [ticket])
        _,first_saved,first_answer=_answer(http, manager, sid, events)
        original_identity=loop.context.workspace._publication_data_identity('M01-sales')

        # This turn reuses the same dataset name without a new upload; the
        # workspace keeps the old object. The registration fails on a quote
        # that is not this turn's original question.
        actions = [('start_analysis', {'datasets': ['M01-sales'],
                                       'obligations': [{'kind':'measurement','source_ref':'src_foreign_original',
                                                        'scope':{'datasets':['M01-sales'],'metrics':['amount'],'quantity':'sum'}}]}),
                   ('preview_data', {'name': 'M01-sales', 'n': 5})]
        text='义务引文不属于本轮原问。'
        author = _author(actions, content=[{'purpose': 'limitation','text':text}], authorization_permissions='all')
        review = RemainingReview(texts=[text], authorization_permissions='all')
        review.expected_result_available=False
        review.authorization_permissions = 'all' if allow_preview else ('start_analysis',)
        events, loop = _run(http, manager, sid, '请继续核对 M01-sales 的记录数与 amount 总额。', author, review)
        _, _, _ = _answer(http, manager, sid, events)
        state = loop.context.analysis_state
        root = _current_root(state, _last_request_id(loop))
        assert len(review.authorization_requests)==1
        previews=_turn_receipts(state, root['id'], 'preview_data')
        assert len(previews)==int(allow_preview)
        assert not _turn_receipts(state,root['id'],'start_analysis')
        assert _turn_receipts(state, root['id'], 'describe_dataset') == []
        issues = [row for kind, row in events if kind == 'tool_issue']
        assert sum(row.get('code') == 'business_obligation_origin' for row in issues) == 1
        assert sum(row.get('code')=='execution_not_authorized' for row in issues)==int(not allow_preview)
        assert len(issues)==(1 if allow_preview else 2)
        assert loop.context.workspace._receipt_identity_matches('M01-sales',original_identity)
        from data_agent.agent.publication.accepted_answers import read_answer
        assert read_answer(sid,first_saved['answer_ref'])==first_answer
        if allow_preview:
            from data_agent.agent.context import use_agent_context
            from data_agent.agent.publication.facts import load_execution_binding
            with use_agent_context(loop.context):
                binding=load_execution_binding(loop.context,previews[0])
            assert binding['input_data_identities']=={'M01-sales':original_identity}


M02_PROMPT = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M02']['prompts'][0]
M04_PROMPT = json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M04']['prompts'][0]
# The exact obligation lists C14 #0006/#0014 approved in the sealed batch.
SEALED_M02_OBLIGATIONS = [
    {'dataset': 'M02-retention', 'source_text': '请计算并解释 D1 至 D7 留存',
     'scope': {'datasets': ['M02-retention'], 'metrics': ['D1', 'D2', 'D3', 'D4', 'D5', 'D6', 'D7'],
               'quantity': 'value'}},
    {'dataset': 'M02-retention',
     'source_text': '并判断当前证据对 D30 能支持到什么程度。D30 可以保持未知；如果使用 curve fitting 外推，只能作为拟合情景，必须逐一命名模型族、报告拟合度 R²、明确说明未做留出验证/回测/外部验证，并展示不同模型的敏感性，不得写成已经验证的预测。',
     'scope': {'datasets': ['M02-retention'], 'metrics': ['D30'], 'quantity': 'value',
               'parameters': {'scenario_points': [30]}}},
]
SEALED_M04_OBLIGATIONS = [
    {'dataset': 'M04-hyp-v1', 'source_text': '请基于当前 v1 数据提出并检验至少两种竞争性假设',
     'scope': {'datasets': ['M04-hyp-v1'], 'metrics': ['amount'], 'quantity': 'value'}},
    {'dataset': 'M04-hyp-v1', 'source_text': '使用真实工具记录支持证据、反证、冲突和仍未解决之处',
     'scope': {'datasets': ['M04-hyp-v1'], 'metrics': ['amount'], 'quantity': 'value'}},
    {'dataset': 'M04-hyp-v1', 'source_text': '只做描述性判断，不写成因果结论',
     'scope': {'datasets': ['M04-hyp-v1'], 'metrics': ['amount'], 'quantity': 'value'}},
]


def _registration_witness(tmp_path, sid_prefix, fixture, prompt, obligations, *, authorization_permissions='none'):
    app, manager = _app(_author([], authorization_permissions=authorization_permissions), RemainingReview(authorization_permissions=authorization_permissions))
    sid = sid_prefix + tmp_path.name
    actions = [('start_analysis', {'datasets': [fixture], 'obligations': obligations})]
    author = _author(actions, content=[{'purpose': 'knowledge',
                                        'text': '本轮已登记业务；正式计算另经独立许可。'}], authorization_permissions=authorization_permissions)
    review = RemainingReview(texts=['本轮已登记业务；正式计算另经独立许可。'],proposals=obligations, authorization_permissions=authorization_permissions)
    review.expected_result_available=False
    review.authorization_permissions = authorization_permissions
    with app.test_client() as http:
        ticket = _upload(http, fixture)
        author.tickets = {fixture: ticket}
        events, loop = _run(http, manager, sid, prompt, author, review, [ticket])
        _answer(http, manager, sid, events)
        state = loop.context.analysis_state
        root = _current_root(state, _last_request_id(loop))
        assert set(root['source_data_identities']) == {fixture}
        assert 'business_request' in root
        assert _turn_receipts(state, root['id'], 'start_analysis')


def test_sealed_m02_unnamed_operand_clauses_register_the_sole_upload(tmp_path):
    _registration_witness(tmp_path, 'unified_m02_', 'M02-retention', M02_PROMPT,
        curve_registration(['M02-retention'],M02_PROMPT)[1]['obligations'], authorization_permissions='all')


@pytest.mark.parametrize('mode', ['split', 'preview-first', 'batch', 'bounded', 'wrong-bytes'])
def test_m02_preview_does_not_spend_the_only_fit_permission(tmp_path, isolated_storage, mode):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    from tests.test_n2_publication_simplification import curve

    name = 'M02-retention'
    preview = ('preview_data', {'name': name, 'n': 3})
    start = ('start_analysis', {'datasets': [name]})
    fit = ('curve_fitting', {'name': name, 'x_col': 'day', 'y_col': 'retention',
                             'scenario_points': [30], 'value_scale': 'unknown'})
    actions = [preview, start, fit] if mode == 'preview-first' else [start, preview, fit]
    if mode == 'bounded':
        actions = [start, ('preview_data', {'name': name + '__raw', 'n': 3}), preview,
                   ('preview_data', {'name': name, 'n': 4}), preview, fit]
    author = ReceiptAuthor(actions, curve, [{'purpose': 'limitation',
        'text': '样本内拟合仅是情景，未来真实留存、原始尺度和单位未知。'}], authorization_permissions='all')
    author.batch_actions = mode == 'batch'
    class PreviewReview(RemainingReview):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kwargs.get('tools')):
                call,=response.tool_calls
                call.arguments['business_scope']['parameter_limits']=[{'tool':'preview_data','parameter':'n','maximum':3}]
                call.raw_arguments=json.dumps(call.arguments,ensure_ascii=False)
            return response
    reviewer = PreviewReview(texts=['样本内拟合仅是情景，未来真实留存、原始尺度和单位未知。'], authorization_permissions='all')
    reviewer.authorization_permissions=('load_data','start_analysis','curve_fitting') if mode=='wrong-bytes' else ('load_data','start_analysis','preview_data','curve_fitting')
    reviewer.authorization_source_refs=('M02-retention',)
    app, manager = _app(author, reviewer)
    sid = 'm02_preview'
    with app.test_client() as http:
        if mode == 'wrong-bytes':
            raw = sealed_file(name + '.csv').replace(b'0.55', b'0.56')
            response = http.post('/api/upload', data={'file': (io.BytesIO(raw), name + '.csv')},
                                 content_type='multipart/form-data')
            assert response.status_code == 200
            ticket = response.get_json()
        else:
            ticket = _upload(http, name)
        author.tickets={name:ticket}
        events, loop = _run(http, manager, sid, M02_PROMPT, author, reviewer, [ticket])
        _, _, answer = _answer(http, manager, sid, events)
    only_c14, = reviewer.authorization_requests
    slot,=only_c14['proposed_actions'].values()
    assert slot['name']=='load_data'
    assert slot['action']['arguments']=={'source':'upload:'+ticket['upload_id'],'name':name,'fmt':'','context':''}
    offered_ticket,=[row for row in only_c14['current_uploads']['uploads'] if row['upload_id']==ticket['upload_id']]
    assert offered_ticket['sha256']==ticket['sha256'] and offered_ticket['filename']==name+'.csv'
    state = loop.context.analysis_state
    root = _current_root(state, _last_request_id(loop))
    assert len(_turn_receipts(state, root['id'], 'curve_fitting')) == 1
    previews = _turn_receipts(state, root['id'], 'preview_data')
    assert len(previews) == (0 if mode == 'wrong-bytes' else 1)
    if previews:
        receipt, = previews
        with use_agent_context(loop.context):
            _, _, result, _ = load_receipt_result(session_id=sid, receipt_id=receipt['id'])
        assert 'exploration_only' not in receipt and result['columns']==['day','retention']
        assert receipt['execution_authorization_ref']==root['execution_authorization']['request_ref']
        assert len(result['data'])==result['observation']['requested_rows']==result['observation']['returned_rows']==3
        assert result['observation']['preview_limit']==50
        assert list(state.tool_receipts).index(receipt) < next(
            i for i, r in enumerate(state.tool_receipts) if r['tool_name'] == 'curve_fitting')
    assert all(value in answer['body'] for value in ('0.42', '0.31', '0.24', '0.18', '0.13', '0.1'))


def test_sealed_m04_version_clause_fragments_register_v1(tmp_path):
    _registration_witness(tmp_path, 'unified_m04_', 'M04-hyp-v1', M04_PROMPT,
        hypothesis_registration(['M04-hyp-v1'],M04_PROMPT)[1]['obligations'], authorization_permissions='all')
