"""Legal branches found by independent N2 review; no Provider calls."""
from copy import deepcopy
import json

import pytest
from jsonschema import Draft7Validator

from tests.test_trusted_publication_semantics import engine


def test_pure_json_chart_is_offered_without_reopening_raw_sources(engine,monkeypatch,tmp_path):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot,tools_for_scope,ensure_tool_allowed_for_scope
    from data_agent.tools import visualization
    from data_agent.tools.registry import registry
    import plotly.graph_objects as go
    loop,cfg=engine
    tool=registry.get('create_chart')
    original=tool.to_llm_schema()
    before=deepcopy(original)
    scope=WorkspaceScopeSnapshot(phase='error',error_type='unavailable_task')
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
    from tests.support.publication_runtime import native_method_result
    produced=native_method_result(loop,'create_chart',args)
    result=produced.data or json.loads(produced.summary)
    assert result.get('artifact_path','').endswith('.html'),result
    metadata=[json.loads(f.read_text('utf-8')) for f in (cfg.sessions_resolved/loop.session_id/'charts').glob('*.json')]
    assert len(metadata)==1 and metadata[0]['source_kind']=='inline_json'
    assert metadata[0]['plotted_row_count']==2 and metadata[0]['purpose']=='exploratory'
    (tmp_path/'phase-json-chart.json').write_text(json.dumps({'phase':scope.phase,'offered':offered,
        'scope_guard_allowed':True,'producer':result,'metadata':metadata},ensure_ascii=False,indent=2),'utf-8')


@pytest.mark.parametrize('action,args',[('start_analysis',{'datasets':['orders']}),
                                      ('continue_analysis',{'task_id':None})])
def test_retired_null_proposal_is_rejected_without_mutating_original_arguments(action,args):
    from data_agent.tools import analysis_flow
    from data_agent.tools.registry import registry
    from data_agent.agent.operation_contracts import operation_spec
    from data_agent.agent.publication.contracts import ContractError
    receipt={'tool_name':action,'arguments':dict(args,response_projection=None)}
    before=deepcopy(receipt)
    assert registry.get(action).argument_errors(receipt['arguments'])
    with pytest.raises(ContractError):operation_spec(action,receipt['arguments'])
    for invalid in (dict(receipt,arguments=dict(args,response_projection=17)),
                    dict(receipt,arguments=dict(args,response_projection=None,foreign_grant=True))):
        with pytest.raises(ContractError):operation_spec(invalid['tool_name'],invalid['arguments'])
    assert receipt==before


@pytest.mark.parametrize('scenario',['M01','M02','M03'])
def test_current_original_request_surface_has_no_retired_author_fields(engine,monkeypatch,tmp_path,scenario):
    """The surface the host actually dispatches carries no retired author fields.

    Formerly this re-ran another file's whole publication chain just to watch the
    requests. The observation it needs is the offered tool schemas and the review
    view keys, so it reads those from one real frame instead of repeating a chain
    it does not assert.
    """
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import kernel_request_frame

    loop, cfg = engine
    offered = registry.all_definitions()
    names = {definition['name'] for definition in offered}
    # Terminal author tools are retired; the normal Markdown entry replaced them.
    assert 'submit_answer' not in names, sorted(names)
    for definition in offered:
        if definition['name'] in ('start_analysis', 'continue_analysis'):
            assert 'response_projection' not in definition['parameters']['properties'], definition

    # The review view is built from the same admitted frame; its fixed parts must
    # not carry a retired ledger's keys.
    frame = kernel_request_frame(loop, ['list_data'])
    view = json.loads(frame.view_json)
    retired = {'duties', 'coverage', 'source_map', 'quantity_bindings', 'professional_checks'}
    assert not retired & set(view), sorted(retired & set(view))
    assert not any(part.get('kind') in ('projection_product', 'projection_request')
                   for part in (view.get('parts') or {}).values())
    # The normal entry is the published Markdown contract, not a JSON shell.
    assert INSTRUCTIONS
