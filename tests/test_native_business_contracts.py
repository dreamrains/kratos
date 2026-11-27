"""Approved business contracts through the same actual native call kernel."""
from tests.support.publication_runtime import published_refs
from tests.support.rendered_text import span_text
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import is_publication_review
from copy import deepcopy
from tests.test_shared_contract_normal_chains import engine as detached_engine
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel


def test_fresh_tools_have_complete_contracts_before_loading_native_adapter():
    import subprocess
    import sys
    check = subprocess.run([sys.executable, '-c', '''
import json,sys
from copy import deepcopy
from data_agent.agent.delivery_contracts import MINIMAL_PRODUCT_CONTRACTS
original=deepcopy(MINIMAL_PRODUCT_CONTRACTS)
assert 'data_agent.agent.publication.native' not in sys.modules
assert original['run_python']['kinds']==['table','measurement','series','fit','forecast','scenario']
assert original['transform_data']['kinds']==['operation','table','measurement']
from data_agent.tools import sandbox,data_transform
from data_agent.tools.registry import registry
published={name:deepcopy(registry.capability_for(name)['output_contract']) for name in ('run_python','transform_data')}
assert published['run_python']=={}
assert published['transform_data']=={'version':'native_business_product.v1',
    'adapter':'data_agent.agent.publication.native.resolve_native_products',
    'effect_adapter':'data_agent.agent.operation_effects.resolve_operation_effect',
    'kinds':['operation','measurement','table']}
from data_agent.agent.publication import native
assert MINIMAL_PRODUCT_CONTRACTS==original
assert all(registry.capability_for(name)['output_contract']==value for name,value in published.items())
print(json.dumps({'actual_tools':['run_python','transform_data'],'adapter_mutations':False}))
'''], capture_output=True, text=True, timeout=30)
    assert check.returncode==0, check.stdout+check.stderr
    assert json.loads(check.stdout)['adapter_mutations'] is False


@pytest.mark.parametrize('tool,field,args',[
    ('preview_data','n',{'name':'orders','n':1}),
    ('read_file','offset',{'path':'count-check.txt','offset':1}),
])
@pytest.mark.parametrize('invalid',[1.0,True,'1'])
def test_integer_parameters_refuse_noninteger_json_before_execution(engine,monkeypatch,tool,field,args,invalid):
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.tools.registry import registry
    loop,_=engine;seed(loop);definition=registry.get(tool)
    assert not definition.argument_errors(args)
    supplied=dict(args,**{field:invalid});original=deepcopy(supplied);invoked=[]
    actual=registry.execute
    def record(name,arguments):
        if name==tool:
            invoked.append(deepcopy(arguments))
            raise AssertionError('Invalid count reached physical tool execution.')
        return actual(name,arguments)
    monkeypatch.setattr(registry,'execute',record)
    rid,error=native_tool_receipt(loop,'automatic',tool,supplied)
    assert not invoked and not rid and error['code']=='invalid_tool_arguments'
    assert error['phase']=='admission' and error['fault_scope']=='call' and error['recoverability']=='correct_proposal'
    assert error['path']==[field] and supplied==original
    assert not any(r['tool_name']==tool for r in loop.context.analysis_state.tool_receipts)


class PublicModel(_NativeProductModel):
    def __init__(self, actions, *, partial=False, terminal_content=None, batch_actions=True, product_filters=None, authorization_permissions='none'):
        proposals=[]
        for name,arguments in actions:
            if name not in {'start_analysis','continue_analysis'}:continue
            for proposal in (arguments.get('obligations') or ()):
                if not isinstance(proposal,dict):continue
                if 'scope' in proposal:proposals.append(proposal)
                elif proposal.get('kind')=='operation' and type(proposal.get('action_index')) is int:
                    index=proposal['action_index']
                    if not 0<=index<len(actions):continue
                    from data_agent.agent.operation_contracts import operation_spec,operation_sources
                    action,args=actions[index];operation=operation_spec(action,args)
                    if operation is None:continue
                    sources=operation_sources(action,operation['arguments'])
                    proposals.append({'kind':'operation','scope':{
                        **({'datasets':sources} if sources else {}),'operation':operation}})
        super().__init__('', 'orders', actions[-1][0], actions[-1][1], [], actions[:-1],
            terminal_content=terminal_content,batch_actions=batch_actions,review_proposals=proposals,product_filters=product_filters,authorization_permissions=authorization_permissions)
        self.partial = partial
        self.constraint_verdicts={}
        from uuid import uuid4
        self.call_prefix=uuid4().hex[:12]

    def chat(self, messages, system='', tools=None, **kw):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from tests.support.execution_authorization import is_authorization_request
        if is_authorization_request(tools):
            return super().chat(messages, system, tools, **kw)
        assert self.step<20, 'Public contract test model exhausted its finite decision script.'
        response = super().chat(messages, system, tools, **kw)
        for call in response.tool_calls:call.id=self.call_prefix+'_'+call.id
        if (self.partial or self.constraint_verdicts) and is_publication_review(system):
            document = json.loads(response.text)
            review = json.loads(messages[-1]['content'])
            for slot, decision in document['decisions'].items():
                part=review['parts'][slot]
                if self.partial and part['kind']=='request':
                    decision.update(disposition='gap',reason='Original request is not fully completed by the pre-save delivery.')
                if part.get('purpose') in self.constraint_verdicts:
                    decision.update(disposition=self.constraint_verdicts[part['purpose']],reason='Independent fixture verdict for this open constraint.')
            from data_agent.llm.client import Response
            response = Response(text=json.dumps(document, ensure_ascii=False))
        return response


def run(loop, text, actions, *, partial=False, relations=None, terminal_content=None, batch_actions=True, authorized_files=(), review_originals=(),authorized_sources=None,authorized_source_limits=None,constraint_verdicts=None,execution_data=(),product_filters=None,authorization_permissions='none'):
    from data_agent.tools.registry import registry
    for name,args in actions:
        assert registry.get(name) is not None, name
        assert not registry.get(name).argument_errors(args), (name,registry.get(name).argument_errors(args))
    model = PublicModel(actions, partial=partial, terminal_content=terminal_content, batch_actions=batch_actions, product_filters=product_filters,authorization_permissions=authorization_permissions)
    # Author the actual original message; scope references never come from a tool result.
    model.content = text
    model.constraint_verdicts=deepcopy(constraint_verdicts or {})
    from data_agent.agent.publication.contracts import encode
    model.review_execution_data={encode(value) for value in execution_data}
    if authorized_sources is not None:model.authorization_source_refs=tuple(authorized_sources)
    if authorized_source_limits is not None:model.authorization_source_limits=deepcopy(authorized_source_limits)
    if authorized_files:
        import hashlib
        model.authorization_files=[{'path':str(path),'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in authorized_files]
    model.review_originals.add(text)
    model.hypothesis_relations = relations or {}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original=text)
    for original in review_originals:declare_review_original(loop,original=original)
    result = loop.run_turn_structured(text)
    return model, result


def seed(loop, datasets=('orders',)):
    from data_agent.tools.data_io import _record_trust_workflow
    from dataclasses import replace
    from tests.support.publication_inputs import read_original_frame
    # This independent input author owns these exact persisted originals.
    # Restore the prior scope before any tested proposal or C14 dispatch.
    prior=loop.context.workspace_scope
    loop._AgentLoop__context_operation('bind_dispatch',replace(prior,
        phase='execution',allowed_datasets=frozenset(datasets)))
    try:
        loop.context.workspace.save_meta(loop.session_id)
        for dataset in datasets:
            if any(c.get('dataset')==dataset for c in loop.context.analysis_state.dataset_contracts):continue
            _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state, dataset=dataset,
                df=read_original_frame(loop,dataset), applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    finally:
        loop._AgentLoop__context_operation('bind_dispatch',prior)


def register_current_hypotheses(loop, candidates):
    """Establish real prior candidates for fixtures asking about current ones.

    Registration uses an explicit authorized original request and the normal
    tool path. It supplies no measurement or supported semantic relation.
    """
    from tests.support.review_observation import observed_turn
    from data_agent.agent.hypotheses import hydrate_hypothesis_refs
    model = PublicModel([
        ('start_analysis', {'datasets': ['orders']}),
        ('propose_hypotheses', {'data': 'orders', 'candidates': deepcopy(candidates)}),
    ], batch_actions=True, authorization_permissions='all')
    model.coalesce_tools = {'start_analysis', 'propose_hypotheses'}
    model.product_filters=[]
    model.expected_result_available=False
    loop.client=loop.auxiliary_llm_client=model
    result=observed_turn(loop,'登记这些竞争假设；本轮仅登记候选，不验证成立。')
    assert 'propose_hypotheses' in model.calls,result
    sets=hydrate_hypothesis_refs(loop.context.analysis_state.hypothesis_sets)
    actual=[row for group in sets for row in group['hypotheses']]
    assert [row['claim'] for row in actual]==[c['statement'] for c in candidates]
    assert all(row['status'] not in {'supported','refuted','contested'} for row in actual)
    assert not any(r['tool_name']=='analyze_time_series' for r in loop.context.analysis_state.tool_receipts)
    return model


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('code',[
    "open('forbidden.txt').read()",'import os',
    "pd.read_csv('forbidden.txt')",
    "reader=pd.read_csv; reader('forbidden.txt')",
    "reader=pd.read_csv; reader('https://example.invalid/forbidden.csv')",
    "from pandas import read_csv as reader; reader('forbidden.txt')",
    "from numpy import load as reader; reader('forbidden.npy')",
    "reader=np.fromfile; reader('forbidden.bin')",
    "reader=pd.io.common.get_handle; reader('forbidden.txt','r')",
    "reader=pd.io.common.os; result={'value':reader.environ['PRIVATE_KEY']}",
    "writer=get_dataset('orders').to_html; writer('forbidden.html')",
    "reader=np.fromregex; reader('forbidden.txt','.*',float)",
    "pd.ExcelWriter('forbidden.xlsx')",
    "writer=pd.show_versions; writer(as_json='forbidden.json')",
    "pd.io.sql.pandasSQL_builder('sqlite:///forbidden.sqlite')",
    "np.ctypeslib.load_library('forbidden','.')",
    "result={'value':'{0.__init__.__globals__}'.format(pd.DataFrame)}",
    "template='{0.__init__.__globals__}'; result={'value':template.format(pd.DataFrame)}",
    "get_dataset('orders').query('@pd.io.common.os.environ')",
    "query=get_dataset('orders').query; query('amount > 10')",
    "get_dataset('orders').style.env.from_string('uninspected template')",
])
def test_program_proposal_rejection_preserves_original_owner_and_correction_budget(engine,monkeypatch,route,code):
    from tests.support.publication_runtime import kernel_request_frame,native_tool_receipt
    from data_agent.tools import sandbox
    loop,_=engine;seed(loop)
    spawned = []
    execute = sandbox._execute_isolated
    def observe(*args, **kwargs):
        spawned.append(True)
        return execute(*args, **kwargs)
    monkeypatch.setattr(sandbox, '_execute_isolated', observe)
    kernel_request_frame(loop,['start_analysis','run_python','describe_dataset'],'报告当前orders的amount原合计；非法程序不执行，不扩大原义务。')
    _,started=native_tool_receipt(loop,'automatic','start_analysis',{'datasets':['orders']})
    assert started['status']=='started'
    root=loop.context.analysis_state.answer_requirements[0]['id']
    rid,error=native_tool_receipt(loop,route,'run_python',{'code':code,'inputs':['orders'],'outputs':[{'key':'value','kind':'measurement'}]})
    assert not rid and error['error_type']=='sandbox_violation'
    assert (error['phase'],error['fault_scope'],error['recoverability'],error['path'])==('admission','call','correct_proposal',['code'])
    assert not any(r['tool_name']=='run_python' for r in loop.context.analysis_state.tool_receipts)
    assert not spawned, 'Rejected code must never enter the actual subprocess owner'
    rid,data=native_tool_receipt(loop,route,'describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})
    assert rid and next(c for c in data['field_statistics'] if c['name']=='amount')['stats']['sum']==180.,data
    assert len(loop.context.analysis_state.answer_requirements)==1 and loop.context.analysis_state.active_business_requirement_id==root
    if route=='automatic':
        assert loop.context.turn_state.tool_calls==3 and list(loop.context.turn_state.repeated_errors.values())==[1]
        assert any(m.get('tool_issue',{}).get('code')=='sandbox_violation' for m in loop.messages)


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
def test_python_literal_format_and_closed_query_keep_real_values_and_original_replay(engine, route):
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from data_agent.agent.publication.facts import load_receipt_result
    loop, _ = engine
    seed(loop)
    native_operation_request(loop, '读取orders并筛选amount大于10；保留真实计数和封闭数值格式化原结果。', ['run_python'])
    code = ("data=get_dataset('orders').query('amount > 10')\n"
            "result={'values':{'rows':int(len(data)),'sum':int(data['amount'].sum()),"
            "'formatted':'{:.2f}'.format(2.5),'nested':'{value:{width}.1f}'.format(value=2.5,width=4)}}")
    receipt_id, result = native_tool_receipt(loop, route, 'run_python', {
        'code': code, 'inputs': ['orders'], 'outputs': [{'key': 'values', 'kind': 'table'}]})
    assert receipt_id, result
    assert result['result_data'] == {'values': {'rows': 6, 'sum': 120, 'formatted': '2.50', 'nested': ' 2.5'}}
    assert result['dataset_reads'] == ['orders'] and result['replay']['code'] == code
    original = load_receipt_result(session_id=loop.session_id, receipt_id=receipt_id)[2]
    assert original == result and original['execution_label'] == 'exploratory_sandbox'


@pytest.mark.parametrize('batched', [False, True])
def test_joint_source_input_failure_preserves_the_independent_real_result(engine, monkeypatch, batched):
    from tests.support.publication_inputs import persist_original_data
    from data_agent.tools import multifile
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    persist_original_data(loop, 'unusable', pd.DataFrame({
        'day': pd.date_range('2026-09-01', periods=2), 'amount': [float('inf'), float('inf')]}))
    seed(loop)
    reached = []
    calculate = multifile._time_synthesis_result
    def observe(frames, identities, arguments):
        reached.append({'parents': set(frames), 'bad_values': frames['unusable']['amount'].tolist()})
        return calculate(frames, identities, arguments)
    monkeypatch.setattr(multifile, '_time_synthesis_result', observe)
    model, result = run(loop, '将orders和unusable按day独立原值对齐；同时报告orders全表记录数。缺失联合结果不能取消独立计数。', [
        ('synthesize_time_series', {'datasets': 'orders,unusable', 'date_col': 'day',
                                    'metrics': 'orders:amount,unusable:amount'}),
        ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}),
    ], partial=True, batch_actions=batched, authorization_permissions='all')
    assert len(reached) == 1 and reached[0]['parents'] == {'orders', 'unusable'}, result
    assert reached[0]['bad_values'] == [float('inf'), float('inf')]
    state = loop.context.analysis_state
    assert [row['tool_name'] for row in state.tool_receipts if row['tool_name']!='tool_search'] == ['describe_dataset']
    assert all(row['tool_name'] in {'tool_search','describe_dataset'} for row in state.tool_receipts)
    assert any(row.get('tool_issue', {}).get('code') == 'invalid_synthesis_input' for row in loop.messages)
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert any(row['value'] == 12 and row['target'].get('statistic') == 'rows'
               for row in answer['source_snapshot']['claims'])
    assert all(row['status'] != 'answered' for row in answer['requirement_outcomes'])
    assert len(model.authorization_requests) == len(model.audit_requests) == 1




@pytest.mark.parametrize('tool,fields', [
    ('continue_analysis', set()), ('withdraw_current_analysis', {'scope'}),
    ('replace_current_analysis_source', {'data', 'replacement'}),
    ('propose_hypotheses', {'data', 'candidates'}), ('run_python', {'code', 'inputs', 'outputs'}),
])
def test_actual_public_contract_has_domain_inputs_without_goal_graph(engine, tool, fields):
    from data_agent.tools.registry import registry
    definition = registry.get(tool)
    assert definition is not None, tool
    assert fields <= definition.parameters['properties'].keys()
    assert not {'goal_refs', 'goal_id', 'plan_json', 'snapshot_digest'} & definition.parameters['properties'].keys()


@pytest.mark.parametrize('route', ['sync', 'stream'])
@pytest.mark.parametrize('original,totals', [
    ('只计算orders记录数。', False),
    ('你好，请计算orders记录数。', False),
    ('请计算orders记录数和amount总额，两项都要；附带预览不增加必要目标。', True),
])
def test_original_request_owns_direct_calculation_without_business_registration(engine, route, original, totals):
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.request_context import answer_request_text
    from tests.test_n2_multiturn_context import fixed_client
    loop, _ = engine
    seed(loop)
    model = PublicModel([
        ('preview_data', {'name': 'orders', 'n': 2}),
        ('describe_dataset', {'name': 'orders', 'record_count': True,
                              'sum_columns': ['amount'] if totals else []}),
    ], authorization_permissions='all')
    model.content = original
    model.product_filters = [{'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'orders'}]
    requests = []
    loop.client = loop.auxiliary_llm_client = fixed_client(model, requests)
    declare_review_original(loop, original=original)
    result = (loop.run_turn_structured(original) if route == 'sync'
              else list(loop.stream_turn(original)))
    state = loop.context.analysis_state
    assert state.accepted_answers, result
    root, = [row for row in state.answer_requirements if row.get('request_root')]
    assert root['original_text'] == original and root['source_start'] == 0
    assert root['source_end'] == len(original)
    assert 'start_analysis' not in model.calls and 'continue_analysis' not in model.calls
    assert {row['tool_name'] for row in state.tool_receipts} == {'preview_data', 'describe_dataset'}
    assert all(row['request_requirement_id'] == root['id'] for row in state.tool_receipts)
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    requirement, = answer['source_snapshot']['requirements']
    assert requirement['source_request'] == original and requirement['request_root']
    assert {row['status'] for row in answer['requirement_outcomes']} == {'answered'}
    values = [row['value'] for row in answer['source_snapshot']['claims']
              if type(row['value']) in {int, float}]
    assert 12 in values and (180 in values) == totals
    assert len(model.audit_requests) == 1
    assert original in encode(model.audit_requests[0])
    mains = [row for row in requests if row['purpose'] == 'main']
    assert mains
    for request in mains:
        view = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        assert answer_request_text(view, request['messages']) == original
        assert original not in encode(view)
        assert sum(row.get('content') == original for row in request['messages'] if row['role'] == 'user') == 1
    restored = load_analysis_state(loop.session_id)
    assert restored.answer_requirements == state.answer_requirements
    assert read_answer(loop.session_id, restored.accepted_answers[-1]) == answer


def test_continue_preserves_full_original_request_and_prior_products(engine):
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    original = '请计算orders记录数和amount总额，两项都要，缺一项任务不完成。'
    run(loop, original, [('describe_dataset', {'name':'orders','record_count':True,'sum_columns':[]})], partial=True, authorization_permissions='all')
    state = loop.context.analysis_state
    owner = next(r for r in state.answer_requirements if r.get('request_root'))
    old_receipt = deepcopy(state.tool_receipts[0])
    model, result = run(loop, '继续完成剩余项。', [('continue_analysis', {}),
        ('describe_dataset', {'name':'orders','record_count':False,'sum_columns':['amount']})],review_originals=(original,), authorization_permissions='all')
    assert 'continue_analysis' in model.calls and 'describe_dataset' in model.calls, result
    owner = next(r for r in state.answer_requirements if r['id']==owner['id'])
    assert owner['original_text']==original and owner.get('continuation_refs')
    assert state.tool_receipts[0]==old_receipt
    assert model.audit_requests,(result,loop.messages[-4:])
    assert original in json.dumps(model.audit_requests[-1], ensure_ascii=False)
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    values=[c['value'] for c in answer['source_snapshot']['claims']]
    assert 12 in values and 180 in values
    from data_agent.agent.analysis_state import load_analysis_state
    restored=load_analysis_state(loop.session_id)
    assert restored.active_business_requirement_id==owner['id']
    assert next(r for r in restored.answer_requirements if r['id']==owner['id'])['continuation_refs']==owner['continuation_refs']


def test_current_analysis_source_change_preserves_other_analysis_and_originals(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    seed(loop)
    run(loop, '独立分析B：计算orders总额。', [('describe_dataset', {'name':'orders','record_count':False,'sum_columns':['amount']})], authorization_permissions='all')
    state=loop.context.analysis_state
    other=deepcopy(state.answer_requirements)
    original_answer=read_answer(loop.session_id,state.accepted_answers[-1])
    old_identity=deepcopy(loop.context.workspace._publication_data_identity('orders'))
    run(loop, '分析A：计算orders记录数和总额。', [('describe_dataset', {'name':'orders','record_count':True,'sum_columns':[]})], partial=True, authorization_permissions='all')
    active=state.active_business_requirement_id
    source=cfg.workspace_resolved/'replacement.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[5,10,15]}).to_csv(source,index=False)
    model,result=run(loop,'仅将分析A改用新文件，分析B保留原版。',[
        ('continue_analysis',{'task_id':active}),
        ('load_data',{'source':str(source),'name':'orders_v2'}),
        ('replace_current_analysis_source',{'data':'orders','replacement':'orders_v2'}),
        ('describe_dataset',{'name':'orders_v2','record_count':True,'sum_columns':['amount']})],authorized_files=(source,),review_originals=('分析A：计算orders记录数和总额。',), authorization_permissions='all')
    assert 'replace_current_analysis_source' in model.calls,result
    assert loop.context.workspace._publication_data_identity('orders')==old_identity
    assert all(next(r for r in state.answer_requirements if r['id']==r0['id'])==r0 for r0 in other)
    assert read_answer(loop.session_id,state.accepted_answers[0])==original_answer
    from data_agent.agent.publication.answer_source import build_view
    other_claims={t['ref'] for t in original_answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert other_claims<={c['id'] for c in build_view(read_answer(loop.session_id,state.accepted_answers[0]),'turn')[0]['claims']}
    assert next(r for r in state.answer_requirements if r['id']==active)['business_changes']
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert 30 in [c['value'] for c in answer['source_snapshot']['claims']]


@pytest.mark.parametrize('flat',[False,True])
def test_explicit_hypotheses_keep_actual_candidate_and_causal_relation_unresolved(engine,flat):
    from data_agent.agent.hypotheses import hydrate_hypothesis_refs
    loop,_=engine
    if flat:
        frame=loop.context.workspace.get('orders').copy();frame['amount']=15
        from tests.support.publication_inputs import persist_original_data
        persist_original_data(loop,'orders',frame)
    seed(loop)
    candidates=[{'statement':'本样本amount发生变化。','claim_type':'descriptive','target_metrics':['amount'],
                 'decision_rule':{'predicate':'changed'}},
                {'statement':'渠道构成导致amount变化。','claim_type':'causal','target_metrics':['amount']}]
    model,result=run(loop,'检验这两个竞争解释，区分观测与因果。',[
        ('propose_hypotheses',{'data':'orders','candidates':candidates}),
        ('compare_periods',{'name':'orders','date_col':'day','period_a':'2026-09-01~2026-09-06',
                            'period_b':'2026-09-07~2026-09-12','metrics':'amount'})],
        relations={candidates[0]['statement']: 'refuted' if flat else 'supported', candidates[1]['statement']: 'unresolved'}, authorization_permissions='all')
    assert 'propose_hypotheses' in model.calls,result
    sets=hydrate_hypothesis_refs(loop.context.analysis_state.hypothesis_sets)
    current=next(s for s in sets if [h['claim'] for h in s['hypotheses']]==[c['statement'] for c in candidates])
    assert current['business_requirement_id']==loop.context.analysis_state.active_business_requirement_id
    assert current['hypotheses'][1]['status'] not in {'supported','refuted','contested'}
    assert current['hypotheses'][0]['decision_rule']=={'predicate':'changed','metrics':['amount']}
    from data_agent.agent.publication.accepted_answers import read_answer
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert all(c['statement'] in answer['body'] for c in candidates),answer['body']
    relation=next(t for t in answer['render_trace'] if t['kind']=='hypothesis')
    assert relation['relation']==('refuted' if flat else 'supported')  # 90/90 or 60/120.
    assert not any(c.get('unit')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    # VP H/U: review of an unresolved statement does not verify the statement.
    # The projection and HTTP view consume the same original accepted proof.
    from data_agent.agent.publication.renderer import accepted_render_rows
    from data_agent.web.app import create_app
    parts={p['text']:p for p in answer['source_snapshot']['hypotheses']}
    descriptive=parts[candidates[0]['statement']]['hypothesis_id']
    causal=parts[candidates[1]['statement']]['hypothesis_id']
    with create_app().test_client() as http:
        public=http.get('/api/sessions/'+loop.session_id+'/replies/'+next(m['reply_id'] for m in reversed(loop.messages) if m.get('answer_ref'))+'/evidence')
        assert public.status_code==200
    assert public.get_json()['answer_id']==answer['answer_id']
    relations={r['ref']:r for r in accepted_render_rows(answer,{'hypothesis'},visible=True)}
    assert relations[descriptive]['relation']==('refuted' if flat else 'supported')
    assert relations[causal]['relation']=='unresolved' and relations[causal]['semantic_reviewed']
    assert span_text(answer,relations[causal]) in public.get_json()['body']


def test_python_declares_exact_inputs_and_keeps_exploratory_output_boundary(engine):
    loop,_=engine
    seed(loop)
    args={'code':"df=get_dataset('orders'); result={'summary':{'rows':len(df),'amount':float(df['amount'].sum())}}",
          'inputs':['orders'],'outputs':[{'key':'summary','kind':'table'}]}
    model,result=run(loop,'执行自定义代码并交付其探索性结果，不声称预测或因果验证。',[('run_python',args)],execution_data=[{'summary':{'rows':12,'amount':180.0}}], authorization_permissions='all')
    assert 'run_python' in model.calls,result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='run_python')
    assert receipt['arguments']['inputs']==['orders'] and receipt['required_delivery_ids']
    from data_agent.agent.publication.facts import load_receipt_result
    _,_,raw,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
    assert raw['dataset_reads']==['orders'] and raw['result_data']['summary']=={'rows':12,'amount':180.0}
    assert raw['outputs']==args['outputs']


def test_withdrawal_uses_original_state_effect_and_keeps_accepted_history(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    seed(loop)
    run(loop,'计算orders记录数和总额。',[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],partial=True, authorization_permissions='all')
    state=loop.context.analysis_state
    original=read_answer(loop.session_id,state.accepted_answers[-1])
    business=state.active_business_requirement_id
    model,result=run(loop,'撤回当前整个业务分析，保留历史结果。',[('withdraw_current_analysis',{})], authorization_permissions='all')
    assert 'withdraw_current_analysis' in model.calls,result
    assert next(r for r in state.answer_requirements if r['id']==business)['lifecycle_status']=='withdrawn'
    assert read_answer(loop.session_id,state.accepted_answers[0])==original
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert any(e['action']=='withdraw_current_analysis' for e in answer['source_snapshot']['effects']),result
    assert '历史结果' in answer['body'] and not state.active_business_requirement_id


@pytest.mark.parametrize('changed',[False,True])
def test_ambiguous_continue_uses_the_original_confirmation_store(engine,monkeypatch,changed):
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent import loop as module
    loop,_=engine
    seed(loop)
    for text in ('分析甲：记录数和总额。','分析乙：记录数和总额。'):
        run(loop,text,[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],partial=True, authorization_permissions='all')
    state=loop.context.analysis_state
    state.active_business_requirement_id='';state.save()
    monkeypatch.setattr(module,'_interaction_mode','web')
    model,result=run(loop,'继续。',[('continue_analysis',{})], authorization_permissions='all')
    assert isinstance(result,SuspendedForConfirmation),(result,loop.messages[-3:])
    record=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    assert record.source=='native_business' and len(record.options)==2
    assert {o.label for o in record.options}=={'分析甲：记录数和总额。','分析乙：记录数和总额。'}
    assert not state.active_business_requirement_id
    chosen=record.options[0].value
    if changed:
        # Inject a real owner metadata-version change at the confirmation
        # boundary; raw writes remain forbidden in the suspended tool scope.
        workspace_type=type(loop.context.workspace);original_identity=workspace_type._publication_data_identity
        def changed_identity(workspace,name):
            identity=deepcopy(original_identity(workspace,name))
            if name=='orders' and identity:identity['version_id']='dv_changed_after_confirmation'
            return identity
        monkeypatch.setattr(workspace_type,'_publication_data_identity',changed_identity)
    resumed_model=PublicModel([('continue_analysis',{}),('describe_dataset',{'name':'orders','sum_columns':['amount']})], authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=resumed_model
    result=loop.resume_turn(record.confirmation_id,chosen,expected_version=record.version,idempotency_key='business_choice_once')
    if changed:
        assert not state.active_business_requirement_id and not resumed_model.calls,result
    else:
        assert state.active_business_requirement_id==chosen,result
        before=deepcopy(state.tool_receipts);steps=resumed_model.step
        replay=loop.resume_turn(record.confirmation_id,chosen,expected_version=record.version,idempotency_key='business_choice_once')
        assert replay.content==result.content and state.tool_receipts==before and resumed_model.step==steps


def test_failed_original_delivery_is_reused_on_continue_without_rewriting_receipt(engine,monkeypatch):
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    seed(loop)
    from data_agent.tools import data_understand
    original=data_understand.get_df
    def unavailable(name):return None,json.dumps({'error':'Original producer failure, retained for recovery.','error_type':'producer_fixture_failure'})
    monkeypatch.setattr(data_understand,'get_df',unavailable)
    _,first=run(loop,'计算orders记录数。',[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})], authorization_permissions='all')
    state=loop.context.analysis_state
    # Failed outputs remain original tool messages, never successful fact receipts.
    assert not any(r['tool_name']=='describe_dataset' for r in state.tool_receipts)
    failed_messages=deepcopy([m for m in loop.messages if m.get('role')=='tool' and 'producer_fixture_failure' in m.get('content','')])
    assert failed_messages,first
    owner=state.active_business_requirement_id
    original_dispatches=[]
    for path in (cfg.sessions_resolved/loop.session_id/'tool_outputs').glob('dispatch_*_detail.json'):
        raw=path.read_bytes();dispatch=json.loads(raw)
        if dispatch.get('method')=='describe_dataset' and dispatch.get('request_requirement_id')==owner:
            original_dispatches.append((path,raw,dispatch))
    assert len(original_dispatches)==1
    required=original_dispatches[0][2]['required_delivery_ids']
    assert required and owner in original_dispatches[0][2]['requirement_ids']
    monkeypatch.setattr(data_understand,'get_df',original)
    model,result=run(loop,'继续完成原任务。',[('continue_analysis',{}),
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],review_originals=('计算orders记录数。',),
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}], authorization_permissions='all')
    assert all(message in loop.messages for message in failed_messages)
    assert all(path.read_bytes()==raw for path,raw,_ in original_dispatches)
    successful=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset' and not r.get('error')]
    assert successful and successful[-1]['required_delivery_ids']==required,(result,successful)
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(r['status']=='answered' for r in answer['requirement_outcomes']),answer['requirement_outcomes']


def test_source_change_invalidates_transitive_products_only_in_selected_business(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    run(loop,'分析乙：计算orders总额。',[('describe_dataset',{'name':'orders','sum_columns':['amount']})], authorization_permissions='all')
    other=deepcopy(loop.context.analysis_state.answer_requirements)
    run(loop,'分析甲：派生加倍金额并计算其合计。',[
        ('derive_field',{'name':'orders','field_name':'double','expression':'amount*2'}),
        ('describe_dataset',{'name':'orders_double','sum_columns':['double']})],partial=True, authorization_permissions='all')
    active=loop.context.analysis_state.active_business_requirement_id
    source=cfg.workspace_resolved/'new.csv';source.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'amount':[3,4]}).to_csv(source,index=False)
    _,result=run(loop,'仅分析甲改用新文件，不能沿用旧派生值。',[
        ('continue_analysis',{'task_id':active}),
        ('load_data',{'source':str(source),'name':'orders_new'}),
        ('replace_current_analysis_source',{'data':'orders','replacement':'orders_new'}),
        ('describe_dataset',{'name':'orders_double','sum_columns':['double']})],partial=True,authorized_files=(source,), authorization_permissions='all')
    state=loop.context.analysis_state
    assert all(next(r for r in state.answer_requirements if r['id']==r0['id'])==r0 for r0 in other)
    owner=next(r for r in state.answer_requirements if r['id']==state.active_business_requirement_id)
    assert 'orders_double' in owner['business_changes'][-1]['invalidated_products'],result
    from data_agent.agent.request_requirements import business_receipt_current
    old_products=[r for r in state.tool_receipts if 'orders_double' in r.get('data_identities',{})]
    assert old_products and all(not business_receipt_current(state,r) for r in old_products)
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    # The fixed semantic oracle retains the original requested derived result
    # as missing; optional producer objects cannot create new user duties.
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'] if o['requirement_id']==owner['id'])
    rejected = [m['tool_issue'] for m in loop.messages if m.get('tool_issue')
                and m['tool_issue']['tool_name']=='describe_dataset']
    assert any(row['code']=='source_replacement_pending' and row['phase']=='admission' for row in rejected), rejected
    from data_agent.agent.request_context import current_request_root
    current=current_request_root(state,loop.messages)
    assert not any(r['tool_name']=='describe_dataset' and r.get('request_requirement_id')==current['id']
        and r['arguments']['name']=='orders_double' for r in state.tool_receipts), rejected


def test_python_without_data_is_a_program_result_not_a_dataset_measurement(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    model,result=run(loop,'执行给定日期计算并显示结果。',[('run_python',{
        'code':"result={'calendar':{'days':calendar.monthrange(2024,2)[1]}}",'inputs':[],
        'outputs':[{'key':'calendar','kind':'table'}]})],execution_data=[{'calendar':{'days':29}}],
        product_filters=[{'kind':'effect','action':'run_python'}],
        terminal_content=[{'purpose':'interpretation','text':'本次只交付给定程序的实际输出，不将其视为数据集测量。'}],
        authorization_permissions='all')
    assert loop.context.analysis_state.accepted_answers,(result,loop.messages[-4:])
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert model.calls.count('run_python')==1 and 'start_analysis' not in model.calls
    assert len(model.authorization_requests)==len(model.audit_requests)==1
    effect=next(e for e in answer['source_snapshot']['effects'] if e['action']=='run_python')
    assert effect['details']['outputs']=={'calendar':{'days':29}},result
    assert '29' in answer['body'] and 'Python程序输出：' in answer['body']
    assert not effect['data_identities'] and not answer['source_snapshot']['claims']
    from data_agent.agent.publication.facts import execution_parameter_texts
    from data_agent.agent.publication.answer_references import execution_text_catalog,compile_runs
    sources=execution_parameter_texts(loop.context,answer['source_snapshot'])
    catalog=execution_text_catalog([row for row in sources if row['origin']['product_kind']=='effect'
        and row['origin']['product_ref']==effect['id'] and row['origin']['parameter_path']==['code']])
    key,=catalog
    compiled=compile_runs([{'ref':key}],catalog)
    assert catalog[key]['text']=="result={'calendar':{'days':calendar.monthrange(2024,2)[1]}}"
    assert compiled['claim_refs']==compiled['selected_claim_refs']==[]
    assert catalog[key]['origin']['receipt_id']==effect['receipt_id']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer


@pytest.mark.parametrize('code,outputs',[
    ("get_dataset('orders'); print('no typed output')",[{'key':'summary','kind':'table'}]),
    ("get_dataset('orders'); result={'other':1}",[{'key':'summary','kind':'table'}]),
    ("get_dataset('orders'); result={'summary':'not a table'}",[{'key':'summary','kind':'table'}]),
    ("result={'summary':{'amount':180}}",[{'key':'summary','kind':'table'}]),
])
def test_python_declared_outputs_and_reads_cannot_be_forged(engine,code,outputs):
    loop,_=engine;seed(loop)
    _,result=run(loop,'执行程序并交付其明确结果。',[('run_python',{'code':code,'inputs':['orders'],'outputs':outputs})], authorization_permissions='all')
    assert not any(r['tool_name']=='run_python' for r in loop.context.analysis_state.tool_receipts),result
    assert any('sandbox_io_contract' in m.get('content','') for m in loop.messages if m.get('role')=='tool')


@pytest.mark.parametrize('output_kind',['table','forecast'])
def test_python_output_kind_cannot_grant_professional_completion(engine,output_kind):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    _,result=run(loop,'完成已验证预测。',[('run_python',{
        'code':"get_dataset('orders'); result={'forecast':[1,2,3]}",'inputs':['orders'],
        'outputs':[{'key':'forecast','kind':output_kind}]})],partial=True, authorization_permissions='all')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert any(o['status']!='answered' for o in answer['requirement_outcomes']),result


@pytest.mark.parametrize('with_data',[False,True])
def test_program_execution_effect_keeps_inputs_and_output_kind_out_of_method_strength(engine,with_data):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,_=engine;seed(loop)
    inputs=['orders'] if with_data else []
    code=("df=get_dataset('orders'); " if with_data else '')+"result={'value':7}"
    model,result=run(loop,'执行这段原程序并交付其输出，不声明该值为业务统计或预测。',[('run_python',{
        'code':code,'inputs':inputs,'outputs':[{'key':'value','kind':'measurement'}],
        'business_parameters':{'start_date':'2026-09-01','end_date':'2026-09-30'}})],execution_data=[{'value':7}],product_filters=[{'kind':'effect','action':'run_python'}],
        terminal_content=[{'purpose':'interpretation','text':'本次只交付原程序的实际执行与输出，不声明其为业务统计或预测。'}],
        authorization_permissions='all')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert model.calls.count('run_python')==1 and 'start_analysis' not in model.calls
    assert len(model.authorization_requests)==len(model.audit_requests)==1
    effect=next(e for e in answer['source_snapshot']['effects'] if e['action']=='run_python')
    assert effect['details']['outputs']=={'value':7} and not effect.get('completion_gap')
    assert 'Python程序输出：' in answer['body']
    assert set(effect['data_identities'])==set(inputs) and answer['requirement_outcomes'][0]['status']=='answered',result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==effect['receipt_id'])
    original=deepcopy(receipt['operation_binding'])
    try:
        receipt['operation_binding']['code_sha256']='sha256:'+'0'*64
        with pytest.raises(ValueError):resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt['id'])
    finally:receipt['operation_binding']=original
    from data_agent.agent.publication.facts import load_receipt_result
    from tests.test_r3_comparison_host_claims import _tamper
    import hashlib
    original_context,original_record,actual,original_binding=load_receipt_result(
        session_id=loop.session_id,receipt_id=receipt['id'],operation=True)
    detail=engine[1].sessions_resolved/loop.session_id/receipt['detail_ref']['path']
    original_bytes=detail.read_bytes();original_receipt=deepcopy(receipt)
    changed=deepcopy(actual);changed['business_parameters']={'start_date':'2026-01-01','end_date':'2026-01-31'}
    # The operation owner still has its independent parameter assertion. The
    # file reader now rejects the physical forgery before this owner is called.
    from data_agent.agent.operation_effects import _operation_effect
    with pytest.raises(ValueError) as parameter_rejected:
        _operation_effect(original_context,deepcopy(original_record),changed,original_binding)
    assert parameter_rejected.value.code=='operation_python'
    try:
        _tamper(loop,engine[1],receipt['id'],changed)
        (engine[1].sessions_resolved/loop.session_id/'program-rehashed-parameters.json').write_text(json.dumps({
            'original_receipt':original_receipt,'original_sha256':hashlib.sha256(original_bytes).hexdigest(),
            'changed_result':changed,'changed_receipt':receipt,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
        with pytest.raises(ValueError) as rejected:resolve_operation_effect(session_id=loop.session_id,receipt_id=receipt['id'])
        assert rejected.value.code=='result_contract_mismatch'
    finally:
        detail.write_bytes(original_bytes);receipt.clear();receipt.update(original_receipt)


def test_withdraw_one_original_scope_preserves_sibling_delivery_and_history(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    run(loop,'计算orders记录数和总额。',[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'},
                         {'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'sum','metric':'amount'}], authorization_permissions='all')
    state=loop.context.analysis_state
    original=read_answer(loop.session_id,state.accepted_answers[-1])
    owner=next(r for r in state.answer_requirements if r.get('request_root'))
    rows={'scope':{'datasets':['orders'],'quantity':'rows'}}
    _,result=run(loop,'只撤回记录数，金额合计保留。',[('withdraw_current_analysis',{'scope':rows['scope']})], authorization_permissions='all')
    owner=next(r for r in state.answer_requirements if r['id']==owner['id'])
    assert owner['lifecycle_status']=='active' and owner['business_changes'][-1]['scope']==rows['scope'],result
    assert not owner.get('necessary_deliveries')
    assert read_answer(loop.session_id,state.accepted_answers[0])==original
    assert state.active_business_requirement_id
    from data_agent.agent.publication.deliveries import matches_withdrawn_scope,catalogue
    selected=[c for c in original['source_snapshot']['claims'] if c['id'] in published_refs(original,'claim')]
    record=next(c for c in selected if c['target'].get('statistic')=='rows')
    amount=next(c for c in selected if c['target'].get('statistic')=='sum')
    rows={r['id']:r for r in catalogue(selected,state=state)}
    assert amount['value']==180 and matches_withdrawn_scope(owner,rows[record['id']],declared=True)
    assert not matches_withdrawn_scope(owner,rows[amount['id']],declared=True)


def test_continue_cold_restores_original_business_and_exact_saved_products(engine):
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    original='计算orders记录数和总额，保留全部未完成项。'
    run(loop,original,[('describe_dataset',{'name':'orders','record_count':True})],partial=True, authorization_permissions='all')
    business=loop.context.analysis_state.active_business_requirement_id
    previous=deepcopy(loop.context.analysis_state.accepted_answers[0])
    model=PublicModel([('continue_analysis',{}),('describe_dataset',{'name':'orders','sum_columns':['amount']})], authorization_permissions='all')
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    # A server restart has no active old turn context. Reproduce that boundary
    # rather than replacing an authority inside the original fixture's scope.
    from threading import Thread
    from contextvars import Context
    recovered=[];errors=[]
    def recover():
        try:
            restored=manager.get_or_create(session_id=loop.session_id)
            declare_review_original(restored,original='继续原业务任务。')
            declare_review_original(restored,original=original)
            recovered.append((restored,restored.run_turn_structured('继续原业务任务。')))
        except BaseException as exc:errors.append(exc)
    worker=Thread(target=recover,context=Context());worker.start();worker.join(45)
    assert not worker.is_alive() and not errors,errors
    restored,result=recovered[0]
    assert restored is not loop and restored.context.analysis_state.active_business_requirement_id==business
    answer=read_answer(restored.session_id,restored.context.analysis_state.accepted_answers[-1])
    assert {12,180}<={c['value'] for c in answer['source_snapshot']['claims'] if type(c['value']) in {int,float}},result
    assert original in json.dumps(model.audit_requests[-1],ensure_ascii=False)
    assert restored.context.analysis_state.accepted_answers[0]==previous


@pytest.mark.parametrize('bad_replacement', [False, True, 'stale-conflict', 'preview-boundaries', 'split-study'])
def test_original_m04_two_prompts_use_native_fixture_and_rebind_hypothesis_source(detached_engine,tmp_path,bad_replacement,monkeypatch):
    import io
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import LLMClient, Response, ToolCall
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from tests.test_s5_main_turn import _events
    from tests.test_unknown_first_answer_review import _sdk_transport
    loop,_=detached_engine
    fixtures = tmp_path / 'original-inputs'
    fixtures.mkdir()
    _write_fixtures(fixtures)
    answers=[]
    class MatrixAuthor(ScriptedClient):
        split_study = iter(())

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system:
                for message in reversed(messages):
                    if message['role'] == 'user' and (key := self._s2_key(message['content'])):
                        if pending := next(self.split_study, None):
                            return Response(tool_calls=pending)
                        response = self._s2_next(key, messages, system, tools)
                        if (bad_replacement == 'split-study' and key == ('M04', 1)
                                and any(call.name == 'propose_hypotheses' for call in response.tool_calls)):
                            candidate, *comparisons = response.tool_calls
                            self.split_study = iter([
                                [ToolCall(f'early-test-{i}', call.name, call.arguments)
                                 for i, call in enumerate(comparisons)],
                                response.tool_calls,
                                [ToolCall('unapproved-window', 'compare_periods',
                                          {**comparisons[0].arguments, 'period_a': '2026-09-02~2026-09-02'})],
                            ])
                            return Response(tool_calls=[
                                ToolCall('early-candidates', candidate.name, candidate.arguments),
                            ])
                        if bad_replacement == 'preview-boundaries' and key == ('M04', 1) and [
                                call.name for call in response.tool_calls] == ['start_analysis', 'preview_data']:
                            start, valid = response.tool_calls
                            response.tool_calls = [
                                start,
                                ToolCall('oversize-preview', 'preview_data', {'name': 'M04-hyp-v1', 'n': 4}),
                                ToolCall('raw-preview', 'preview_data', {'name': 'M04-hyp-v1__raw', 'n': 3}),
                                valid,
                                ToolCall('duplicate-preview', 'preview_data', {'name': 'M04-hyp-v1', 'n': 2}),
                            ]
                        return response
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content'])
                # Independent original M04 scope, including its legal preview
                # and comparison windows, never the intentionally bad proposals.
                scope=response.tool_calls[0].arguments['business_scope']
                scope['sources']=[source for source in scope['sources'] if source['source_ref'] in {'M04-hyp-v1','M04-hyp-v2'}]
                for source in scope['sources']:
                    source['row_scope']={'start_date':'2026-09-01','end_date':'2026-09-03','filters':{'date_column':'date'}}
                scope['parameter_limits']=[{'tool':'preview_data','parameter':'n','maximum':3},
                    {'tool':'compare_periods','parameter':'period_a','values':['2026-09-01~2026-09-01']}]
                response.tool_calls[0].raw_arguments=json.dumps(response.tool_calls[0].arguments,ensure_ascii=False)
            if bad_replacement == 'stale-conflict' and answers and system == INSTRUCTIONS:
                request = json.loads(messages[-1]['content'])
                if scenario['prompts'][1] in {p['text'] for p in request['parts'].values() if p['kind'] == 'request'}:
                    claim = next(c for c in answers[0]['source_snapshot']['claims'] if c['label'] == 'amount：后期')
                    hypothesis, = [slot for slot,p in request['parts'].items()
                                   if p['kind'] == 'hypothesis' and p['text'] == '当前观测amount发生变化。']
                    assert claim['id'] not in {c['id'] for c in request['claims']}
                    document = json.loads(response.text)
                    document['decisions'][hypothesis].update(relation='contested', evidence_refs=[claim['id']])
                    (tmp_path/'stale-conflict-review.json').write_text(json.dumps(
                        {'request':request, 'response':document, 'old_claim':claim}, ensure_ascii=False), 'utf-8')
                    response.text = json.dumps(document, ensure_ascii=False)
            return response

    from data_agent.agent.publication.live_review import INSTRUCTIONS
    model=MatrixAuthor(RunTrace(tmp_path),authorization_oracle={prompt:(
        'load_data','tool_search','start_analysis','continue_analysis','preview_data','describe_dataset',
        'ask_user_question','replace_current_analysis_source','propose_hypotheses','compare_periods')
        for prompt in MatrixAuthor._s2_inputs()['M04']['prompts']})
    app = create_app()
    from tests.support.sdk_roundtrip import observe_roundtrips, assert_valid_roundtrips
    transport,sdk_rows=observe_roundtrips(monkeypatch,_sdk_transport(model))
    client = LLMClient(model_id='private/m04-local', max_tokens=4096, transport=transport,
                       request_policy=ONE_SHOT)
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=client.for_purpose)
    app.config['agent_manager'] = manager
    session_id = loop.session_id + '_m04'
    scenario = model._s2_inputs()['M04']
    with app.test_client() as http:
        for index, (prompt, filename) in enumerate(zip(scenario['prompts'], scenario['fixtures']), 1):
            raw = (fixtures / filename).read_bytes()
            if index == 2 and bad_replacement is True:
                raw = b''
                state = loop.context.analysis_state
                previous_refs = deepcopy(state.accepted_answers)
                previous_receipts = deepcopy(state.tool_receipts)
                previous_sources = loop.context.workspace._publication_source_identities()
            upload = http.post('/api/upload', data={'file': (io.BytesIO(raw), filename)},
                               content_type='multipart/form-data')
            response = upload if upload.status_code != 200 else http.post('/api/chat', json={
                'session_id': session_id, 'message': prompt, 'uploads': [upload.get_json()]})
            (tmp_path/f'm04-turn-{index}-http.json').write_text(json.dumps({
                'status':response.status_code,'content_type':response.content_type,
                'body':response.get_data(as_text=True)},ensure_ascii=False),'utf-8')
            if index == 2 and bad_replacement is True:
                assert response.status_code in {400, 422}, response.get_json()
                assert state.accepted_answers == previous_refs and state.tool_receipts == previous_receipts
                assert loop.context.workspace._publication_source_identities() == previous_sources
                assert read_answer(session_id, previous_refs[-1]) == answers[0]
                return
            assert upload.status_code == 200, upload.get_json()
            events = _events(response)
            if index==2:
                (tmp_path/'m04-source-choice-events.json').write_text(json.dumps(events,ensure_ascii=False,indent=2),'utf8')
                assert not [value for kind,value in events if kind=='suspended'],events
            (tmp_path / f'm04-turn-{index}-events.json').write_text(json.dumps(events, ensure_ascii=False, indent=2), 'utf-8')
            terminal, = [data for event, data in events if event == 'turn_end']
            if index == 2 and bad_replacement == 'stale-conflict':
                assert terminal['status'] in {'partial', 'completed'}, events
            else:
                assert terminal['status'] == 'completed', events
            loop = manager.get(session_id)
            answers.append(read_answer(session_id, loop.context.analysis_state.accepted_answers[-1]))
            answer = answers[-1]
            if bad_replacement is False:
                from tests.test_native_source_catalog import _assert_review_wire_matches_answer
                reviews=[json.loads(line)['request'] for line in (tmp_path/'runtime.jsonl').read_text('utf-8').splitlines()
                         if json.loads(line)['event']=='scripted_semantic_audit']
                assert len(reviews)==index
                _assert_review_wire_matches_answer(answer,reviews[-1])
                for fault in ('source_versions','range','range_counts','math_member'):
                    damaged=deepcopy(reviews[-1])
                    if fault in {'source_versions','range'}:
                        for claim in damaged['claims']:claim.pop(fault,None)
                    elif fault=='range_counts':
                        next(c for c in damaged['claims'] if c['label']=='时段比较原日期范围审计')['value']={}
                    else:
                        value=next(c for c in damaged['claims'] if c['label']=='完整时段比较（含真实有效范围）')['value']
                        value['amount'].pop('exact_aggregates')
                    with pytest.raises(AssertionError):
                        _assert_review_wire_matches_answer(answer,damaged)
            dataset = f'M04-hyp-v{index}'
            preview, = [r for r in loop.context.analysis_state.tool_receipts
                        if r['tool_name'] == 'preview_data' and r['arguments']=={'name':dataset,'n':3}]
            from data_agent.agent.publication.facts import load_receipt_result
            from data_agent.agent.context import use_agent_context
            with use_agent_context(loop.context):
                _, _, original, _ = load_receipt_result(session_id=session_id, receipt_id=preview['id'])
            expected_amounts = [10, 20, 20] if index == 1 else [10, 10, 10]
            assert [row['amount'] for row in original['data']] == expected_amounts
            assert [str(row['date'])[:10] for row in original['data']] == [f'2026-09-0{i}' for i in range(1, 4)]
            trace_ids = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
            rendered = [c for c in answer['source_snapshot']['claims'] if c['id'] in trace_ids]
            # A legitimately issued M04 preview remains an original receipt,
            # while completed public views keep the exact accepted members.
            from data_agent.agent.publication.answer_source import build_view
            public,_=build_view(answer,'turn')
            closed=all(row['status'] in {'answered','withdrawn'} for row in answer['requirement_outcomes'])
            if index==1:assert closed
            assert {row['id'] for row in public['claims']}==trace_ids
            assert read_answer(session_id, loop.context.analysis_state.accepted_answers[-1]) == answer
            if index == 1:
                assert preview['execution_authorization_ref']
                assert all(basis['receipt_id'] != preview['id'] for claim in rendered for basis in claim['basis_refs'])
                comparisons = {r['id']:r for r in loop.context.analysis_state.tool_receipts
                               if r['tool_name'] == 'compare_periods' and r['arguments']['name'] == dataset}
                observed = {}
                for claim in rendered:
                    for basis in claim['basis_refs']:
                        if basis['receipt_id'] in comparisons and basis['result_path'] == ['metrics']:
                            periods = comparisons[basis['receipt_id']]['arguments']
                            exact = claim['value']['amount']['exact_aggregates']
                            for period in ('period_a', 'period_b'):
                                observed[periods[period][:10]] = exact[period]
                assert observed == dict(zip((f'2026-09-0{i}' for i in range(1, 4)), expected_amounts))
                authorization, = [r for r in loop.context.analysis_state.answer_requirements
                                  if r['id'] == preview['request_requirement_id']]
                permission_path = authorization['execution_authorization']['request_ref']['path']
                original_request = json.loads((detached_engine[1].sessions_resolved / session_id / permission_path)
                                              .read_text('utf-8'))['input']
                expected_proposals=['load_data']
                assert [p['name'] for p in original_request['proposed_actions'].values()]==expected_proposals
                assert authorization['execution_authorization']['business_scope']['decision']=='allow'
                assert all(r['execution_authorization_ref']==authorization['execution_authorization']['request_ref']
                    for r in comparisons.values())
                assert [v['name'] for e, v in events if e == 'tool_call'].index('preview_data') < [
                    v['name'] for e, v in events if e == 'tool_call'].index('propose_hypotheses')
                if bad_replacement == 'preview-boundaries':
                    refused = {v['tool_call_id'] for e, v in events
                               if e == 'tool_issue' and v['code'] == 'execution_not_authorized'}
                    assert refused == {'oversize-preview', 'raw-preview'}
                    assert any(r['tool_name']=='preview_data' and r['arguments']=={'name':dataset,'n':2}
                        for r in loop.context.analysis_state.tool_receipts)
                if bad_replacement == 'split-study':
                    # Candidate registration can precede the real tests under
                    # this same business scope; it proves no relation alone.
                    faults = {v['tool_call_id']: v['code'] for e, v in events if e == 'tool_issue'}
                    assert faults == {'unapproved-window': 'execution_not_authorized'}
                    assert any(r['tool_name']=='propose_hypotheses' for r in loop.context.analysis_state.tool_receipts)
                    assert len(comparisons) == 2
            else:
                from_preview, = [c for c in rendered if c['target']['business_product'].get('parameters', {}).get('preview_output') == 'data'
                                 and c['target']['dataset'] == dataset]
                assert from_preview['value'] == original['data'] and from_preview['unit'] is None
                assert from_preview['basis_refs'][0]['receipt_id'] == preview['id']
    statuses=[[t for t in a['render_trace'] if t.get('kind')=='hypothesis'] for a in answers]
    old_id=statuses[0][0]['ref']
    stale_conflict = bad_replacement == 'stale-conflict'
    assert [cs[0]['relation'] for cs in statuses] == ['supported', 'unassessed' if stale_conflict else 'refuted']
    assert all(c['dataset']=='M04-hyp-v2' for c in answers[1]['source_snapshot']['hypotheses'])
    assert '渠道构成导致amount变化' in answers[1]['body'] and any(t['relation']=='unresolved' for t in statuses[1])
    active={r['id'] for r in loop.context.analysis_state.answer_requirements if r.get('lifecycle_status')=='active'}
    if stale_conflict:
        assert statuses[1][0]['semantic_reviewed'] is False
        assert any(issue['code'] == 'invalid_fields' for issue in answers[1]['issues'])
        assert 'contested' not in {t['relation'] for t in statuses[1]}
        current_claims = {c['id'] for c in answers[1]['source_snapshot']['claims']
                          if c.get('target', {}).get('dataset') == 'M04-hyp-v2'}
        assert any(t['ref'] in current_claims and t['disposition'] == 'accepted'
                   for t in answers[1]['render_trace'] if t['kind'] == 'claim')
    else:
        assert all(o['status']==('answered' if o['requirement_id'] in active else 'withdrawn') for o in answers[1]['requirement_outcomes']),answers[1]['requirement_outcomes']
    assert read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[0])==answers[0]
    assert not any(c['ref']==old_id for c in statuses[1])
    assert not any(c.get('name')=='record_analysis_plan' for m in loop.messages for c in m.get('tool_calls',[]))
    assert sum(json.loads(line)['event']=='scripted_semantic_audit' for line in (tmp_path/'runtime.jsonl').read_text('utf-8').splitlines())==2
    from data_agent.agent.request_requirements import business_receipt_current
    original_claims={t['ref'] for t in answers[0]['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    prior_receipts={b['receipt_id'] for c in answers[0]['source_snapshot']['claims'] if c['id'] in original_claims for b in c['basis_refs']}
    assert prior_receipts
    assert all(not business_receipt_current(loop.context.analysis_state,r) for r in loop.context.analysis_state.tool_receipts if r['id'] in prior_receipts)
    if bad_replacement is False:
        assert_valid_roundtrips(sdk_rows)
        (tmp_path/'actual-sdk-roundtrips.json').write_text(json.dumps(sdk_rows,ensure_ascii=False,default=str),'utf-8')


def test_same_response_native_chain_uses_real_outputs_and_one_original_owner(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    original=loop.context.workspace.get('orders').copy(deep=True)
    identity=deepcopy(loop.context.workspace.get_data_identity('orders'))
    expected=float((original.loc[original['amount']>10,'amount']*2).sum())
    actions=[('transform_data',{'name':'orders','operation':'filter','condition':'amount > 10','save_as':'selected'}),
        ('derive_field',{'name':'selected','field_name':'scaled','expression':'amount * 2'}),
        ('describe_dataset',{'name':'selected_scaled','record_count':True,'sum_columns':['scaled']})]
    model,result=run(loop,'按当前orders筛出amount大于10的记录，乘2后报告scaled合计；源表保留。',actions,batch_actions=True,
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'selected_scaled','statistic':'sum','metric':'scaled'}], authorization_permissions='all')
    assert any([c['function']['name'] for c in m.get('tool_calls',[])]==[a[0] for a in actions] for m in loop.messages),model.calls
    state=loop.context.analysis_state
    assert len(state.answer_requirements)==1 and state.answer_requirements[0]['request_root']
    root=state.answer_requirements[0]['id']
    receipts=[r for r in state.tool_receipts if r['tool_name'] in {a[0] for a in actions}]
    assert len(receipts)==3 and all(r['request_requirement_id']==root and root in r['requirement_ids'] for r in receipts)
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert answer['requirement_outcomes'][0]['status']=='answered',result
    assert any(c['value']==expected and c['target'].get('metric')=='scaled' and c['target'].get('statistic')=='sum' for c in answer['source_snapshot']['claims'])
    assert len(model.audit_requests)==1 and loop.context.workspace._publication_data_identity('orders')==identity
    assert loop.context.workspace._receipt_identity_matches('orders',identity)
    from data_agent.agent.execution_authorization import require_tool_permission
    require_tool_permission(loop,'preview_data',{'name':'orders'})
    pd.testing.assert_frame_equal(loop.context.workspace.get('orders'),original)


@pytest.mark.parametrize('batched',[True,False])
@pytest.mark.parametrize('recover',[False,True])
def test_failed_real_predecessor_keeps_independent_result_and_allows_owned_repair(engine,monkeypatch,batched,recover):
    from functools import wraps
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_execution_binding
    from tests.support.publication_inputs import read_original_frame
    loop,_=engine
    seed(loop)
    original=read_original_frame(loop,'orders')
    identity=deepcopy(loop.context.workspace._publication_data_identity('orders'))
    entered=[]
    for name in ('transform_data','derive_field','describe_dataset'):
        definition=registry.get(name)
        def observe(producer,tool):
            @wraps(producer)
            def invoke(*args,**kwargs):
                entered.append((tool,deepcopy(kwargs)))
                return producer(*args,**kwargs)
            return invoke
        monkeypatch.setattr(definition,'func',observe(definition.func,name))
    chain=[('transform_data',{'name':'orders','operation':'filter','condition':'amount > 10','save_as':'selected'}),
        ('derive_field',{'name':'selected','field_name':'scaled','expression':'amount * 2'}),
        ('describe_dataset',{'name':'selected_scaled','record_count':True,'sum_columns':['scaled']})]
    independent=('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
    broken_chain=deepcopy(chain)
    broken_chain[0][1]['condition']='amount > "ten"'
    actions=[*broken_chain,independent]
    if recover:actions.extend(chain)
    actions.append(deepcopy(independent))
    model,result=run(loop,'筛选orders中amount大于10的记录，乘2后报告scaled合计；独立交付源表记录数，保留源表。',
        actions,partial=not recover,batch_actions=batched,
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'},
                         {'kind':'claim','tool':'describe_dataset','dataset':'selected_scaled','statistic':'sum','metric':'scaled'}], authorization_permissions='all')
    state=loop.context.analysis_state
    assert len(model.authorization_requests)==1
    assert len(model.audit_requests)==1 and len(state.accepted_answers)==1,result
    answer=read_answer(loop.session_id,state.accepted_answers[0])
    assert [r['status'] for r in answer['requirement_outcomes']]==['answered' if recover else 'partial']
    assert any(c['value']==12 and c['target'].get('dataset')=='orders'
        and c['target'].get('statistic')=='rows' for c in answer['source_snapshot']['claims'])
    assert [(name,args.get('name')) for name,args in entered]==[
        ('transform_data','orders'),('describe_dataset','orders'),
        *([('transform_data','orders'),('derive_field','selected'),('describe_dataset','selected_scaled')] if recover else [])]
    receipts=[r for r in state.tool_receipts if r['tool_name'] in {'transform_data','derive_field','describe_dataset'}]
    assert len(receipts)==(4 if recover else 1)
    assert len({r['request_requirement_id'] for r in receipts})==1
    assert all(load_execution_binding(loop.context,r)['method']==r['tool_name'] for r in receipts)
    blocked=[m for m in loop.messages if m.get('role')=='tool'
        and m.get('tool_issue',{}).get('code')=='execution_not_authorized']
    assert len(blocked)==2 and {m['name'] for m in blocked}=={'derive_field','describe_dataset'}
    assert sum('already_executed' in m.get('content','') for m in loop.messages if m.get('role')=='tool')==1
    failure,=[m['tool_issue'] for m in loop.messages if m.get('role')=='tool'
        and m.get('name')=='transform_data' and m.get('tool_issue')]
    assert {k:failure[k] for k in ('code','phase','fault_scope','recoverability')}=={
        'code':'invalid_parameter','phase':'execution','fault_scope':'call','recoverability':'correct_proposal'}
    pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),original)
    assert loop.context.workspace._receipt_identity_matches('orders',identity)
    if recover:
        assert read_original_frame(loop,'selected_scaled')['scaled'].tolist()==[40]*6
        assert any(c['value']==240 and c['target'].get('metric')=='scaled'
            and c['target'].get('statistic')=='sum' for c in answer['source_snapshot']['claims'])
    else:
        assert not loop.context.workspace._publication_dataset_exists('selected')
        assert not loop.context.workspace._publication_dataset_exists('selected_scaled')
        assert not any(c['target'].get('metric')=='scaled' for c in answer['source_snapshot']['claims'])


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('cite_incomplete',[False,True])
def test_operation_support_cannot_borrow_complete_auxiliary_effect(engine,route,cite_incomplete):
    from tests.support.publication_runtime import native_tool_receipt,kernel_request_frame
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.live_review import require_obligation_checks
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[1.,None],'text':['a',None]}));seed(loop)
    kernel_request_frame(loop,['start_analysis'],'分析 orders；先均值填充amount单列，再尝试全列均值清洗，保留源表与两个独立效果。')
    loop.auxiliary_llm_client=FixedAuthorizationClient(permitted=('start_analysis','clean_data','preview_data'))
    authorize_once(loop,proposed=[
        ToolCall('auxiliary_clean','clean_data',{'name':'orders','columns':'amount','missing_strategy':'fill_mean','fill_value':'0'}),
        ToolCall('incomplete_clean','clean_data',{'name':'orders','missing_strategy':'fill_mean','fill_value':'0'})])
    rid,started=native_tool_receipt(loop,route,'start_analysis',{'datasets':['orders']})
    assert rid and started['status']=='started'
    auxiliary_id,auxiliary=native_tool_receipt(loop,route,'clean_data',{'name':'orders','columns':'amount','missing_strategy':'fill_mean','fill_value':'0'})
    assert auxiliary_id
    rid,cleaned=native_tool_receipt(loop,route,'clean_data',{'name':'orders','missing_strategy':'fill_mean','fill_value':'0'})
    assert rid
    *_,effects=collect_products(loop.context.analysis_state,loop.session_id)
    registration=next(e for e in effects if e['receipt_id']==auxiliary_id)
    cleaning=next(e for e in effects if e['receipt_id']==rid)
    assert not registration.get('completion_gap') and cleaning['completion_gap']['status']=='evidence_insufficient'
    from data_agent.agent.execution_authorization import require_tool_permission
    require_tool_permission(loop,'preview_data',{'name':cleaning['object']['name']})
    assert len(loop.auxiliary_llm_client.requests)==1
    derived=loop.context.workspace.get(cleaning['object']['name'])
    assert derived['amount'].tolist()==[1.,1.] and derived['text'].isna().sum()==1
    original=('按均值策略清洗全部列；amount单列成功不能代替仍未完成的全列清洗效果。'
        if cite_incomplete else '仅交付amount单列的均值填充效果，其他列不在本项范围。')
    support=[registration['id']]+([cleaning['id']] if cite_incomplete else [])
    part={'kind':'request','text':original,'support_refs':support,
          'requirement_ids':['cleaning_original'],'claim_refs':[],'review_claim_refs':[]}
    decision={'disposition':'accept','obligation_checks':[{'source':{'start':0,'end':len(original)},
        'kind':'operation','outcome':'satisfied','support_refs':support,'reason':'Controlled shared support counterexample.'}]}
    request={'claims':[],'requirements':[{'id':'cleaning_original','claim_ids':[]}],
             'answer_context':{'effects':effects}}
    if cite_incomplete:
        with pytest.raises(ContractError,match='必要操作'):
            require_obligation_checks(request,part,decision,{}, {})
    else:
        # A separate completed operation may still be reviewed on its own;
        # an optional, uncited gap never expands the original obligation.
        require_obligation_checks(request,part,decision,{}, {})


@pytest.mark.parametrize('route',['sync','stream'])
@pytest.mark.parametrize('selection', ['new_business', 'continue', 'new_question',
    'new_business_other_source', 'new_business_source_changed'])
def test_pending_confirmation_is_owned_by_selected_original_business(engine,monkeypatch,tmp_path,route,selection):
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent import loop as module
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.web.app import create_app
    loop,cfg=engine;seed(loop);monkeypatch.setattr(module,'_interaction_mode','web')
    disjoint = selection in {'new_business_other_source', 'new_business_source_changed'}
    other_name = 'other_orders' if disjoint else 'orders'
    if disjoint:
        from data_agent.tools.data_io import _record_trust_workflow

        other = loop.context.workspace.get('orders').copy()
        other['amount'] *= 2
        from tests.support.publication_inputs import persist_original_data
        persist_original_data(loop,other_name,other)
        _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state,
            dataset=other_name, df=other, applied=[], needs_confirm=[], quality={},
            interpretation_data={}, detail_path='')
    original_text = '分析orders的amount变化，窗口由我选择。'
    reasoning = '  exact A reasoning before the card\nΩ  '

    class InterludeAuthor(PublicModel):
        model_id = 'openai/glm-5.3'

        def chat(self, *args, **kwargs):
            response = super().chat(*args, **kwargs)
            if self.content == original_text and any(c.name == 'start_analysis' for c in response.tool_calls):
                response.reasoning_content = reasoning
            return response

    def turn(text,actions,proposal=None):
        model=InterludeAuthor(actions,batch_actions=True, authorization_permissions='all')
        model.content=text
        if text!=original_text and selection.startswith('new_business'):
            model.product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':other_name,'statistic':'rows'}]
        if disjoint and text != original_text:
            model.dataset = other_name
            model.authorization_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['business_change','inspection','description'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in [other_name]],
        'operations':['business_change','inspection','description'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
        model.necessary_scope_proposal=deepcopy(proposal)
        from data_agent.tools.registry import registry
        for name,arguments in model.actions:assert not registry.get(name).argument_errors(arguments)
        loop.client=loop.auxiliary_llm_client=model
        declare_review_original(loop,original=text)
        result=loop.run_turn_structured(text) if route=='sync' else list(loop.stream_turn(text))
        return model,result
    def is_suspended(result):
        return isinstance(result,SuspendedForConfirmation) if route=='sync' else any(e['type']=='suspended' for e in result)
    question={'question':'原业务按哪两个窗口比较？','options':[{'label':'前六日与后六日','value':'split6'},{'label':'暂不确定','value':'unknown'}],
        'confirmation_type':'time_window','blocking_reason':'原业务的比较窗口由用户选择。'}
    initial_author,initial=turn(original_text,[
        ('start_analysis',{'datasets':['orders']}),('ask_user_question',question)],proposal={'choices':[
            {'value':'split6','label':'前六日与后六日',
             'results':[{'source_ref':'$original_message','meaning':'比较orders的amount前后六日变化',
                'scope':{'datasets':['orders'],'metrics':['amount'],'parameters':{
                    'period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12'}}}],
             'explicit_limit_refs':['$original_message']}]})
    assert is_suspended(initial)
    service=confirmation_runtime.confirmation_service(loop);old=service.checkpoint(loop.session_id);before=deepcopy(old.to_dict())
    old_owner=loop.context.analysis_state.active_business_requirement_id
    if selection=='continue':
        actions=[('continue_analysis',{}),('compare_periods',{'name':'orders','date_col':'day','metrics':'amount',
            'period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12'})]
        text='继续原业务的amount比较。'
    elif selection.startswith('new_business'):
        actions=[('start_analysis',{'datasets':[other_name]}),
                 ('describe_dataset',{'name':other_name,'record_count':True,'sum_columns':[]})]
        text=f'新建独立业务，仅报告{other_name}真实记录数。'
    else:
        actions=[('start_analysis',{'datasets':['orders']}),('ask_user_question',{
            'question':'新业务计算记录数还是amount合计？','options':[{'label':'记录数','value':'rows'},{'label':'amount合计','value':'amount_sum'}],
            'confirmation_type':'metric_scope','blocking_reason':'新业务统计口径由用户选择。'})]
        text='新建独立业务，记录数或amount合计由我选择。'
    proposal=({'choices':[
        {'value':'rows','label':'记录数','results':[{'source_ref':'$original_message','meaning':'orders全表记录数',
            'scope':{'datasets':['orders'],'quantity':'rows'}}],'explicit_limit_refs':[]},
        {'value':'amount_sum','label':'amount合计','results':[{'source_ref':'$original_message','meaning':'orders的amount合计',
            'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}],'explicit_limit_refs':[]}]}
        if selection=='new_question' else None)
    model,result=turn(text,actions,proposal=proposal)
    assert actions[0][0] in model.calls, 'The original business transaction must run before an old card can gate this new request.'
    assert service.get(loop.session_id,old.confirmation_id).to_dict()==before
    state=loop.context.analysis_state
    if selection=='continue':
        assert is_suspended(result) and state.active_business_requirement_id==old_owner
        assert not any(r['tool_name']=='compare_periods' for r in state.tool_receipts)
        expected=old.confirmation_id
    elif selection.startswith('new_business'):
        assert not is_suspended(result) and state.active_business_requirement_id!=old_owner
        assert any(r['tool_name']=='describe_dataset' for r in state.tool_receipts)
        assert loop._accepted_answer['requirement_outcomes'][-1]['status']=='answered'
        expected=None
    else:
        assert is_suspended(result) and state.active_business_requirement_id!=old_owner
        current=[r for r in service._store(loop.session_id).load_records().values() if r.confirmation_id!=old.confirmation_id]
        assert len(current)==1 and current[0].status==ConfirmationStatus.SUSPENDED
        expected=current[0].confirmation_id
    # Cold session projection must apply the same original-request ownership.
    with create_app().test_client() as http:
        response=http.get('/api/sessions/'+loop.session_id);assert response.status_code==200
        active=response.get_json()['active_confirmation']
    assert (active['confirmation_id'] if active else None)==expected
    if selection!='continue':
        from data_agent.agent.confirmation.service import ConfirmationVersionConflict
        original_tracking=deepcopy(loop._continuation_tracking())
        current_business=state.active_business_requirement_id
        original_calls=list(model.calls)
        suspension=confirmation_runtime.load_suspension(loop, old.confirmation_id)
        with pytest.raises(ConfirmationVersionConflict):
            confirmation_runtime.resolve_confirmation(loop, suspension,'split6',expected_version=old.version,idempotency_key='wrong_business')
        assert state.active_business_requirement_id==current_business
        assert loop._continuation_tracking()==original_tracking and model.calls==original_calls
        assert service.get(loop.session_id,old.confirmation_id).to_dict()==before
    if selection.startswith('new_business'):
        from concurrent.futures import ThreadPoolExecutor
        from types import SimpleNamespace
        from data_agent.agent.compact import CompactState, compact_history
        from data_agent.agent.publication.accepted_answers import read_answer
        from data_agent.llm.client import Response
        from data_agent.session.history import load_canonical_history, save_session
        from data_agent.web.agent_manager import AgentManager
        from tests.test_n2_multiturn_context import fixed_client

        latest, = deepcopy(state.accepted_answers)
        latest_bytes = (cfg.sessions_resolved / loop.session_id / latest['path']).read_bytes()
        if disjoint:
            scope = loop.context.workspace_scope
            assert scope.phase == 'execution'
            # The new request's actual C14 scope owns only its selected source.
            from data_agent.agent.request_context import current_request_root
            current_root=current_request_root(state,loop.messages)
            permission=current_root['execution_authorization']
            assert permission['business_scope']['decision']=='allow'
            assert [source['source_ref'] for source in permission['business_scope']['sources']]==[other_name]
            assert 'orders' not in scope.allowed_datasets
            original_root = next(r for r in state.answer_requirements if r['id'] == old_owner)
            assert not any(r['tool_name']=='compare_periods' and r.get('request_requirement_id')==old_owner for r in state.tool_receipts)
            frozen = old.resolution_params['necessary_scope_binding']['objects']['orders']
            assert loop.context.workspace._publication_persisted_identity_matches('orders', frozen)
        if selection == 'new_business_source_changed':
            from data_agent.session.workspace import Workspace

            changed = Workspace()
            changed.add('orders', other)
            assert changed.get_data_identity('orders') != frozen
            assert changed.persist_dataset(loop.session_id, 'orders')
            changed.save_meta(loop.session_id, ['orders'])
            assert not loop.context.workspace._publication_persisted_identity_matches('orders', frozen)
        if route == 'stream':
            compacted = compact_history(loop.session_id,
                SimpleNamespace(chat=lambda **kw: Response(text='Earlier analysis and its unanswered card.')),
                loop.messages, CompactState())
            assert compacted[0].get('canonical_transcript'), compacted
            save_session(compacted, loop.session_id, merge_protect=False)
            assert all(m.get('content') != original_text for m in load_canonical_history(loop.session_id).messages)

        requests = []
        resumed = PublicModel([('compare_periods', {'name': 'orders', 'date_col': 'day', 'metrics': 'amount',
            'period_a': '2026-09-01~2026-09-06', 'period_b': '2026-09-07~2026-09-12'})],
            batch_actions=True, authorization_permissions='all')
        resumed.content = original_text
        client = fixed_client(resumed, requests, model_id='openai/glm-5.3')

        def cold_resume():
            cold = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=lambda: client).get_or_create(
                session_id=loop.session_id)
            args = (old.confirmation_id, 'split6')
            kwargs = {'expected_version': old.version, 'idempotency_key': 'typed-a-after-b'}
            if selection == 'new_business_source_changed':
                if route == 'stream':
                    list(cold.resume_turn_streaming(*args, **kwargs))
                else:
                    cold.resume_turn(*args, **kwargs)
                return cold.context.analysis_state
            if route == 'stream':
                result = list(cold.resume_turn_streaming(*args, **kwargs))
                assert any(e['type'] == 'text_delta' for e in result), result
                calls = len(requests)
                closed = service.get(loop.session_id, old.confirmation_id).to_dict()
                replay = list(cold.resume_turn_streaming(*args, **kwargs))
                assert any(e['type'] == 'text_delta' for e in replay), replay
            else:
                result = cold.resume_turn(*args, **kwargs)
                calls = len(requests)
                closed = service.get(loop.session_id, old.confirmation_id).to_dict()
                replay = cold.resume_turn(*args, **kwargs)
                assert result.content == replay.content
            assert len(requests) == calls
            assert service.get(loop.session_id, old.confirmation_id).to_dict() == closed
            return cold.context.analysis_state

        with ThreadPoolExecutor(max_workers=1) as executor:
            restored = executor.submit(cold_resume).result()
        actual = service.get(loop.session_id, old.confirmation_id)
        if selection == 'new_business_source_changed':
            assert actual.status == ConfirmationStatus.EXPIRED and actual.response is None and not actual.response_id
            assert not requests
            assert not any(r['tool_name'] == 'compare_periods' for r in restored.tool_receipts)
            assert restored.accepted_answers == [latest]
            assert (cfg.sessions_resolved / loop.session_id / latest['path']).read_bytes() == latest_bytes
            return
        assert actual.status == ConfirmationStatus.RESOLVED and actual.response_id == 'typed-a-after-b'
        assert actual.version > old.version and actual.response == 'split6'
        assert [r['tool_name'] for r in restored.tool_receipts].count('compare_periods') == 1
        assert restored.accepted_answers[0] == latest
        assert (cfg.sessions_resolved / loop.session_id / latest['path']).read_bytes() == latest_bytes
        final = read_answer(loop.session_id, restored.accepted_answers[-1])
        assert any(r['source_request'] == original_text for r in final['source_snapshot']['requirements'])
        authorizations=[r for r in requests if r['purpose'] == 'execution_authorization']
        assert len(initial_author.authorization_requests)+len(authorizations)==1
        original = (initial_author.authorization_requests[0] if initial_author.authorization_requests else
            json.loads(authorizations[0]['messages'][-1]['content']))
        assert original['current_request']['text'] == original_text
        original_root = next(r for r in restored.answer_requirements if r['id'] == old_owner)
        assert original['binding']['request_id'] == original_root['source_message_ref']
        comparison, = [r for r in restored.tool_receipts if r['tool_name']=='compare_periods']
        assert comparison['arguments']['name']=='orders'
        from data_agent.agent.publication.facts import load_execution_binding
        from data_agent.agent.context import use_agent_context
        # The resumed physical calculation uses the original once-only scope.
        assert comparison['execution_authorization_ref']==original_root['execution_authorization']['request_ref']
        main = next(r for r in requests if r['purpose'] == 'main')
        reasoning_row, = [m for m in main['messages'] if m.get('reasoning_content') == reasoning]
        for call in reasoning_row['tool_calls']:
            assert any(m.get('tool_call_id') == call['id'] for m in main['messages'])
        (tmp_path / 'resume-a-actual-sdk.json').write_text(json.dumps(requests, ensure_ascii=False), encoding='utf-8')


@pytest.mark.parametrize('route', ['sync', 'stream'])
def test_optional_unverifiable_products_do_not_expand_or_misattribute_original_obligations(engine, route):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    seed(loop)
    count = len(loop.context.workspace.get('orders'))
    assert count == 12
    state = loop.context.analysis_state
    original = deepcopy(state.cleaning_logs[-1])
    original_path = __import__('pathlib').Path(original['artifact_path'])
    original_bytes = original_path.read_bytes()
    state.cleaning_logs[-1]['artifact_path'] = str(cfg.sessions_resolved / loop.session_id / 'tool_outputs' / 'unavailable-original.json')
    state.save()
    text = '只交付orders全表记录数；附带比较不能扩大原必要结果。'
    actions = [('start_analysis', {'datasets': ['orders'], **{}}), ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}), ('compare_periods', {'name': 'orders', 'date_col': 'day', 'metrics': 'amount', 'period_a': '2026-09-01~2026-09-06', 'period_b': '2026-09-07~2026-09-12'})]
    model = PublicModel(actions, partial=False, authorization_permissions='all')
    model.product_filters = [{'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'orders', 'statistic': 'rows'}]
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop, original=text)
    result = loop.run_turn_structured(text) if route == 'sync' else list(loop.stream_turn(text))
    assert state.accepted_answers, (result, loop.messages[-4:])
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    current, = [r for r in answer['source_snapshot']['requirements'] if r.get('source_request') == text]
    assert next((o['status'] for o in answer['requirement_outcomes'] if o['requirement_id'] == current['id'])) == 'answered', answer['requirement_outcomes']
    selected = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert [c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in selected] == [count]
    assert not any((c.get('target', {}).get('tool') == 'compare_periods' for c in answer['source_snapshot']['claims']))
    assert original_path.read_bytes() == original_bytes


from tests.support.publication_runtime import AppClient, declare_review_original
from tests.test_trusted_publication_semantics import engine as core_engine

def test_actual_data_operation_uses_current_selection_without_registering_its_goal(core_engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.workspace import _read_persisted_snapshot
    loop,cfg=core_engine
    original='从 orders 派生 double 字段，值为 amount 的两倍。'
    author=_NativeProductModel('',None,'derive_field',{'name':'orders','field_name':'double','expression':'amount*2'},[],
        product_filters=[{'kind':'effect','action':'derive_field'}], authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['requirement_outcomes']
    effects={t['ref'] for t in answer['render_trace'] if t['kind']=='effect' and t['disposition']=='accepted'}
    assert any(e['id'] in effects and e['action']=='derive_field' for e in answer['source_snapshot']['effects'])
    saved=_read_persisted_snapshot(loop.session_id,'orders_double',sessions_root=cfg.sessions_resolved)
    assert saved is not None and saved[1]['double'].tolist()==[20]*6+[40]*6
    assert 'start_analysis' not in author.calls and len(author.authorization_requests)==1


def test_plain_full_profile_delivers_complete_real_products_with_current_selection(core_engine):
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('original_complete_profile'):
        from tests.test_native_business_contracts import run, seed
        from data_agent.agent.publication.accepted_answers import read_answer
        loop, _ = core_engine
        seed(loop)
        from tests.support.publication_runtime import _NativeProductModel, declare_review_original
        original = '完整交付orders当前描述性概况与实际限制。'
        author = _NativeProductModel('', None, None, None, [], terminal_content=[], product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'orders'}], expected_root_kind='result', expected_result_available=True, authorization_permissions='all')
        author.actions = [('describe_dataset', {'name': 'orders'})]
        loop.client = loop.auxiliary_llm_client = author
        declare_review_original(loop, original=original)
        loop.run_turn_structured(original)
        state = loop.context.analysis_state
        actual, = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
        assert actual['execution_deliveries'] == [] and actual['arguments'] == {'name': 'orders'}
        assert not hasattr(state, 'analysis_plan') and all((r['tool_name'] != 'start_analysis' for r in state.tool_receipts))
        answer = read_answer(loop.session_id, state.accepted_answers[-1])
        kept = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
        values = {c['target'].get('statistic'): c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in kept and c['target'].get('metric') == 'amount'}
        assert values['sum'] == 180 and values['mean'] == 15 and (values['min'] == 10) and (values['max'] == 20)
        assert any((c['id'] in kept and c['target'].get('statistic') == 'rows' and (c['value'] == 12) for c in answer['source_snapshot']['claims']))
        assert all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
        assert len(author.authorization_requests) == len(author.audit_requests) == 1



import re

QUESTION = '报告orders的amount原合计，并导出本次已保存报告。'


def test_same_question_total_is_not_narrowed_by_the_export_clause(engine):
    loop, cfg = engine
    seed(loop)
    model, result = run(loop, QUESTION, [('start_analysis', {'datasets': ['orders'], 'obligations': [{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}]}), ('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})], partial=True, authorization_permissions='all')
    assert '180' in str(getattr(result, 'content', '')), getattr(result, 'content', '')
    from data_agent.agent.publication.accepted_answers import read_answer
    reference = loop.context.analysis_state.accepted_answers[-1]
    answer = read_answer(loop.session_id, reference)
    assert '180' in answer['body'], answer['body']
    obligations = [origin['delivery'] for root in loop.context.analysis_state.answer_requirements for origin in root.get('request_obligations', ())]
    assert any((delivery['scope'] == {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'} for delivery in obligations))
    assert all((not delivery['scope'].get('parameters') for delivery in obligations))
    assert model is not None and cfg is not None
    assert not any(r['tool_name']=='export_conversation' for r in loop.context.analysis_state.tool_receipts)


@pytest.mark.parametrize('position', ['before', 'after'])
def test_retired_export_clause_preserves_the_original_date_and_saved_ten(engine, position):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop, cfg = engine
    seed(loop)
    limit = '只统计 2026-09-01 当天的记录'
    export = '并导出本次已保存报告'
    question = '报告orders的amount原合计，' + '，'.join([limit, export] if position == 'before' else [export, limit]) + '。'
    actions = [('start_analysis', {'datasets': ['orders'], 'obligations': [{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum', 'parameters': {'start_date': '2026-09-01', 'end_date': '2026-09-01', 'filters': {'date_column': 'day'}}}}]}), ('transform_data', {'name': 'orders', 'operation': 'filter', 'condition': "day >= '2026-09-01' and day <= '2026-09-01'", 'save_as': 'day_one'}), ('describe_dataset', {'name': 'day_one', 'record_count': False, 'sum_columns': ['amount']})]
    from tests.test_native_business_contracts import PublicModel
    author = PublicModel(actions, batch_actions=True, partial=True, authorization_permissions='all')
    author.content = question
    author.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=question)
    result = loop.run_turn_structured(question)
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    from tests.support.publication_runtime import published_refs
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    sums = [c for c in shown if c.get('target', {}).get('statistic') == 'sum']
    assert sums and {c['value'] for c in sums} == {10}, (result, answer)
    assert not any((c['value'] == 180 for c in sums))

    assert not any(r['tool_name']=='export_conversation' for r in loop.context.analysis_state.tool_receipts)


@pytest.mark.parametrize('suffix', ['并导出本次已保存报告，只统计 2026-09-01 当天的记录', '不要导出，只统计 2026-09-01 当天的记录', '并导出本次已保存报告，只统计 2026-09-01 当天的记录，只保留已支付记录', '并导出本次已保存报告，另计算cost合计'])
def test_unbound_action_or_additional_limits_never_erase_the_suffix(engine, suffix):
    loop, _ = engine
    original = '报告orders的amount原合计，' + suffix
    seed(loop)
    model, result = run(loop, original, [('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})], authorized_sources=[], partial=True, authorization_permissions='all')
    assert model.authorization_requests[0]['current_request']['text'] == original
    assert len(model.audit_requests) == 1 and any((original in part['text'] for part in model.audit_requests[0]['parts'].values() if part['kind'] == 'request'))
    assert not any((row['tool_name'] == 'describe_dataset' for row in loop.context.analysis_state.tool_receipts))


def test_explanation_does_not_discard_later_scope_or_another_measurement(engine):
    loop, _ = engine
    original = '报告orders的amount原合计，说明单位未知，只统计 2026-09-01 当天的记录。'
    seed(loop)
    model, result = run(loop, original, [('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})], authorized_source_limits={'orders': {'row_scope': {'start_date': '2026-09-01', 'end_date': '2026-09-01', 'filters': {'date_column': 'day'}}}}, partial=True, authorization_permissions='all')
    assert model.authorization_requests[0]['current_request']['text'] == original
    assert not any((row['tool_name'] == 'describe_dataset' for row in loop.context.analysis_state.tool_receipts))
    assert len(model.audit_requests) == 1 and any((original in part['text'] for part in model.audit_requests[0]['parts'].values() if part['kind'] == 'request'))


def test_complete_trailing_explanation_preserves_plain_measurement(engine):
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    loop, _ = engine
    persist_original_data(loop, 'orders', pd.DataFrame({'amount': [10, 20], '和平金额': [40, 50]}))
    originals = ['记录数并说明解释和限制', 'amount原合计，并说明仍未核验的口径', '报告orders的和平金额合计']
    expected = [('rows', None, 2), ('sum', 'amount', 30), ('sum', '和平金额', 90)]
    for original, (statistic, metric, value) in zip(originals, expected):
        model, result = run(loop, original, [('describe_dataset', {'name': 'orders', 'record_count': statistic == 'rows', 'sum_columns': [metric] if metric else []})], product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders',
            'statistic':statistic,**({'metric':metric} if metric else {})}],authorization_permissions='all')
        answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
        visible = published_refs(answer, 'claim')
        assert any((c['id'] in visible and c['value'] == value and (c['target'].get('statistic') == statistic) and (c['target'].get('metric') == metric) for c in answer['source_snapshot']['claims']))
        assert len(model.authorization_requests) == 1


@pytest.mark.parametrize('operand,quantities', [('记录数', ['rows']), ('amount合计和记录数', ['sum', 'rows']), ('amount合计及记录数', ['sum', 'rows'])])
def test_explanation_conjunction_is_not_a_new_calculation(engine, operand, quantities):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    loop, _ = engine
    seed(loop)
    original = '报告orders的' + operand + '并说明解释和限制'
    model, result = run(loop, original, [('describe_dataset', {'name': 'orders', 'record_count': 'rows' in quantities, 'sum_columns': ['amount'] if 'sum' in quantities else []})], product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders',
        'statistic':quantity,**({'metric':'amount'} if quantity=='sum' else {})} for quantity in quantities],authorization_permissions='all')
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert len(receipts) == 1 and len(model.authorization_requests) == 1
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    refs = published_refs(answer, 'claim')
    actual = {c['target']['statistic']: c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in refs and c['target'].get('statistic') in {'rows', 'sum'}}
    assert actual == {key: value for key, value in [('rows', 12), ('sum', 180)] if key in quantities}


def test_joint_measurement_with_explanation_keeps_the_real_local_first_answer(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    loop, _ = engine
    seed(loop)
    model, _ = run(loop, '报告orders的amount合计和记录数并说明解释和限制', [('start_analysis', {'datasets': ['orders']}), ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})], product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':quantity}
        for quantity in ('rows','sum')],authorization_permissions='all')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'sum'} == {180}
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'rows'} == {12}
    assert len(model.authorization_requests) == len(model.audit_requests) == 1
    assert all((o['status'] == 'answered' for o in answer['requirement_outcomes']))


@pytest.mark.parametrize('quotes', [('`', '`'), ('“', '”'), ('"', '"')])
def test_quoted_measurement_field_cannot_authorize_its_parts(engine, quotes):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    loop, _ = engine
    frame = pd.DataFrame({'A': [1.0, 2.0], 'B': [3.0, 4.0], 'A合计和B': [5.0, 6.0]})
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop, 'orders', frame)
    quote = '报告orders的' + quotes[0] + 'A合计和B' + quotes[1] + '合计'
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.tools.registry import registry
    domain = registry.get('describe_dataset').execution_domain
    scope = {'decision': 'allow', 'businesses': [], 'sources': [{'source_ref': _source_name, 'operations': [domain], 'fields': ['A合计和B'], 'row_scope': None, 'allow_derived': False} for _source_name in ['orders']], 'operations': [domain], 'parameter_limits': [], 'method_limits': [{'operation': domain, 'methods': ['describe_dataset']}], 'files': [], 'answer_refs': [], 'output_limits': []}
    native_operation_request(loop, quote, ['describe_dataset'])
    authorize_existing_request(loop, proposed=[ToolCall('quoted_column', 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': [frame.columns[0]]})], permitted=('describe_dataset',), business_scope=scope)
    for column in frame.columns:
        rid, result = native_tool_receipt(loop, 'registry', 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': [column]})
        assert bool(rid) == (column == 'A合计和B'), result
        if column == 'A合计和B':
            assert next((r for r in result['field_statistics'] if r['name'] == column))['stats']['sum'] == 11
        else:
            assert result['error_type'] == 'execution_not_authorized'
    expanded = quote + '和' + quotes[0] + 'A' + quotes[1] + '合计'
    native_operation_request(loop, expanded, ['describe_dataset'])
    scope['sources'][0]['fields'] = ['A合计和B', 'A']
    authorize_existing_request(loop, proposed=[ToolCall('literal_column', 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['A']})], permitted=('describe_dataset',), business_scope=scope)
    for column in ['A', 'B']:
        rid, result = native_tool_receipt(loop, 'registry', 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': [column]})
        assert bool(rid) == (column == 'A'), result
    unclosed = '报告orders的' + quotes[0] + 'A合计和B合计'
    native_operation_request(loop, unclosed, ['describe_dataset'])
    args = {'name': 'orders', 'record_count': False, 'sum_columns': ['A']}
    author = authorize_existing_request(loop, permitted='none', proposed=[ToolCall('opaque_original', 'describe_dataset', args)])
    denied, error = native_tool_receipt(loop, 'registry', 'describe_dataset', args)
    assert not denied and error['error_type'] == 'execution_not_authorized'
    assert author.requests[0]['current_request']['text'] == unclosed


@pytest.mark.parametrize('quotes', [('`', '`'), ('“', '”'), ('"', '"')])
def test_quoted_measurement_keeps_the_real_column_in_the_saved_answer(engine, tmp_path, quotes):
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    from tests.support.slice3_publication import _joint_http_answer
    question = '加载附件将其命名为orders；报告orders的' + quotes[0] + 'A合计和B' + quotes[1] + '合计。'
    model = _NativeProductModel(question, 'orders', 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['A合计和B']}, [], product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders',
        'statistic':'sum','metric':'A合计和B'}],authorization_permissions='all')
    loop, answer = _joint_http_answer(engine, tmp_path, model, ['orders'], [pd.DataFrame({'A': [1.0, 2.0], 'B': [3.0, 4.0], 'A合计和B': [5.0, 6.0]})], 'literal_column')
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    sums = [c for c in shown if c['target'].get('statistic') == 'sum']
    assert [(c['target']['metric'], c['value']) for c in sums] == [('A合计和B', 11)]
    assert len(model.audit_requests) == len(model.authorization_requests) == 1


@pytest.mark.parametrize('suffix', ['，只统计2026-09-01', '，只统计2026-09-01，只保留已支付记录', '只统计2026-09-01'])
def test_joint_measurement_limit_never_grants_an_unbounded_sibling(engine, suffix):
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    loop, _ = engine
    seed(loop)
    original = '报告orders的amount合计和记录数' + suffix
    identity = loop.context.workspace._publication_data_identity('orders')
    native_operation_request(loop, original, ['describe_dataset'])
    args = {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}
    author = authorize_existing_request(loop, permitted='none' if '已支付' in suffix else ('describe_dataset',), proposed=[ToolCall('bounded_original', 'describe_dataset', args)], source_limits={'orders': {'row_scope': {'start_date': '2026-09-01', 'end_date': '2026-09-01', 'filters': {'date_column': 'day'}}}} if '已支付' not in suffix else None)
    before = list(loop.context.analysis_state.tool_receipts)
    rid, result = native_tool_receipt(loop, 'registry', 'describe_dataset', args)
    assert not rid and result['error_type'] == 'execution_not_authorized', result
    assert loop.context.analysis_state.tool_receipts == before
    assert loop.context.workspace._publication_data_identity('orders') == identity
    assert author.requests[0]['current_request']['text'] == original


@pytest.mark.parametrize('filtered', [False, True])
def test_joint_day_measurements_keep_original_scope_and_saved_answer(engine, tmp_path, filtered):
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
        actions.append(('transform_data', {'name': 'orders', 'operation': 'filter', 'condition': "day >= '2026-09-01' and day <= '2026-09-01'", 'save_as': 'day_one'}))
    actions.extend([('describe_dataset', {'name': 'day_one' if filtered else 'orders', 'record_count': True, 'sum_columns': ['amount']})])
    window = {'start_date': '2026-09-01', 'end_date': '2026-09-01', 'filters': {'date_column': 'day'}}
    actions[0][1]['obligations'] = [{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': quantity, **({'metrics': ['amount']} if quantity == 'sum' else {}), 'parameters': window}} for quantity in ('sum', 'rows')]
    model = PublicModel(actions, batch_actions=True, partial=True, authorization_permissions='all')
    model.content = question
    notice='会话报告导出不可用；本轮只交付所选日期的金额合计和记录数。'
    model.terminal_content=[{'purpose':'limitation','text':notice}]
    model.review_texts.add(notice)
    model.authorization_source_limits = {'orders': {'row_scope': window}}
    model.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop, original=question)
    result = loop.run_turn_structured(question)
    state = loop.context.analysis_state
    answers = [read_answer(loop.session_id, ref) for ref in state.accepted_answers]
    (tmp_path / 'joint-day-scope.json').write_text(json.dumps(dict(question=question, filtered=filtered, answers=answers, calls=model.calls, receipts=state.tool_receipts, result=result.content, Provider=0), ensure_ascii=False), encoding='utf-8')
    if not filtered:
        assert not any((r['tool_name'] == 'describe_dataset' for r in state.tool_receipts))
        assert not any((c['value'] == 180 for aa in answers for c in aa['source_snapshot']['claims']))
        return
    answer, = answers
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'sum'} == {10}
    assert {c['value'] for c in shown if c['target'].get('statistic') == 'rows'} == {1}
    assert all(o['status']=='partial' for o in answer['requirement_outcomes'])
    assert notice in answer['body']
    assert not any(r['tool_name']=='export_conversation' for r in state.tool_receipts)

    assert not any(r['tool_name']=='export_conversation' for r in loop.context.analysis_state.tool_receipts)


@pytest.mark.parametrize('recovery', ['shell_B', 'part_repair'])
def test_original_total_survives_once_review_recovery_with_retired_document_request(engine, recovery):
    import json
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.support.publication_runtime import _NativeProductModel, is_publication_review, public_product_slots
    from tests.support.execution_authorization import is_authorization_request
    from tests.support.native_publication_cases import _operation_spec
    loop, cfg = engine
    seed(loop)
    args = {'name':'orders','record_count':False,'sum_columns':['amount']}
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}
    method = 'The original total is retained. Conversation document export is unavailable; that requested subitem was not delivered.'

    class Author(_NativeProductModel):

        def __init__(self):
            super().__init__(QUESTION,'orders','describe_dataset',args,[declaration],review_original=QUESTION,expected_result_available=False,authorization_permissions=('describe_dataset','tool_search'))
            self.review_texts = {method}
            self.terminals = 0

        def chat(self, messages, system='', **kwargs):
            if is_authorization_request(kwargs.get('tools')) or is_publication_review(system) or self.actions:
                return super().chat(messages, system=system, **kwargs)
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            selected = public_product_slots(view, [{'kind': 'claim', 'statistic': 'sum', 'metric': 'amount'}])
            assert len(selected) == 1
            self.terminals += 1
            if self.terminals == 1:
                if recovery == 'shell_B':
                    return Response(text='{"schema":"forged","schema":"duplicate"}')
                return Response(tool_calls=[ToolCall('bad_report_fragment', 'submit_answer', {'products': selected, 'content': [{'purpose': 'interpretation', 'runs': [{'ref': 'foreign_quantity'}]}]})])
            content = {'purpose': 'interpretation', 'text': method}
            if recovery == 'part_repair':
                tool = next((row.get('function', row) for row in kwargs['tools'] if row.get('function', row)['name'] == 'submit_answer'))
                payload = {'repair_of': tool['parameters']['properties']['repair_of']['const'], 'replacements': [{'part_id': 'content:0', 'content': content}]}
            else:
                payload = {'products': selected, 'content': [content]}
            return Response(tool_calls=[ToolCall('recover_original_report', 'submit_answer', payload)])
    author = Author()
    loop.client = loop.auxiliary_llm_client = author
    events = list(loop.stream_turn(QUESTION))
    assert not [row for row in events if row['type'] in {'error', 'suspended'}], events
    assert author.terminals == 2
    assert len(author.authorization_requests) == len(author.audit_requests) == 1
    assert sum((row['tool_name'] == 'describe_dataset' for row in loop.context.analysis_state.tool_receipts)) == 1
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    answer = read_answer(loop.session_id, reference)
    assert re.search('(?<!\\w)180(?:\\.0)?(?!\\w)', answer['body']) and method in answer['body']
    assert not any(row['tool_name']=='export_conversation' for row in loop.context.analysis_state.tool_receipts)
    assert answer['requirement_outcomes'][0]['status']=='partial'
    assert path.read_bytes() == raw
