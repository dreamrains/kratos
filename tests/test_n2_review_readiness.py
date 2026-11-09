"""Legal branches found by independent N2 review; no Provider calls."""
from copy import deepcopy
import json

import pytest
from jsonschema import Draft7Validator

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('phase',['synthesis','error'])
def test_pure_json_chart_is_offered_without_reopening_raw_sources(engine,monkeypatch,tmp_path,phase):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot,tools_for_scope,ensure_tool_allowed_for_scope
    from data_agent.tools import visualization
    from data_agent.tools.registry import registry
    import plotly.graph_objects as go
    loop,cfg=engine
    tool=registry.get('create_chart')
    original=tool.to_llm_schema()
    before=deepcopy(original)
    scope=WorkspaceScopeSnapshot(phase=phase,combination_mode='synthesis',
        error_type='unavailable_task' if phase=='error' else '')
    args={'chart_type':'line','x_col':'x','y_col':'y',
          'data_json':'[{"x":1,"y":2},{"x":2,"y":3}]','purpose':'exploratory'}
    assert not tool.argument_errors(args)
    assert ensure_tool_allowed_for_scope(registry,scope,'create_chart',dict(args)).allowed
    offered=tools_for_scope([original],scope,registry)
    assert [d['name'] for d in offered]==['create_chart']
    schema=offered[0]['parameters']
    assert Draft7Validator(schema).is_valid(args)
    for invalid in (dict(args,data='orders'),dict(args,result_ref='tool_outputs/foreign_detail.json'),
                    dict(args,purpose='evidence'),{k:v for k,v in args.items() if k!='data_json'}):
        assert not Draft7Validator(schema).is_valid(invalid)
    assert not ensure_tool_allowed_for_scope(registry,scope,'create_chart',dict(args,data='orders')).allowed
    assert tools_for_scope([original],WorkspaceScopeSnapshot(phase='execution'),registry)==[before]
    assert original==before and tool.to_llm_schema()==before
    def no_png(*args,**kwargs):raise OSError('Optional PNG unavailable in local branch witness.')
    monkeypatch.setattr(go.Figure,'to_image',no_png)
    # Actual registered producer on these inputs, not a fabricated chart.
    produced=registry.execute('create_chart',args)
    result=produced.data or json.loads(produced.summary)
    assert result.get('artifact_path','').endswith('.html'),result
    metadata=[json.loads(f.read_text('utf-8')) for f in (cfg.sessions_resolved/loop.session_id/'charts').glob('*.json')]
    assert len(metadata)==1 and metadata[0]['source_kind']=='inline_json'
    assert metadata[0]['plotted_row_count']==2 and metadata[0]['purpose']=='exploratory'
    (tmp_path/'phase-json-chart.json').write_text(json.dumps({'phase':phase,'offered':offered,
        'scope_guard_allowed':True,'producer':result,'metadata':metadata},ensure_ascii=False,indent=2),'utf-8')


@pytest.mark.parametrize('action,args',[('start_analysis',{'datasets':['orders']}),
                                      ('continue_analysis',{'task_id':None})])
def test_historical_null_proposal_keeps_old_normalized_identity_but_never_live_admission(action,args):
    from data_agent.tools import analysis_flow
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.native import operation_spec,historical_receipt_operation_spec
    from data_agent.agent.publication.contracts import ContractError
    receipt={'tool_name':action,'arguments':dict(args,response_projection=None)}
    before=deepcopy(receipt)
    assert historical_receipt_operation_spec(receipt)==operation_spec(action,args)
    assert 'response_projection' not in historical_receipt_operation_spec(receipt)['arguments']
    assert registry.get(action).argument_errors(receipt['arguments'])
    with pytest.raises(ContractError):operation_spec(action,receipt['arguments'])
    for invalid in (dict(receipt,arguments=dict(args,response_projection=17)),
                    dict(receipt,arguments=dict(args,response_projection=None,foreign_grant=True))):
        with pytest.raises(ContractError):historical_receipt_operation_spec(invalid)
    assert receipt==before


@pytest.mark.parametrize('scenario',['M01','M02','M03'])
def test_current_original_request_surface_has_no_retired_author_fields(engine,monkeypatch,tmp_path,scenario):
    from tests.test_n2_publication_simplification import ReceiptAuthor,test_original_products_reach_same_formal_object_and_cold_export
    from tests.test_n2_request_delivery import RemainingReview
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    main,review=ReceiptAuthor.chat,RemainingReview.chat
    dispatches=[]
    def main_request(self,messages,system='',tools=None,**kwargs):
        dispatches.append(deepcopy({'role':'main','messages':messages,'system':system,'tools':tools}))
        return main(self,messages,system=system,tools=tools,**kwargs)
    def review_request(self,messages,system='',**kwargs):
        if system==INSTRUCTIONS:
            dispatches.append(deepcopy({'role':'audit','messages':messages,'system':system,
                'tools':kwargs.get('tools')}))
        return review(self,messages,system=system,**kwargs)
    monkeypatch.setattr(ReceiptAuthor,'chat',main_request)
    monkeypatch.setattr(RemainingReview,'chat',review_request)
    test_original_products_reach_same_formal_object_and_cold_export(engine,tmp_path,monkeypatch,scenario)
    terminal_requests=[]
    for row in dispatches:
        if row['role']=='main':
            for tool in row['tools'] or []:
                definition=tool.get('function',tool)
                if definition['name'] in ('start_analysis','continue_analysis'):
                    assert 'response_projection' not in definition['parameters']['properties']
                if definition['name']=='submit_answer':terminal_requests.append(row)
        else:
            view=json.loads(row['messages'][-1]['content'])
            assert not {'duties','coverage','source_map','quantity_bindings','professional_checks'} & view.keys()
            assert not any(part['kind'] in ('projection_product','projection_request') for part in view['parts'].values())
    assert terminal_requests and any(row['role']=='audit' for row in dispatches)
    (tmp_path/'actual-model-interface-requests.json').write_text(json.dumps({
        'scenario':scenario,'scope':'Actual normal HTTP model-interface requests with explicit fixed authors; not a Provider wire or semantic qualification.',
        'Provider_calls':0,'dispatches':dispatches},ensure_ascii=False,indent=2),'utf-8')
