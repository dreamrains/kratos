"""P0-2: tool_search must survive phrasing the model actually uses.

Real failure (GLM r3 M04, session ce819a377ad7): the model searched
"analysis plan" and "competing hypotheses ..." and got zero matches, so it
never called record_analysis_plan and the scenario died on
analysis_audit_incomplete.  The old matcher required the whole keyword as a
substring of the name/description; multi-word English keywords with spaces
never match underscore identifiers, and Chinese descriptions never match
English tokens at all.
"""

from __future__ import annotations

import json

from data_agent.tools import discover_tools
from data_agent.tools.registry import registry, tool_search

discover_tools()


def _names(result_json: str) -> list[str]:
    payload = json.loads(result_json)
    return [m["name"] for m in payload.get("tools") or []]


def test_multi_word_keyword_matches_underscore_identifier():
    assert "start_analysis" in _names(tool_search("start analysis"))
    assert registry.get("record_analysis_plan") is None


def test_evidence_relation_keyword_matches_schema_field():
    found = _names(tool_search("competing hypotheses"))
    assert "record_evidence_record" in found, found


def test_single_keyword_matching_still_works():
    found = _names(tool_search("hypothesis"))
    assert found, "single keyword should still match something"


def test_compound_query_does_not_discover_tools_through_schema_syntax(monkeypatch):
    """The real M02 query must not discover an unrelated name-only operation."""
    from importlib import import_module
    module = import_module('data_agent.tools.registry')
    from data_agent.tools.registry import ToolRegistry
    isolated = ToolRegistry()
    isolated._discovered = True
    isolated.register(name='curve_fitting', description='Curve families', parameters={
        'type':'object','properties':{
            'x_col':{'type':'string'},'y_col':{'type':'string'},
            'family':{'type':'string','enum':['power','exponential']}}})(lambda **kwargs: 'ok')
    isolated.register(name='remove_thing', description='Remove a named item', parameters={
        'type':'object','properties':{'name':{'type':'string'}},'required':['name']})(lambda **kwargs: 'ok')
    monkeypatch.setattr(module, 'registry', isolated)
    query='curve_fitting parameters x_col y_col series_columns scenario_points R²'
    found=json.loads(module.tool_search(query))
    assert [row['name'] for row in found['tools']]==['curve_fitting']
    assert found['matches']==found['returned']==1
    assert _names(module.tool_search('y_col'))==['curve_fitting']
    assert _names(module.tool_search('exponential'))==['curve_fitting']
    assert _names(module.tool_search('remove_thing'))==['remove_thing']
    # Explicit schema-word searches retain the original public search scope;
    # the compound identifier must not be split into those incidental hits.


def test_registered_tool_names_keep_discovery_and_the_exact_callable_contract():
    """Independent registry inventory; search cannot amputate any native tool."""
    for name in registry.tool_names:
        definition=registry.get(name)
        found=json.loads(tool_search(name))
        assert any(row['name']==name for row in found['tools']), name
        active=[row for row in registry.active_definitions() if row['name']==name]
        assert len(active)==1 and active[0]['parameters']==definition.argument_schema(), name


def test_english_discovery_uses_actual_descriptions_metadata_and_parameter_contracts():
    from data_agent.tools.registry import _tool_search_haystack
    cases=[('mean average','describe_dataset'),('missingness','detect_data_quality'),
        ('pairwise correlation','correlation_analysis'),('backtest forecast','forecast'),
        ('classification','classification'),('time series','analyze_time_series'),
        ('sensitivity optimize','what_if_simulation')]
    for query,name in cases:
        assert name in _names(tool_search(query)),(query,name)
        definition=registry.get(name)
        exact=json.loads(tool_search(name))
        detail=next(row for row in exact['details'] if row['name']==name)
        assert detail['parameters']==definition.argument_schema()
        assert detail['description']==definition.explanation()
        assert definition.explanation().lower().replace('_',' ') in _tool_search_haystack(definition)


def test_all_tokens_required_so_unrelated_words_do_not_flood():
    found = _names(tool_search("kitchen sink plan"))
    assert "record_analysis_plan" not in found, found


def test_registered_search_exposes_keyword_to_the_model():
    tool = registry.get("tool_search")
    assert tool is not None
    assert set(tool.parameters["properties"]) == {"keyword"}
    assert tool.parameters["required"] == ["keyword"]


def test_registered_search_dispatch_reaches_and_activates_capability(engine):
    loop=engine[0]
    registry.reset_groups()
    try:
        assert "eda" not in registry._get_active_groups()
        result = native_method_result(loop,"tool_search", {"keyword": "synthesize"})
        assert "synthesize_time_series" in _names(result.summary), result.summary
        assert "eda" in registry._get_active_groups()
    finally:
        registry.reset_groups()

# Complete search scope and normal app path.
from pathlib import Path
import json,io,hashlib
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.support.publication_runtime import native_method_result
from tests.test_trusted_publication_runtime import _NativeProductModel
from data_agent.tools.registry import registry,tool_search
_DISCOVERY_OUT=Path('tmp/s3-tool-discovery-20261013-r1')
_DISCOVERY_CASE_OUT=_DISCOVERY_OUT
def _discovery_inventory():
 return [dict(name=t.name,description=t.description,parameters=t.parameters,public_description=t.to_llm_schema()['description']) for t in registry._tools.values()]
def _save_discovery(name,value):
 _DISCOVERY_CASE_OUT.mkdir(parents=True,exist_ok=True)
 with (_DISCOVERY_CASE_OUT/name).open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2)
def _discovery_complete(value):
 return value['matches']==value['returned']==len(value['tools'])
@pytest.mark.parametrize('keyword',['name','data'])
@pytest.mark.parametrize('route',['direct','registry'])
def test_search_does_not_silently_drop_matches(engine,monkeypatch,route,keyword):
 loop=engine[0]
 _,cfg=engine;monkeypatch.setitem(globals(),'_DISCOVERY_CASE_OUT',_DISCOVERY_OUT/'evidence'/cfg.sessions_resolved.parents[1].name)
 result=json.loads(tool_search(keyword) if route=='direct' else native_method_result(loop,'tool_search',{'keyword':keyword}).summary)
 _save_discovery(route+'_'+keyword+'.json',{'result':result,'registered_tools':_discovery_inventory(),'active_groups':sorted(registry._get_active_groups()),'active_definitions':registry.active_definitions(),'provider_calls':0})
 assert _discovery_complete(result)
@pytest.mark.parametrize('keyword', ['name', 'data'])
def test_normal_app_discovery_scope_is_transparent_and_data_answer_remains_real(http_engine, monkeypatch, keyword):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    monkeypatch.setitem(globals(), '_DISCOVERY_CASE_OUT', _DISCOVERY_OUT / 'evidence' / cfg.sessions_resolved.parents[1].name)
    sid = 'tool_discovery_' + keyword
    content = '分析上传数据，将其命名为experiment；先检索关键词' + keyword + '的可用工具供后续选择；本次正式结果只报告实际记录数，工具目录不当作数据事实。'

    class Observe(_NativeProductModel):

        def chat(self, *args, **kwargs):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kwargs.get('tools')):
                return super().chat(*args, **kwargs)
            self.schemas_seen.append(kwargs.get('tools'))
            return super().chat(*args, **kwargs)
    script = Observe(content, 'experiment', 'describe_dataset', {'name': 'experiment'}, [{'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'rows'}}], [('tool_search', {'keyword': keyword})], product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'dataset': 'experiment', 'statistic': 'rows'}], authorization_permissions='all')
    script.schemas_seen = []
    manager = AgentManager(client_factory=lambda **kw: script, auxiliary_client_factory=lambda: script)
    app = create_app()
    app.config['agent_manager'] = manager
    data = b'amount\n10\n20\n30\n'
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(data), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        script.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)
    answer = read_answer(sid, saved['messages'][-1]['answer_ref'])
    result = json.JSONDecoder().raw_decode(next((m['content'] for m in manager.get(sid).messages if m.get('role') == 'tool' and m.get('name') == 'tool_search')))[0]
    _save_discovery('normal_' + keyword + '.json', {'result': result, 'registered_tools': _discovery_inventory(), 'events': events, 'answer': answer, 'saved': saved, 'refreshed': refreshed, 'calls': script.calls, 'schemas_seen': script.schemas_seen, 'session_dir': str(cfg.sessions_resolved / sid), 'csv_text': data.decode(), 'upload_ticket': ticket, 'provider_calls': 0})
    ends = [d for e, d in events if e == 'turn_end']
    assert len(ends) == 1 and ends[0]['status'] == 'completed' and (ends[0]['reply_content'] == answer['body'])
    req = next((r for r in answer['source_snapshot']['requirements'] if r.get('request_root')))
    assert req['text'] == content
    shown = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    delivered = [c for c in answer['source_snapshot']['claims'] if c['id'] in shown]
    assert len(delivered) == 1 and delivered[0]['value'] == 3 and (delivered[0]['label'] == '记录数')
    assert next((o for o in answer['requirement_outcomes'] if o['requirement_id'] == req['id']))['status'] == 'answered'
    assert all((p['tool_name'] == 'describe_dataset' for c in answer['source_snapshot']['claims'] for p in c['basis_refs']))
    assert saved['messages'][-1]['content'] == answer['body']
    assert any((m.get('answer_ref') == saved['messages'][-1]['answer_ref'] for m in refreshed['messages']))
    assert _discovery_complete(result)
    public_summary = next((d['web']['summary'] for e, d in events if e == 'tool_result' and d['name'] == 'tool_search'))
    assert all((row['name'] in public_summary for row in result['tools']))
    assert str(result['returned']) in public_summary

@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('keyword',['name','data','column','analysis plan','competing hypotheses','synthesize','kitchen sink plan'])
def test_complete_discovery_preserves_scores_order_and_summary_range(engine,monkeypatch,route,keyword):
 loop=engine[0]
 _,cfg=engine;monkeypatch.setitem(globals(),'_DISCOVERY_CASE_OUT',_DISCOVERY_OUT/'evidence'/cfg.sessions_resolved.parents[1].name)
 definitions=_discovery_inventory();kw=keyword.lower().strip();tokens=[t for t in __import__('re').split(r'[\s,;/]+',kw.replace('_',' ')) if t];expected=[]
 for t in definitions:
  text=' '.join([t['name'],t['public_description'],json.dumps(t['parameters'],ensure_ascii=False)]).lower().replace('_',' ');score=4 if kw in t['name'].lower() else 0
  hits=sum(token in text for token in tokens)
  if hits:score+=2*hits+int(kw in t['description'].lower())
  if score:expected.append((t['name'],score,t['description']))
 expected.sort(key=lambda item:-item[1])
 result=json.loads(tool_search(keyword) if route=='direct' else native_method_result(loop,'tool_search',{'keyword':keyword}).summary)
 _save_discovery('scope_'+route+'_'+keyword.replace(' ','_')+'.json',{'result':result,'registered_tools':definitions,'expected':expected,'provider_calls':0})
 assert result['matches']==result['returned']==len(expected)==len(result['tools'])
 assert [(t['name'],t['relevance']) for t in result['tools']]==[(n,s) for n,s,d in expected]
 assert [(t['description'],t['description_truncated']) for t in result['tools']]==[(d[:200],len(d)>200) for n,s,d in expected]

@pytest.mark.parametrize('keyword',['',' ','\t\n'])
@pytest.mark.parametrize('route',['direct','registry'])
def test_empty_discovery_keeps_explicit_error_and_does_not_expand(engine,keyword,route):
 loop=engine[0]
 before=set(registry._get_active_groups());result=json.loads(tool_search(keyword) if route=='direct' else native_method_result(loop,'tool_search',{'keyword':keyword}).summary)
 assert result.get('error') and registry._get_active_groups()==before

@pytest.mark.parametrize('value',[True,1,1.0,None])
def test_registry_discovery_invalid_keyword_does_not_expand(engine,value):
 before=set(registry._get_active_groups());result=registry.execute('tool_search',{'keyword':value})
 assert json.loads(result.summary).get('error') and registry._get_active_groups()==before

def test_discovery_expansion_stays_with_current_agent_context(engine):
 from data_agent.agent.context import AgentContext,use_agent_context
 from contextvars import Context
 def observe():
  first=AgentContext('discovery_first');second=AgentContext('discovery_second')
  with use_agent_context(first):
   result=json.loads(tool_search('synthesize'));assert any(t['name']=='synthesize_time_series' for t in result['tools']);assert 'eda' in registry._get_active_groups()
  with use_agent_context(second):assert registry._get_active_groups()=={'core'}
  with use_agent_context(first):assert 'eda' in registry._get_active_groups()

 Context().run(observe)

def test_search_discovers_before_matching_and_uses_existing_expansion(engine,monkeypatch):
 import data_agent.tools as package
 calls=[];before=package.discover_tools
 monkeypatch.setattr(registry,'_discovered',False)
 def discover():calls.append(True);before()
 monkeypatch.setattr(package,'discover_tools',discover)
 result=json.loads(tool_search('synthesize'));assert calls==[True] and any(t['name']=='synthesize_time_series' for t in result['tools']) and 'eda' in registry._get_active_groups()



@pytest.mark.parametrize('target', [
    'load_data', 'transform_data', 'derive_field', 'preview_data', 'describe_dataset',
    'analyze_time_series',
    'ask_user_question',
    'compare_periods',
    'continue_analysis',
    'create_chart',
    'curve_fitting',
    'export_data',
    'list_data',
    'propose_hypotheses',
    'record_evidence_record',
    'reload_data',
    'replace_current_analysis_source',
    'run_python',
    'start_analysis',
    'synthesize_time_series',
    'withdraw_current_analysis',
])
def test_fixed_rehearsal_discovery_reaches_complete_native_contract(engine, monkeypatch, target):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    from data_agent.agent.context import AgentContext, use_agent_context

    _, cfg = engine
    monkeypatch.setitem(globals(), '_DISCOVERY_CASE_OUT',
                        _DISCOVERY_OUT / 'evidence' / cfg.sessions_resolved.parents[1].name)
    tool = registry.get(target)
    assert tool is not None
    keyword = ScriptedClient._discovery_keyword(target)
    assert keyword != target and keyword in tool.explanation()
    # Unmapped queries and plugin targets retain their literal original input.
    for original in ('load_sql', 'data', 'unknown_plugin_tool'):
        assert ScriptedClient._discovery_keyword(original) == original
    loop=engine[0]
    actual = native_method_result(loop,'tool_search', {'keyword': keyword})
    payload = json.loads(actual.summary)
    active = registry.active_definitions()
    _save_discovery('fixed_author_' + target + '.json', {
        'target': target, 'actual_keyword': keyword, 'result': payload,
        'expected_public_description': tool.explanation(),
        'expected_public_parameters': tool.argument_schema(),
        'active_definitions': active, 'provider_calls': 0,
        'layer': 'native discovery and complete schema readiness only; no new-group activation/C14 offered permission/task-completion claim',
    })
    assert payload['keyword'] == keyword
    assert payload['returned'] == payload['matches'] == len(payload['tools'])
    found = [entry for entry in payload['tools'] if entry['name'] == target]
    assert len(found) == 1
    assert found[0]['description_truncated'] == (len(tool.description) > 200)
    assert found[0]['description'] == tool.description[:200]
    assert 'tool_parameters' not in found[0]
    definitions = [(entry.get('function') or entry) for entry in active]
    offered = [entry for entry in definitions if entry['name'] == target]
    assert len(offered) == 1 and offered[0]['parameters'] == tool.argument_schema()
