from tests.support.component_drafts import model_product_slots
from tests.test_shared_contract_normal_chains import engine as detached_engine
"""Original chart sources, actual artifacts, and saved publication."""
from tests.support.publication_runtime import native_method_result
from tests.support.publication_inputs import persist_original_data

import io
import json
import os
from copy import deepcopy
from pathlib import Path

import pandas as pd
import pytest

from data_agent.tools.registry import registry

from tests.support.publication_records import _record_row
from tests.support.publication_runtime import _NativeProductModel
from tests.test_trusted_publication_semantics import engine


_s3chart_out=Path(os.environ.get('DATA_AGENT_S3_CHART_SOURCE_EVIDENCE','tmp/s3-chart-source-20261014-r2/evidence'));_s3chart_out.mkdir(parents=True,exist_ok=True)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['missing','missing_json','unavailable','explicit','main','largest'])
def test_original_chart_source_contract_s3_chart_source(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as module
 loop,cfg=engine;owner=loop.context.workspace
 if case in {'unavailable','main','largest'}:persist_original_data(loop,'alternative',pd.DataFrame({'day':pd.date_range('2026-10-01',periods=20),'amount':list(range(100,120))}))
 if case=='main':persist_original_data(loop,'main',pd.DataFrame({'day':pd.to_datetime(['2026-10-01']),'amount':[777]}))
 names=list(owner._publication_source_identities());before={n:owner._publication_data_identity(n) for n in names};reads=[];saved=[]
 class View:
  def list_datasets(self):return owner.list_datasets()
  def get(self,name):reads.append(name);return None if case=='unavailable' and name=='orders' else owner.get(name)
  def __getattr__(self,key):return getattr(owner,key)
 monkeypatch.setattr(module,'workspace',View())
 def stop(fig,title,metadata):saved.append({'metadata':deepcopy(metadata),'figure':json.loads(fig.to_json())});raise RuntimeError('probe stops before chart file write')
 monkeypatch.setattr(module,'_save_chart',stop);p={'chart_type':'line','x_col':'day','y_col':'amount'}
 if case in {'missing','missing_json'}:p['data']='not_loaded'
 elif case in {'unavailable','explicit'}:p['data']='orders'
 elif case in {'main','largest'}:p['data']='main' if case=='main' else 'alternative'
 if case=='missing_json':p['data_json']='[{"day":"2026-10-01","amount":999}]'
 result=native_method_result(loop,'create_chart',p,route=route).summary;after={n:owner._publication_data_identity(n) for n in names}
 (_s3chart_out/(case+'_'+route+'.json')).write_text(json.dumps({'case':case,'route':route,'input':p,'reads':reads,'save_called':saved,'result':result,'before':before,'after':after,'actual_chart_writes':0,'provider_calls':0},ensure_ascii=False,indent=2,default=str),encoding='utf-8');assert before==after
 if case in {'missing','missing_json','unavailable'}:
  assert not saved,'Explicit unavailable source reached chart save through fallback'
  d=json.loads(result)
  if case=='unavailable':
   assert d['error_type']=='chart_validation' and d['error_code']=='chart_dataset_unavailable' and reads==['orders']
  else:
   # Unknown input identities are refused by actual C14 admission before a
   # renderer can select data_json or fall back to another registered source.
   assert d['code']=='execution_not_authorized' and d['phase']=='admission' and reads==[]
 else:
  expected='main' if case=='main' else 'alternative' if case=='largest' else 'orders';assert len(saved)==1 and saved[0]['metadata']['dataset']==expected and reads==[expected]


@pytest.mark.parametrize('case', ['explicit', 'omitted', 'main', 'largest', 'missing'])
def test_normal_chart_source_upload_actual_artifact_sse_save_refresh_export_s3_chart_source(detached_engine, monkeypatch, case):
    import plotly.graph_objects as go
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_shared_contract_normal_chains import _app
    _, cfg = detached_engine

    def png_unavailable(*args, **kw):
        raise RuntimeError('controlled static renderer unavailable; actual HTML remains the requested artifact')
    monkeypatch.setattr(go.Figure, 'to_image', png_unavailable)
    inputs = {'experiment': b'day,amount\n2026-10-01,10\n2026-10-02,20\n'}
    if case in {'main', 'largest'}:
        inputs['alternative'] = b'day,amount\n2026-10-01,100\n2026-10-02,200\n2026-10-03,300\n'
    if case == 'main':
        inputs = {'main': inputs['experiment'], 'alternative': inputs['alternative']}
    selected = 'main' if case == 'main' else 'alternative' if case == 'largest' else 'experiment'
    content = '加载上传文件，' + '；'.join(('将其命名为' + n for n in inputs)) + '；' + ('针对指定来源not_loaded绘制amount折线图，不能改用别的数据。' if case == 'missing' else '按指定来源绘制day与amount折线图。' if case == 'explicit' else '保留工具原默认来源选择，绘制day与amount折线图。')
    args = {'chart_type': 'line', 'x_col': 'day', 'y_col': 'amount', 'title': 'Source selection check'}
    args['data'] = 'not_loaded' if case == 'missing' else selected
    args['purpose'] = 'evidence'
    start = ('start_analysis', {'datasets': list(inputs)})
    actions = [start]
    if case != 'missing':
        actions.extend((('describe_dataset', {'name': name, 'record_count': True}) for name in inputs))
    actions.append(('create_chart', args))

    class ChartAuthor(ReceiptAuthor):

        def chat(self, messages, system='', tools=None, **kwargs):
            marker = '</accepted_answer_contract>\n'
            if case != 'missing' and marker in system and self.actions and (self.actions[0][0] == 'create_chart'):
                view = json.loads(system.split(marker, 1)[1])
                proof, = [row['ref'] for row in model_product_slots(view).values() if _record_row(row) and row['target']['dataset'] == selected]
                self.actions[0][1]['evidence_ids'] = proof
            return super().chat(messages, system=system, tools=tools, **kwargs)
    model = ChartAuthor(actions, lambda row: row['kind'] == 'artifact' or _record_row(row), authorization_permissions='all')
    model.batch_actions = case == 'missing'
    reviewer = _NativeProductModel('', None, None, {}, [], expected_result_available=case != 'missing', authorization_permissions=('load_data', 'tool_search', 'start_analysis', 'describe_dataset', 'create_chart'))
    sdk = []
    app, manager = _app(fixed_client(model, sdk), fixed_client(reviewer, sdk))
    sid = 'chart_source_' + case
    uploads = {}
    aliases = '加载附件，' + '和'.join(('将其命名为' + name for name in inputs)) + '。'
    sources = ''.join(('\n分析文件: ' + name + '.csv' for name in inputs))
    attribution = '' if case == 'missing' else ''.join(('分析' + name + '.csv。统计' + name + '.csv的记录数。' for name in inputs))
    prompt = aliases + attribution + '\n' + content + sources
    reviewer.review_originals.add(prompt)
    reviewer.review_titles.add('Source selection check')
    with app.test_client() as http:
        for name, raw in inputs.items():
            t = http.post('/api/upload', data={'file': (io.BytesIO(raw), name + '.csv')}, content_type='multipart/form-data').get_json()
            model.tickets[name] = t
            uploads[name] = {'raw_hex': raw.hex(), 'ticket': t}
        response = http.post('/api/chat', json={'session_id': sid, 'message': prompt, 'uploads': list(model.tickets.values())})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = http.get('/api/sessions/' + sid).get_json()
    root = cfg.sessions_resolved / sid
    saved = load_session(sid)
    state = json.loads((root / 'analysis_state.json').read_text(encoding='utf-8'))
    html = list((root / 'charts').glob('*.html'))
    ends = [v for k, v in events if k == 'turn_end']
    answer = None
    metadata = None
    if case != 'missing':
        msg = saved['messages'][-1]
        answer = read_answer(sid, msg['answer_ref'])
        assert len(html) == 1
        metadata = json.loads(html[0].with_suffix('.json').read_text(encoding='utf-8'))
        loop = manager.get(sid)
    assert len(ends) == 1
    if case == 'missing':
        assert ends[0]['status'] == 'completed' and (not html) and (not any((r['tool_name'] == 'create_chart' for r in state['tool_receipts'])))
        failed = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
        missing = read_answer(sid, failed['answer_ref'])
        assert all((r['status'] != 'answered' for r in missing['requirement_outcomes']))
        limits = [limit for row in missing['source_snapshot']['requirements'] for limit in row.get('verified_limits', [])]
        assert any((limit['kind'] == 'dataset_absence' and limit['dataset'] == 'not_loaded' and (limit['tool_name'] == 'create_chart') for limit in limits))
        return
    assert ends[0]['status'] == 'completed' and answer['requirement_outcomes'][0]['status'] == 'answered' and (len(answer['artifact_refs']) == 1)
    assert metadata['dataset'] == selected and metadata['static_image']['status'] == 'failed'
    assert answer['body'] == saved['messages'][-1]['content'] == ends[0]['reply_content']


from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import native_tool_receipt
from tests.test_artifact_publication_contracts import _publish_scoped_chart_fixture
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('mode,allow_labels,visible',[
    ('combined_bar',False,False),('combined_bar',True,True),('default_line',False,True),
    ('default_funnel',False,False),('default_funnel',True,True),
    ('time_line',True,True),('pairwise_heatmap',True,True),('category_pie',True,True)])
def test_chart_disclosure_uses_the_same_actual_field_selection_as_its_guard(core_engine,monkeypatch,mode,allow_labels,visible):
    import json
    import pandas as pd
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products,collect_products,tool_display_projection
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.component_drafts import component_snapshot
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    if mode=='time_line':
        original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01','2026-09-01','2026-09-02']),
                               'amount':[10,20,30]})
        args={'chart_type':'line','data':'chart_source','x_col':'when','y_col':'amount','aggregation':'sum'}
        allowed_fields=expected_fields=['amount','when']
    elif mode=='pairwise_heatmap':
        original=pd.DataFrame({'a':[1,2,3],'b':[2,4,6]})
        args={'chart_type':'heatmap','data':'chart_source','x_col':'a','y_col':'b'}
        allowed_fields=expected_fields=['a','b']
    elif mode=='category_pie':
        original=pd.DataFrame({'category':['A','A','B']})
        args={'chart_type':'pie','data':'chart_source','x_col':'category'}
        allowed_fields=expected_fields=['category']
    elif mode=='default_funnel':
        original=pd.DataFrame({'step':['Alice','Bob','Carol'],'count':[30,20,10]})
        args={'chart_type':'funnel','data':'chart_source'}
        allowed_fields=['count'] if not allow_labels else ['step','count']
        expected_fields=['count','step']
    else:
        original=pd.DataFrame({'person':['Alice','Alice','Bob'],'channel':['online','online','store'],'amount':[10,20,30]})
        args={'chart_type':'bar','data':'chart_source','label_columns':'person,channel',
              'y_col':'amount','aggregation':'sum'} if mode=='combined_bar' else {'chart_type':'line','data':'chart_source'}
        allowed_fields=['amount'] if not allow_labels else ['person','channel','amount']
        expected_fields=['amount','channel','person'] if mode=='combined_bar' else ['amount']
    persist_original_data(loop,'chart_source',original)
    native_operation_request(loop,'Draw current values under the selected disclosure scope; keep computation and original files complete.',
                             ['describe_dataset','create_chart'])
    permission=scope(datasets=('chart_source',),operations=('inspection','chart'))
    permission['output_limits']=[{'source_ref':'chart_source','fields':allowed_fields,'row_scope':None,
                                  'granularities':['aggregate'] if mode in {'time_line','pairwise_heatmap','category_pie'} else ['aggregate','records','metadata']}]
    author=authorize_existing_request(loop,permitted=('describe_dataset','create_chart'),business_scope=permission,
        proposed=[ToolCall('first_source','describe_dataset',{'name':'chart_source','record_count':True})])
    measured,_=native_tool_receipt(loop,'registry','describe_dataset',{'name':'chart_source','record_count':True})
    source=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==measured)
    claims,_=read_products(loop.context.analysis_state,source)
    from data_agent.agent.publication import runtime
    runtime.publication_prompt(loop)
    args.update(purpose='evidence',evidence_ids=claims[0]['id'],title='Actual chart')
    rid,result=native_tool_receipt(loop,'registry','create_chart',args,result_kind='tool')
    assert rid and not result.is_error and result.artifacts,result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    meta_path=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    private=meta_path.read_bytes();meta=json.loads(private)
    assert meta['plotted_source_fields']==expected_fields
    if mode in {'time_line','combined_bar'}:
        assert [g['values']['amount'] for g in meta['aggregation_audit']['groups']]==[30,30]
    if mode=='category_pie':assert meta['figure']['data'][0]['values']==[2,1]
    if mode=='pairwise_heatmap':assert meta['correlation_audit']['pairwise_counts']=={'a':{'a':3,'b':3},'b':{'a':3,'b':3}}
    native_claims,artifacts,gaps,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,
        receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    assert artifact['target']['chart_binding']['output_scope']['fields']==expected_fields
    assert artifact['target']['chart_binding']['output_scope']['granularity']==(
        'aggregate' if mode in {'combined_bar','time_line','pairwise_heatmap','category_pie'} else 'records')
    authorized,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(authorized,grants,authorization,rows,native_claims,artifacts,effects)
    assert (artifact['id'] not in excluded) is visible
    public=tool_display_projection(loop.context,receipt,result.to_web())
    assert result.data['artifact_path'] not in public['summary']
    snapshot=component_snapshot(loop).as_dict()
    assert any(artifact['id'] in req.get('disclosure_excluded_refs',()) for req in snapshot['requirements']) is not visible
    if not visible:
        assert all(name not in json.dumps(public,ensure_ascii=False) for name in ('Alice','Bob','Carol'))
    assert meta_path.read_bytes()==private and len(author.requests)==1
    assert [p['name'] for p in author.requests[0]['proposed_actions'].values()]==['describe_dataset']
    pd.testing.assert_frame_equal(read_original_frame(loop,'chart_source'),original)


@pytest.mark.parametrize('mode',['comparison_metric','comparison_collision','comparison_group','comparison_ratio','curve_long','curve_fit','curve_wide','curve_weighted'])
@pytest.mark.parametrize('allow_all',[True,False])
def test_result_chart_disclosure_maps_actual_aliases_to_original_fields(core_engine,monkeypatch,mode,allow_all):
    import json
    import pandas as pd
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.tools.chart_contract import _plot_array_values
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    chart={'chart_type':'line','title':'Original result values','purpose':'exploratory'}
    if mode.startswith('comparison'):
        original=pd.DataFrame({'when':['2026-09-01','2026-09-01','2026-09-10','2026-09-10'],
            'region':['A','B','A','B'],'amount':[10,20,30,40],'other':[9,8,7,6],'base':[100,100,100,100]})
        method='compare_periods'
        args={'name':'result_source','date_col':'when','metrics':'amount,other',
              'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-10~2026-09-10'}
        chart.update(x_col='period',y_col='amount')
        expected_fields=['amount'];expected_values=[[30,70]]
        if mode=='comparison_collision':
            original['period']=original.pop('amount')
            args['metrics']='period,other';chart.update(x_col='_period',y_col='period')
            expected_fields=['period']
        if mode=='comparison_group':
            args['dimensions']='region';chart['color_col']='region'
            expected_fields=['amount','region'];expected_values=[[10,30],[20,40]]
        if mode=='comparison_ratio':
            args.update(metrics='ratio',metric_formulas={'ratio':{'operator':'ratio_of_sums','numerator':'amount','denominator':'base'}})
            chart['y_col']='ratio';expected_fields=['amount','base'];expected_values=[[.15,.35]]
        operations=('description','chart')
        row_scope={'period_a':args['period_a'],'period_b':args['period_b'],'filters':{'date_column':'when'}}
    else:
        method='curve_fitting';operations=('description','chart');row_scope=None
        chart.update(x_col='x',y_col='actual')
        expected_values=[[10,20,40,80,160]]
        if mode in {'curve_long','curve_fit'}:
            original=pd.DataFrame({'age':[1,2,3,4,5],'value':[10,20,40,80,160]})
            args={'name':'result_source','x_col':'age','y_col':'value','zero_values':'keep'}
            expected_fields=['age','value']
            if mode=='curve_fit':chart['y_col']='exponential_fit'
        else:
            original=pd.DataFrame({'s1':[8,12],'s2':[16,24],'s3':[32,48],'s4':[64,96],'s5':[128,192]})
            args={'name':'result_source','series_columns':','.join(original.columns),'zero_values':'keep'}
            expected_fields=sorted(original.columns)
            if mode=='curve_weighted':
                original['people']=[1,3];original['mature']=[5,5]
                args.update(weight_col='people',mature_through_col='mature')
                expected_fields=sorted(args['series_columns'].split(','));expected_values=[[11,22,44,88,176]]
    persist_original_data(loop,'result_source',original)
    native_operation_request(loop,'Compute the original method and display only the selected original result fields under this one permission.',
                             [method,'create_chart'])
    permission=scope(datasets=('result_source',),operations=operations)
    permitted_fields=expected_fields if allow_all else [field for field in expected_fields if field!=expected_fields[-1]]
    if len(expected_fields)==1 and not allow_all:permitted_fields=['other']
    permission['output_limits']=[{'source_ref':'result_source','fields':permitted_fields,
                                  'row_scope':row_scope,'granularities':['aggregate']}]
    author=authorize_existing_request(loop,permitted=(method,'create_chart'),business_scope=permission,
        proposed=[ToolCall('original_method',method,args)])
    producer_id,produced=native_tool_receipt(loop,'registry',method,args)
    assert producer_id
    producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==producer_id)
    if mode.startswith('curve'):assert [point['y'] for point in produced['points']]==expected_values[0]
    chart['result_ref']=producer['detail_ref']['path']
    if allow_all:
        from data_agent.agent.publication import runtime
        from data_agent.agent.publication.turns import RequestFrame
        runtime.publication_prompt(loop)
        frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        offered=model_product_slots(json.loads(frame.view_json))
        actual=json.loads(frame.products_json)['claim']
        proof=next(row['ref'] for row in offered.values() if row['kind']=='claim'
            and actual[row['ref']]['value'] is not None
            and all(part['receipt_id']==producer_id for part in actual[row['ref']]['basis_refs']))
        chart.update(purpose='evidence',evidence_ids=proof)
    rid,result=native_tool_receipt(loop,'registry','create_chart',chart,result_kind='tool')
    assert rid and not result.is_error and result.artifacts,result
    meta_path=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    raw=meta_path.read_bytes();metadata=json.loads(raw)
    assert metadata['plotted_source_fields']==expected_fields
    if mode=='curve_weighted':
        assert args['weight_col']=='people' and args['mature_through_col']=='mature'
        assert not {'people','mature'} & set(metadata['plotted_source_fields'])
        assert 'people' not in json.dumps(metadata['figure']) and 'mature' not in json.dumps(metadata['figure'])
    assert set(metadata['plotted_result_fields'])=={chart['x_col'],chart['y_col'],*([chart['color_col']] if chart.get('color_col') else [])}
    values=[_plot_array_values(trace['y']) for trace in metadata['figure']['data']]
    assert len(values)==len(expected_values)
    for actual,expected in zip(values,expected_values):assert actual==pytest.approx(expected)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,
        receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    output=artifact['target']['chart_binding']['output_scope']
    expected_scope={'granularity':'aggregate','fields':expected_fields,'row_scope':row_scope}
    if mode.startswith('comparison'):expected_scope['reference_date']='2026-09-10T00:00:00'
    assert output==expected_scope
    original_scope,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(original_scope,grants,authorization,rows,claims,artifacts,effects)
    assert (artifact['id'] not in excluded) is allow_all
    public=tool_display_projection(loop.context,receipt,result.to_web())
    assert result.data['artifact_path'] not in public['summary']
    loop._auto_save()
    assert not any(row.get('id')==artifact['id'] for row in public_artifacts(loop.session_id,context=loop.context))
    if allow_all:_publish_scoped_chart_fixture(loop,rid,'Original result values')
    for projected in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row.get('id')==artifact['id'] for row in projected) is allow_all
    assert meta_path.read_bytes()==raw and len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'result_source'),original)


@pytest.mark.parametrize('mode',['direct_default','direct_time','curve_result'])
@pytest.mark.parametrize('window',['union','excludes_last','unknown_date','unknown_column'])
def test_chart_date_disclosure_uses_the_explicit_column_and_complete_original_source_bound(core_engine,monkeypatch,mode,window):
    import json
    import pandas as pd
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.tools.chart_contract import _plot_array_values
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    dates=['2026-09-01','2026-09-10','2026-09-10']
    original=pd.DataFrame({'when':dates,'amount':[10,20,30]})
    if mode=='curve_result':
        original=pd.DataFrame({'when':dates+['2026-09-10','2026-09-10'],
                               'age':[1,2,3,4,5],'value':[10,20,40,80,160]})
    if window=='unknown_date':original.loc[1,'when']=None
    if mode=='direct_time':original['when']=pd.to_datetime(original['when'])
    persist_original_data(loop,'date_source',original)
    methods=(['top_n','create_chart'] if window=='union' else ['create_chart']) if mode!='curve_result' else ['curve_fitting','create_chart']
    native_operation_request(loop,'Compute the original chart; disclose values only within these exact two date windows, using when as the date column.',methods)
    permission=scope(datasets=('date_source',),operations=('description','chart'))
    rows={'period_a':'2026-09-01~2026-09-01',
          'period_b':'2026-09-02~2026-09-02' if window=='excludes_last' else '2026-09-10~2026-09-10',
          'filters':{'date_column':'absent' if window=='unknown_column' else 'when'}}
    fields=['age','value'] if mode=='curve_result' else ['amount','when'] if mode=='direct_time' else ['amount']
    permission['output_limits']=[{'source_ref':'date_source','fields':fields,'row_scope':rows,
        'granularities':['records'] if mode=='direct_default' else ['aggregate','records'] if mode=='direct_time' else ['aggregate']}]
    args={'chart_type':'line','data':'date_source','purpose':'evidence' if window=='union' else 'exploratory','title':'Original observations'}
    if mode=='direct_time':args.update(x_col='when',y_col='amount',aggregation='sum')
    first={'name':'date_source','x_col':'age','y_col':'value','zero_values':'keep'} if mode=='curve_result' else {'name':'date_source','sort_by':'amount','ascending':True,'n':3,'columns':'when,amount' if mode=='direct_time' else 'amount'}
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('actual_first',methods[0],first if methods[0]!='create_chart' else args)])
    if mode=='curve_result':
        rid,curve=native_tool_receipt(loop,'registry','curve_fitting',first)
        assert [point['y'] for point in curve['points']]==[10,20,40,80,160]
        producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        args.update(result_ref=producer['detail_ref']['path'],x_col='x',y_col='actual')
    elif window=='union':
        producer_id,ranking=native_tool_receipt(loop,'registry','top_n',first)
        assert producer_id and [row['amount'] for row in ranking['records']]==[10,20,30]
        producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==producer_id)
    if window=='union':
        from data_agent.agent.publication import runtime
        from data_agent.agent.publication.products import read_products
        proofs,_=read_products(loop.context.analysis_state,producer)
        proof,=[row for row in proofs if row['basis_refs'][0]['result_path']==(['points'] if mode=='curve_result' else ['records'])]
        runtime.publication_prompt(loop)
        assert any(row['ref']==proof['id'] for row in model_product_slots(loop._publication_request_view).values())
        args['evidence_ids']=proof['id']
    rid,result=native_tool_receipt(loop,'registry','create_chart',args,result_kind='tool')
    assert rid and not result.is_error and result.artifacts,result
    meta_path=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    raw=meta_path.read_bytes();metadata=json.loads(raw)
    plotted=[_plot_array_values(trace['y']) for trace in metadata['figure']['data']]
    if mode=='curve_result':assert plotted==[[10,20,40,80,160]]
    elif mode=='direct_default':assert plotted==[[10,20,30]]
    else:assert plotted==[[10,30] if window=='unknown_date' else [10,50]]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,catalogue,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    assert artifact['target']['chart_binding']['output_scope']['row_scope'] is None
    original_scope,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(original_scope,grants,authorization,catalogue,claims,artifacts,effects)
    visible=window=='union'
    assert (artifact['id'] not in excluded) is visible
    public=tool_display_projection(loop.context,receipt,result.to_web())
    assert result.data['artifact_path'] not in public['summary']
    loop._auto_save()
    assert not any(row.get('id')==artifact['id'] for row in public_artifacts(loop.session_id,context=loop.context))
    if visible:_publish_scoped_chart_fixture(loop,rid,'Original observations')
    for projected in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row.get('id')==artifact['id'] for row in projected) is visible
    assert meta_path.read_bytes()==raw and len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'date_source'),original)
