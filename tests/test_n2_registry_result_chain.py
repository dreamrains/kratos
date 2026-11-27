"""Sealed r4 behavior and legal ordinary-entry witnesses; Provider stays disabled.

Fixed authors test the offered contracts and actual execution/consumers. They
do not establish natural discovery or independent semantic-review quality.
"""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_n2_publication_simplification import ReceiptAuthor, ACTION
from tests.test_n2_request_delivery import RemainingReview
from tests.support.publication_runtime import published_refs


R4 = Path('artifacts/n2-natural-20261110-r4')


def test_sdk_metadata_omits_host_dispatch_pointers_without_changing_any_argument_contract(engine):
    from data_agent.tools.registry import registry

    observed = []
    for entry in registry.catalogue():
        tool = registry.get(entry['name'])
        capability = tool.capability
        if capability is None or not capability.output_contract:
            continue
        original = deepcopy(capability.output_contract)
        parameters = deepcopy(tool.argument_schema())
        definition = tool.to_llm_schema()
        metadata = json.loads(definition['description'].split('\n能力与前提：', 1)[1])
        assert definition['parameters'] == parameters
        assert 'adapter' not in metadata['output_contract'] and 'effect_adapter' not in metadata['output_contract']
        for key, value in original.items():
            if key not in {'adapter', 'effect_adapter'}:
                assert metadata['output_contract'][key] == value
        assert capability.output_contract == original
        observed.append(tool.name)
    assert {'compare_periods', 'describe_dataset', 'curve_fitting', 'derive_field'} <= set(observed)


def original(name):
    with ZipFile(R4/'natural-run.zip') as z:
        raw = z.read('tmp/n2-real-1110-r4a/'+name)
    if name.startswith('provider-requests/'):
        number, kind = Path(name).stem.split('-')
        closeout = json.loads((R4/'provider-closeout.json').read_text('utf-8'))
        row = next(c for c in closeout['calls'] if c['call']==int(number))
        assert 'sha256:'+hashlib.sha256(raw).hexdigest()==row[kind+'_sha256']
    return raw


def r4_stimuli():
    req = json.loads(original('provider-requests/0011-request.json'))
    queries = [json.loads(call['function']['arguments'])['keyword']
               for m in req['messages'] for call in m.get('tool_calls', [])
               if call['function']['name']=='tool_search']
    assert queries[-2:]==['分组聚合窗口汇总','aggregate']
    chunks = json.loads(original('provider-requests/0011-response.json'))
    args = json.loads(''.join(t['function'].get('arguments','') for x in chunks
        for c in x['choices'] for t in c.get('delta',{}).get('tool_calls') or []))
    prompt = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M01']['prompts'][3]
    return queries[-2:], args, prompt


@pytest.mark.parametrize('query',['分组聚合窗口汇总','aggregate','双窗口成本每单','original_question'])
def test_sealed_search_and_named_near_misses_do_not_hide_identity_detail(engine, tmp_path, query):
    from data_agent.tools.registry import registry
    loop,_ = engine
    queries,_,prompt = r4_stimuli()
    assert queries==['分组聚合窗口汇总','aggregate']
    actual_query = prompt if query=='original_question' else query
    class MetadataReview(RemainingReview):
        def chat(self,messages,system='',**kw):
            response=super().chat(messages,system=system,**kw)
            if self.wire:
                raw=json.loads(response.text)
                for slot,part in self.wire[-1]['parts'].items():
                    if part['kind']=='request':raw['decisions'][slot]={'disposition':'gap','reason':'尚未执行原双窗计算。'}
                response.text=json.dumps(raw,ensure_ascii=False)
            return response
    main=ReceiptAuthor([('tool_search',{'keyword':actual_query}),
        ('tool_search',{'keyword':'compare_periods'})],lambda row:False,
        [{'purpose':'interpretation','text':'目录详情只用于导航，不构成业务计算结果。'}], authorization_permissions='all')
    loop.client,loop.auxiliary_llm_client=main,MetadataReview(authorization_permissions='all')
    loop.auxiliary_llm_client.review_originals.add(prompt)
    loop.auxiliary_llm_client.review_texts.update(['目录详情只用于导航，不构成业务计算结果。'])
    declare_review_original(loop,original=prompt)
    loop.run_turn_structured(prompt)
    assert not main.errors,main.errors
    returned=[json.loads(m['content']) for m in loop.messages if m.get('name')=='tool_search' and m['role']=='tool']
    search,detail=returned
    catalogue = registry.catalogue()
    comparison, = [row for row in catalogue if row['name']=='compare_periods']
    assert 'ratio_of_sums' in comparison['description'] and '窗口' in comparison['description']
    assert detail['details']==loop._project_tool_definitions({'compare_periods'})
    assert detail['details'][0]['parameters']==registry.get('compare_periods').argument_schema()
    assert search['matches']==search['returned']==len(search['tools'])
    if query=='分组聚合窗口汇总':
        assert not search['tools']  # Original zero hit is legal; directory remains usable.
    (tmp_path/'discovery.json').write_text(json.dumps(dict(query=actual_query,search=search,
        catalogue=catalogue,detail=detail,layer='sealed metadata/normal owner; not natural-model acceptance'),ensure_ascii=False),'utf-8')


@pytest.mark.parametrize('mode',['native','python','original_dataframe','boolean_measurement','read_set'])
def test_r4_window_contract_through_http_execution_publication_and_cold_consumers(http_engine,tmp_path,mode):
    from tests.test_shared_contract_normal_chains import _app,_events,_answer,_cold_refresh_answer
    queries,args,prompt = r4_stimuli()
    raw=original('fixtures/M01-action.csv')
    assert hashlib.sha256(raw).hexdigest()=='a5374e58a931846541c13841523e1378a4525b9ce8dcab2cdd3837e74f0a8fc5'
    args=deepcopy(args)
    if mode=='read_set':
        args['code']="result={'window_comparison': []}"
    elif mode=='boolean_measurement':
        args['code']=args['code'].replace("'window_comparison': table,", "'window_comparison': table.to_dict(orient='records'),")
    elif mode=='python':
        args['code']=args['code'].replace("'window_comparison': table,", "'window_comparison': table.to_dict(orient='records'),")
        args['code']=args['code'].replace("'formula_row_consistent': row_consistent,", "'formula_row_consistent': [{'consistent': row_consistent}],")
        args['outputs'][1]['kind']='table'
    actions=[('start_analysis',{'datasets':['M01-action']})]
    actions += [('tool_search',{'keyword':q}) for q in queries]
    actions += [('tool_search',{'keyword':prompt}),('tool_search',{'keyword':'compare_periods' if mode=='native' else 'run_python'})]
    if mode=='native':
        params={'name':'M01-action','date_col':'date','period_a':'2026-09-07~2026-09-13',
            'period_b':'2026-09-14~2026-09-20','metrics':['amount','campaign_cost','net_contribution','orders',
            {'name':'cost_per_order','formula':{'operator':'ratio_of_sums','numerator':'campaign_cost','denominator':'orders'}}]}
        actions.append(('compare_periods',params))
    else:actions.append(('run_python',args))
    legal=mode in {'native','python'}
    class Author(ReceiptAuthor):
        permitted_catalogue_seen = False

        def chat(self,messages,system='',tools=None,**kw):
            if '<tool_catalogue>' in system:
                # Compact one-line-per-capability catalogue: name, origin, text.
                catalogue=[{'name': line[2:].split(' [', 1)[0],
                            'description': line.split(']: ', 1)[1]}
                           for line in system.split('<tool_catalogue>\n',1)[1].split('\n仅为',1)[0].splitlines()
                           if line.startswith('- ')]
                if any(r['name']=='compare_periods' and 'ratio_of_sums' in r['description'] for r in catalogue):
                    self.permitted_catalogue_seen = True
            self.offered.append(deepcopy(tools))
            return super().chat(messages,system=system,tools=tools,**kw)
    def selected(row):
        if mode=='native':return bool(row.get('members'))
        return row['kind']=='claim' and row.get('target',{}).get('tool')=='run_python'
    main=Author(actions,selected,[{'purpose':'interpretation','text':'净贡献随金额增加，但窗口成本每单也上升。所示为当前文件的描述性比较，不证明活动效果。'},
        {'purpose':'conditional_action','text':ACTION}] if legal else [], authorization_permissions='all')
    main.offered=[]
    reviewer=RemainingReview(authorization_permissions='all')
    if mode=='python':
        table=[dict(window='A: 2026-09-07~2026-09-13', days=7, amount_sum=700,
                    campaign_cost_sum=140, net_contribution_sum=560, orders_sum=70, cost_per_order=2.0),
               dict(window='B: 2026-09-14~2026-09-20', days=7, amount_sum=770,
                    campaign_cost_sum=175, net_contribution_sum=595, orders_sum=77, cost_per_order=175/77)]
        originals={'window_comparison':table, 'formula_row_consistent':[{'consistent':True}],
            'w1_days':7,'w2_days':7,'w1_amount':700,'w2_amount':770,'w1_cost':140,'w2_cost':175,
            'w1_net':560,'w2_net':595,'w1_orders':70,'w2_orders':77,
            'w1_cost_per_order':2.0,'w2_cost_per_order':175/77}
        disclosed=[{key:value} for key,value in originals.items()]
        disclosed.extend({'M01-action':{key:value}} for key,value in {
            'fields':['date','amount','campaign_cost','net_contribution','orders'],'rows':14,'row_scopes':[]}.items())
        reviewer.review_execution_data.update(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
                                              for value in disclosed)
    from tests.test_llm_app_transport import RawTransport
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    class Capture(RawTransport):
        def __call__(self,**kwargs):
            self.payloads.append(deepcopy({k:v for k,v in kwargs.items() if k not in {'api_key','api_base'}}))
            return super().__call__(**kwargs)
    raw_transport=Capture(main,'none')
    raw_transport.payloads=[]
    sdk_client=LLMClient(model_id='openai/glm-5.3',max_tokens=65536,timeout=600,
        transport=raw_transport,request_policy=ONE_SHOT)
    app,manager=_app(sdk_client,reviewer)
    sid='r4_result_'+mode
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(raw),'M01-action.csv')},content_type='multipart/form-data').get_json()
        main.tickets={'M01-action':ticket}
        reviewer.review_originals.add(prompt)
        reviewer.review_texts.update(['净贡献随金额增加，但窗口成本每单也上升。所示为当前文件的描述性比较，不证明活动效果。',ACTION])
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':prompt,'uploads':[ticket]}))
        assert not main.errors,main.errors
        assert main.permitted_catalogue_seen
        permission, = reviewer.authorization_requests
        method = 'compare_periods' if mode=='native' else 'run_python'
        action, = permission['proposed_actions'].values()
        assert action['name'] == 'load_data'
        loop=manager.get(sid)
        loaded, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_data']
        assert loaded['arguments']['source'] == 'upload:'+ticket['upload_id']
        assert loaded['arguments']['name'] == 'M01-action'
        actual_calls = [call['function'] for message in loop.messages for call in message.get('tool_calls',())
                        if call['function']['name']==method]
        assert len(actual_calls)==1
        assert json.loads(actual_calls[0]['arguments']) == (params if mode=='native' else args)
        messages=[m for m in loop.messages if m.get('name')=='run_python' and m['role']=='tool']
        if not legal:
            issue=next(m['tool_issue'] for m in messages if 'tool_issue' in m)
            assert issue['code']=={'original_dataframe':'sandbox_result_json','boolean_measurement':'sandbox_output_type','read_set':'sandbox_read_set'}[mode]
            assert issue['recoverability']==('stop' if mode=='read_set' else 'correct_proposal') and issue['phase']=='result'
            assert issue['path']==({'original_dataframe':['result_data'],'boolean_measurement':['outputs',1],'read_set':['inputs']}[mode])
            assert not any(r['tool_name']=='run_python' for r in loop.context.analysis_state.tool_receipts)
            if mode=='read_set':
                assert any(kind=='turn_end' and data['status']=='failed' for kind,data in events)
                assert not loop.context.analysis_state.accepted_answers
            (tmp_path/'illegal.json').write_text(json.dumps(dict(events=events,messages=messages),ensure_ascii=False),'utf-8')
            return
        _,saved,answer=_answer(http,manager,sid,events)
    assert ACTION in answer['body'] and '成本每单也上升' in answer['body']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')]
    if mode=='native':
        compare,=[c for c in claims if isinstance(c['value'],dict) and 'cost_per_order' in c['value']]
        assert compare['value']['net_contribution']['period_a']==560
        assert compare['value']['net_contribution']['period_b']==595
        assert compare['value']['cost_per_order']['period_a']==2
        assert compare['value']['cost_per_order']['period_b']==round(175/77,4)  # Original native four-place statistic.
    else:
        values=[c['value'] for c in claims]
        assert [{'consistent':True}] in values
        table,=[v for v in values if isinstance(v,list) and len(v)==2 and 'amount_sum' in v[0]]
        assert [(r['amount_sum'],r['campaign_cost_sum'],r['net_contribution_sum'],r['orders_sum']) for r in table]==[(700,140,560,70),(770,175,595,77)]
        assert table[1]['cost_per_order']==pytest.approx(175/77)
        assert not any(type(v) is bool for v in values)
    assert len(reviewer.wire)==1
    method='compare_periods' if mode=='native' else 'run_python'
    offered=[t['function'] for request in raw_transport.payloads for t in request.get('tools',[]) if t['function']['name']==method]
    assert offered and all(t['parameters']['additionalProperties'] is False for t in offered)
    assert all(request['num_retries']==0 for request in raw_transport.payloads)
    _cold_refresh_answer(http_engine[1],sid,saved,answer)
    (tmp_path/'legal-chain.json').write_text(json.dumps(dict(events=events,answer=answer,
        requests=raw_transport.payloads,review=reviewer.wire,layer='actual SDK seam/local ordinary-entry contracts, not natural discovery or semantic acceptance'),ensure_ascii=False),'utf-8')
