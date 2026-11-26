from data_agent.llm.client import ToolCall
"""Same-question compute-and-export: the report must carry the computed total.

The original wording asks for one measurement and one export in the same
request. The export directive is a separate action, never a range limit on the
measurement, so the saved report keeps the actual total.
"""
from tests.support.publication_runtime import declare_review_original
import pytest
import re

from tests.test_native_business_contracts import seed, run
from tests.test_trusted_publication_semantics import engine  # noqa: F401

QUESTION = '报告orders的amount原合计，并导出本次已保存报告。'


def test_same_question_total_is_not_narrowed_by_the_export_clause(engine):
    loop, cfg = engine
    seed(loop)
    model, result = run(loop, QUESTION, [
        ('start_analysis', {'datasets':['orders'],'obligations':[{'kind':'measurement',
            'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}]}),
        ('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}),
        ('export_conversation', {'title': 'orders 原合计', 'format': 'markdown',
                                 'include_charts': False, 'reply_target': 'current_answer'}),
    ], partial=True)
    assert '180' in str(getattr(result, 'content', '')), getattr(result, 'content', '')
    from data_agent.agent.publication.accepted_answers import read_answer
    reference = loop.context.analysis_state.accepted_answers[-1]
    answer = read_answer(loop.session_id, reference)
    assert '180' in answer['body'], answer['body']
    # The export directive never becomes a measurement range limit.
    obligations=[origin['delivery'] for root in loop.context.analysis_state.answer_requirements
        for origin in root.get('request_obligations',())]
    assert any(delivery['scope']=={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'} for delivery in obligations)
    assert all(not delivery['scope'].get('parameters') for delivery in obligations)
    assert model is not None and cfg is not None


@pytest.mark.parametrize('fmt', ['markdown', 'html'])
@pytest.mark.parametrize('position', ['before', 'after'])
def test_export_span_preserves_date_limit_and_downloads_the_saved_ten(engine, fmt, position):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop, cfg = engine
    seed(loop)
    limit = '只统计 2026-09-01 当天的记录'
    export = '并导出本次已保存报告'
    question = '报告orders的amount原合计，' + ('，'.join([limit, export] if position == 'before' else [export, limit])) + '。'
    actions = [
        ('start_analysis', {'datasets':['orders'],'obligations':[{'kind':'measurement','scope':{
            'datasets':['orders'],'metrics':['amount'],'quantity':'sum','parameters':{
                'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'day'}}}}]}),
        ('transform_data', {'name': 'orders', 'operation': 'filter',
            'condition': "day >= '2026-09-01' and day <= '2026-09-01'", 'save_as': 'day_one'}),
        ('describe_dataset', {'name': 'day_one', 'record_count': False, 'sum_columns': ['amount']}),
        ('export_conversation', {'title': '当天合计', 'format': fmt, 'include_charts': False,
                                 'reply_target': 'current_answer'}),
    ]
    from tests.test_native_business_contracts import PublicModel
    author = PublicModel(actions, batch_actions=True)
    author.content = question
    author.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop,original=question)
    result = loop.run_turn_structured(question)
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    from tests.support.publication_runtime import published_refs
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    sums = [c for c in shown if c.get('target', {}).get('statistic') == 'sum']
    assert sums and {c['value'] for c in sums} == {10}, (result, answer)
    assert not any(c['value'] == 180 for c in sums)
    effects = [effect for r in state.tool_receipts if r['tool_name'] == 'export_conversation'
               if (effect := resolve_operation_effect(session_id=loop.session_id, receipt_id=r['id']))]
    effect, = effects
    assert effect['details']['source_reply']['answer_ref'] == state.accepted_answers[-1]
    raw = (cfg.sessions_resolved.parent / effect['object']['name']).read_text('utf-8')
    assert re.search(r'(?<!\w)10(?!\w)', raw)
    assert not re.search(r'(?<!\w)180(?:\.0)?(?!\w)', raw)


@pytest.mark.parametrize('suffix', [
    '并导出本次已保存报告，只统计 2026-09-01 当天的记录',
    '不要导出，只统计 2026-09-01 当天的记录',
    '并导出本次已保存报告，只统计 2026-09-01 当天的记录，只保留已支付记录',
    '并导出本次已保存报告，另计算cost合计',
])
def test_unbound_action_or_additional_limits_never_erase_the_suffix(engine,suffix):
    loop,_=engine
    original='报告orders的amount原合计，'+suffix
    seed(loop)
    model,result=run(loop,original,[('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],
        authorized_sources=[],partial=True)
    assert model.authorization_requests[0]['current_request']['text']==original
    assert len(model.audit_requests)==1 and any(original in part['text']
        for part in model.audit_requests[0]['parts'].values() if part['kind']=='request')
    assert not any(row['tool_name']=='describe_dataset' for row in loop.context.analysis_state.tool_receipts)


def test_explanation_does_not_discard_later_scope_or_another_measurement(engine):
    loop,_=engine
    original='报告orders的amount原合计，说明单位未知，只统计 2026-09-01 当天的记录。'
    seed(loop)
    model,result=run(loop,original,[('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],
        authorized_source_limits={'orders':{'row_scope':{'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'day'}}}},partial=True)
    assert model.authorization_requests[0]['current_request']['text']==original
    assert not any(row['tool_name']=='describe_dataset' for row in loop.context.analysis_state.tool_receipts)
    assert len(model.audit_requests)==1 and any(original in part['text']
        for part in model.audit_requests[0]['parts'].values() if part['kind']=='request')


def test_complete_trailing_explanation_preserves_plain_measurement(engine):
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10,20],'和平金额':[40,50]}))
    originals=['记录数并说明解释和限制','amount原合计，并说明仍未核验的口径','报告orders的和平金额合计']
    expected=[('rows',None,2),('sum','amount',30),('sum','和平金额',90)]
    for original,(statistic,metric,value) in zip(originals,expected):
        model,result=run(loop,original,[('describe_dataset',{'name':'orders','record_count':statistic=='rows',
            'sum_columns':[metric] if metric else []})])
        answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        visible=published_refs(answer,'claim')
        assert any(c['id'] in visible and c['value']==value and c['target'].get('statistic')==statistic
            and c['target'].get('metric')==metric for c in answer['source_snapshot']['claims'])
        assert len(model.authorization_requests)==1


@pytest.mark.parametrize('operand,quantities', [
    ('记录数', ['rows']),
    ('amount合计和记录数', ['sum', 'rows']),
    ('amount合计及记录数', ['sum', 'rows']),
])
def test_explanation_conjunction_is_not_a_new_calculation(engine,operand, quantities):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    loop,_=engine;seed(loop)
    original='报告orders的'+operand+'并说明解释和限制'
    model,result=run(loop,original,[('describe_dataset',{'name':'orders','record_count':'rows' in quantities,
        'sum_columns':['amount'] if 'sum' in quantities else []})])
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(receipts)==1 and len(model.authorization_requests)==1
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    refs=published_refs(answer,'claim')
    actual={c['target']['statistic']:c['value'] for c in answer['source_snapshot']['claims']
        if c['id'] in refs and c['target'].get('statistic') in {'rows','sum'}}
    assert actual=={key:value for key,value in [('rows',12),('sum',180)] if key in quantities}


def test_joint_measurement_with_explanation_keeps_the_real_local_first_answer(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    loop, _ = engine
    seed(loop)
    model, _ = run(loop, '报告orders的amount合计和记录数并说明解释和限制', [
        ('start_analysis', {'datasets': ['orders']}),
        ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}),
    ])
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'sum'} == {180}
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'rows'} == {12}
    assert len(model.authorization_requests)==len(model.audit_requests)==1
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])


@pytest.mark.parametrize('quotes', [('`', '`'), ('“', '”'), ('"', '"')])
def test_quoted_measurement_field_cannot_authorize_its_parts(engine, quotes):
    import pandas as pd
    loop, _ = engine
    frame = pd.DataFrame({'A': [1., 2.], 'B': [3., 4.], 'A合计和B': [5., 6.]})
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,'orders',frame)
    quote = '报告orders的' + quotes[0] + 'A合计和B' + quotes[1] + '合计'
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.tools.registry import registry
    domain=registry.get('describe_dataset').execution_domain
    scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':[domain],'fields':['A合计和B'],'row_scope':None,'allow_derived':False} for _source_name in ['orders']],
        'operations':[domain],
        'parameter_limits':[],
        'method_limits':[{'operation':domain,'methods':['describe_dataset']}],
        'files':[],
        'answer_refs':[],
        'output_limits':[]}
    native_operation_request(loop,quote,['describe_dataset'])
    authorize_existing_request(loop,proposed=[ToolCall('quoted_column','describe_dataset',{'name':'orders','record_count':False,'sum_columns':[frame.columns[0]]})],permitted=('describe_dataset',),business_scope=scope)
    for column in frame.columns:
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',
            {'name':'orders','record_count':False,'sum_columns':[column]})
        assert bool(rid)==(column=='A合计和B'),result
        if column=='A合计和B':assert next(r for r in result['field_statistics'] if r['name']==column)['stats']['sum']==11
        else:assert result['error_type']=='execution_not_authorized'
    expanded=quote+'和'+quotes[0]+'A'+quotes[1]+'合计'
    native_operation_request(loop,expanded,['describe_dataset'])
    scope['sources'][0]['fields']=['A合计和B','A']
    authorize_existing_request(loop,proposed=[ToolCall('literal_column','describe_dataset',{'name':'orders','record_count':False,'sum_columns':['A']})],permitted=('describe_dataset',),business_scope=scope)
    for column in ['A','B']:
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',
            {'name':'orders','record_count':False,'sum_columns':[column]})
        assert bool(rid)==(column=='A'),result
    unclosed='报告orders的'+quotes[0]+'A合计和B合计'
    native_operation_request(loop,unclosed,['describe_dataset'])
    from data_agent.llm.client import ToolCall
    args={'name':'orders','record_count':False,'sum_columns':['A']}
    author=authorize_existing_request(loop,permitted='none',proposed=[ToolCall('opaque_original','describe_dataset',args)])
    denied,error=native_tool_receipt(loop,'registry','describe_dataset',args)
    assert not denied and error['error_type']=='execution_not_authorized'
    assert author.requests[0]['current_request']['text']==unclosed


@pytest.mark.parametrize('quotes', [('`', '`'), ('“', '”'), ('"', '"')])
def test_quoted_measurement_keeps_the_real_column_in_the_saved_answer(engine, tmp_path, quotes):
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    from tests.support.slice3_publication import _joint_http_answer
    question = '加载附件将其命名为orders；报告orders的' + quotes[0] + 'A合计和B' + quotes[1] + '合计。'
    model = _NativeProductModel(question, 'orders', 'describe_dataset',
        {'name': 'orders', 'record_count': False, 'sum_columns': ['A合计和B']}, [])
    loop, answer = _joint_http_answer(engine, tmp_path, model, ['orders'],
        [pd.DataFrame({'A': [1., 2.], 'B': [3., 4.], 'A合计和B': [5., 6.]})], 'literal_column')
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    sums = [c for c in shown if c['target'].get('statistic') == 'sum']
    assert [(c['target']['metric'], c['value']) for c in sums] == [('A合计和B', 11)]
    assert len(model.audit_requests) == 1 and not model.authorization_requests


@pytest.mark.parametrize('suffix', [
    '，只统计2026-09-01',
    '，只统计2026-09-01，只保留已支付记录',
    '只统计2026-09-01',
])
def test_joint_measurement_limit_never_grants_an_unbounded_sibling(engine, suffix):
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    loop,_=engine;seed(loop)
    original='报告orders的amount合计和记录数'+suffix
    identity=loop.context.workspace._publication_data_identity('orders')
    native_operation_request(loop,original,['describe_dataset'])
    args={'name':'orders','record_count':True,'sum_columns':['amount']}
    # The paid-status predicate has no closed current-source witness in this
    # fixture; it confers no permission rather than becoming a guessed day.
    author=authorize_existing_request(loop,permitted='none' if '已支付' in suffix else ('describe_dataset',),
        proposed=[ToolCall('bounded_original','describe_dataset',args)],
        source_limits={'orders':{'row_scope':{'start_date':'2026-09-01','end_date':'2026-09-01',
            'filters':{'date_column':'day'}}}} if '已支付' not in suffix else None)
    before=list(loop.context.analysis_state.tool_receipts)
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',args)
    assert not rid and result['error_type']=='execution_not_authorized',result
    assert loop.context.analysis_state.tool_receipts==before
    assert loop.context.workspace._publication_data_identity('orders')==identity
    assert author.requests[0]['current_request']['text']==original


@pytest.mark.parametrize('filtered', [False, True])
@pytest.mark.parametrize('fmt', ['markdown', 'html'])
def test_joint_day_measurements_use_one_real_scope_for_save_and_export(engine, tmp_path, filtered, fmt):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.support.publication_runtime import published_refs
    from tests.test_native_business_contracts import PublicModel
    loop, cfg = engine
    seed(loop)
    export = '并导出本次已保存报告'
    question = '报告orders的amount合计和记录数，只统计2026-09-01，' + export + '。'
    actions = [('start_analysis', {'datasets': ['orders']})]
    if filtered:
        actions.append(('transform_data', {'name': 'orders', 'operation': 'filter',
            'condition': "day >= '2026-09-01' and day <= '2026-09-01'", 'save_as': 'day_one'}))
    actions.extend([
        ('describe_dataset', {'name': 'day_one' if filtered else 'orders',
                              'record_count': True, 'sum_columns': ['amount']}),
        ('export_conversation', {'title': '当天合计与记录数', 'format': fmt,
                                 'include_charts': False, 'reply_target': 'current_answer'}),
    ])
    window={'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'day'}}
    actions[0][1]['obligations']=[
        {'kind':'measurement','scope':{'datasets':['orders'],'quantity':quantity,
            **({'metrics':['amount']} if quantity=='sum' else {}),'parameters':window}}
        for quantity in ('sum','rows')]+[{'kind':'operation','action_index':len(actions)-1}]
    model = PublicModel(actions, batch_actions=True)
    model.content = question
    model.authorization_source_limits={'orders':{'row_scope':window}}
    model.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original=question)
    result = loop.run_turn_structured(question)
    state = loop.context.analysis_state
    answers = [read_answer(loop.session_id, ref) for ref in state.accepted_answers]
    (tmp_path/'joint-day-scope.json').write_text(json.dumps(dict(
        question=question,filtered=filtered,answers=answers,calls=model.calls,
        receipts=state.tool_receipts,result=result.content,Provider=0),ensure_ascii=False),encoding='utf-8')
    if not filtered:
        assert not any(r['tool_name'] == 'describe_dataset' for r in state.tool_receipts)
        assert not any(c['value'] == 180 for aa in answers for c in aa['source_snapshot']['claims'])
        return
    answer, = answers
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'sum'} == {10}
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'rows'} == {1}
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
    effect, = [effect for r in state.tool_receipts if r['tool_name'] == 'export_conversation'
        if (effect := resolve_operation_effect(session_id=loop.session_id, receipt_id=r['id']))]
    assert effect['details']['source_reply']['answer_ref'] == state.accepted_answers[-1]
    raw = (cfg.sessions_resolved.parent/effect['object']['name']).read_text(encoding='utf-8')
    assert re.search(r'(?<!\w)10(?!\w)', raw) and not re.search(r'(?<!\w)180(?:\.0)?(?!\w)', raw)


@pytest.mark.parametrize('recovery',['shell_B','part_repair','title_reject'])
def test_original_total_and_report_title_share_the_once_review_through_recovery(engine,recovery):
    import json
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.support.publication_runtime import _NativeProductModel,is_publication_review,public_product_slots
    from tests.support.execution_authorization import is_authorization_request
    from tests.support.native_publication_cases import _operation_spec
    loop,cfg=engine;seed(loop)
    args={'title':'Original total report','format':'html','include_charts':False,'reply_target':'current_answer'}
    declaration={'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}
    export=_operation_spec('export_conversation',args)
    method='Keep the exact original total and the truthful export state.'
    class Author(_NativeProductModel):
        def __init__(self):
            super().__init__(QUESTION,'orders','export_conversation',args,[declaration,export],
                [('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],
                review_original=QUESTION,expected_result_available=False)
            self.review_texts={method};self.terminals=0
        def review_live(self,view):
            title,=[part for part in view['parts'].values() if part.get('purpose')=='report_title']
            assert title['text']==args['title']
            response=super().review_live(view);document=json.loads(response.text)
            if recovery=='title_reject':
                for slot,part in view['parts'].items():
                    if part.get('purpose')=='report_title':document['decisions'][slot]={'disposition':'gap','reason':'Independent rejected-title fixture.'}
            return Response(text=encode(document))
        def chat(self,messages,system='',**kwargs):
            if is_authorization_request(kwargs.get('tools')) or is_publication_review(system) or self.actions:
                return super().chat(messages,system=system,**kwargs)
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            selected=public_product_slots(view,[{'kind':'claim','statistic':'sum','metric':'amount'}])
            assert len(selected)==1
            self.terminals+=1
            if self.terminals==1 and recovery!='title_reject':
                if recovery=='shell_B':return Response(text='{"schema":"forged","schema":"duplicate"}')
                return Response(tool_calls=[ToolCall('bad_report_fragment','submit_answer',{
                    'products':selected,'content':[{'purpose':'interpretation','runs':[{'ref':'foreign_quantity'}]}]})])
            content={'purpose':'interpretation','text':method}
            if recovery=='part_repair':
                tool=next(row.get('function',row) for row in kwargs['tools'] if row.get('function',row)['name']=='submit_answer')
                payload={'repair_of':tool['parameters']['properties']['repair_of']['const'],
                    'replacements':[{'part_id':'content:0','content':content}]}
            else:payload={'products':selected,'content':[content]}
            return Response(tool_calls=[ToolCall('recover_original_report','submit_answer',payload)])
    author=Author();loop.client=loop.auxiliary_llm_client=author
    events=list(loop.stream_turn(QUESTION))
    assert not [row for row in events if row['type'] in {'error','suspended'}],events
    assert author.terminals==(1 if recovery=='title_reject' else 2)
    assert len(author.authorization_requests)==len(author.audit_requests)==1
    assert sum(row['tool_name']=='describe_dataset' for row in loop.context.analysis_state.tool_receipts)==1
    reference=loop.context.analysis_state.accepted_answers[-1]
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference)
    assert re.search(r'(?<!\w)180(?:\.0)?(?!\w)',answer['body']) and method in answer['body']
    title,=[row for row in answer['render_trace'] if row.get('purpose')=='report_title']
    assert (title['disposition']=='accepted') is (recovery!='title_reject')
    effects=[effect for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='export_conversation'
        and (effect:=resolve_operation_effect(session_id=loop.session_id,receipt_id=row['id']))]
    assert len(effects)==(0 if recovery=='title_reject' else 1)
    if effects:
        content=(cfg.sessions_resolved.parent/effects[0]['object']['name']).read_text(encoding='utf-8')
        assert args['title'] in content and re.search(r'(?<!\w)180(?:\.0)?(?!\w)',content)
        assert effects[0]['details']['source_reply']['answer_ref']==reference
    else:assert loop._post_commit_export_failed and not list((cfg.sessions_resolved/loop.session_id/'reports').glob('*'))
    assert path.read_bytes()==raw
