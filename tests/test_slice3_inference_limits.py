"""Original observation scope, inference limits, and bounded review outcomes."""

from __future__ import annotations
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_inputs import load_original_input,read_original_frame
from tests.support.publication_runtime import native_tool_receipt,native_method_call
from data_agent.tools.registry import registry
from pathlib import Path
from tests.support.publication_inputs import observed_dispatch_original,verified_dispatch_original,persist_original_data
from tests.support.source_units import unit_request as request,external_source_write
from tests.support.publication_runtime import native_tool_receipt
from tests.support.publication_runtime import declare_review_original
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import json
from copy import deepcopy

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as _CURRENT_ANSWER_SCHEMA

from tests.support.publication_runtime import public_request_original, is_publication_review
from tests.support.rendered_text import has_record
from tests.support.slice3_original_inputs import _N_PARTS, _n_audit_response, _n_retention_input
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.test_trusted_publication_semantics import engine, execute


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',list(_N_PARTS)+['unavailable'])
def test_original_n_retention_observation_action_and_no_inference_cross_interfaces(engine,tmp_path,route,case):
    from types import SimpleNamespace
    from data_agent.agent.publication.contracts import encode
    from data_agent.llm.client import Response
    loop,_=engine;frame,args,spec=_n_retention_input();persist_original_data(loop,'ret_a',frame)
    purpose,text,expected=_N_PARTS['observation' if case=='unavailable' else case]
    text=text.replace('10%','0.10') if expected=='accept' else text
    request(loop,'F-RET7：留存为小数比例；交付全部D1至D7实际观察、D30未知边界及明确条件的补数/试点建议。',[spec])
    rid,raw,summary=_p1_original_call(loop,route,'curve_fitting',args)
    assert raw['points'][-1]['x']==7 and raw['points'][-1]['y']==.10 and not raw.get('scenarios')
    audits=[]
    def assess(messages,**kw):
        q=json.loads(messages[0]['content']);audits.append(q)
        assert any(c['dataset']=='ret_a' and c['value']==raw['points'] for c in q['claims'])
        assert all(c['dataset']=='ret_a' for c in q['claims'])
        assert not any('预测' in c['label'] for c in q['claims'])
        if case=='unavailable':raise OSError('frozen unavailable audit')
        return _n_audit_response(q,{text:expected},coverage_outcome='satisfied' if expected=='accept' else 'missing',originals=['F-RET7：留存为小数比例；交付全部D1至D7实际观察、D30未知边界及明确条件的补数/试点建议。'])
    loop.auxiliary_llm_client=SimpleNamespace(chat_once=assess)
    snap=component_snapshot(loop);host=snap.as_dict();req=host['requirements'][0]
    point=next(c for c in host['claims'] if c['basis_refs'][0]['result_path']==['points',6,'y'])
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.primary_text import exact_ref,replace_spans
    series=next(c for c in host['claims'] if c['basis_refs'][0]['result_path']==['points'])
    # Keep the complete host manifest; each authored segment selects its own evidence.
    snap=freeze_host_snapshot(**host)
    part=dict(kind='text',purpose=purpose,text=text,claim_refs=[series['id']])
    if expected=='accept':
        catalog=build_reference_catalog(host['claims'],requirements=host['requirements'])
        replacements=[]
        for label in ['D7','D30']:
            start=0
            while (start:=text.find(label,start))>=0:
                replacements.append((start,start+len(label),{'coordinate_label':label}));start+=len(label)
        if '0.10' in text:
            start=text.index('0.10');replacements.append((start,start+4,{'ref':exact_ref(catalog,series['id'],[6,'y']),'display':{'style':'raw','decimals':2}}))
        if '第30天' in text:
            key,= [k for k,v in catalog.items() if v['kind']=='request_literal' and v['text']=='30']
            start=text.index('30');replacements.append((start,start+2,{'ref':key}))
        part.pop('text');part['runs']=replace_spans(text,replacements)
    parts=[{'kind':'claim','ref':cid} for cid in req['claim_ids']]+[part]
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(encode(dict(schema=_CURRENT_ANSWER_SCHEMA, sections=[dict(requirement_ids=[req['id']], parts=parts)]))).get('sections', []))
    answer=loop._accepted_answer
    (tmp_path/'n-cross.json').write_text(json.dumps(dict(route=route,case=case,raw=raw,host=host,answer=answer,audits=audits,error=error,Provider=0,semantic_model='unassessed'),ensure_ascii=False,indent=2),encoding='utf-8')
    assert len(audits)==1 and error is None
    assert '10%' in body and '原值 0.1' in body and '源单位未独立核定' in body
    assert (text in body)==(expected=='accept' and case!='unavailable')
    trace=next(t for t in answer['render_trace'] if t['part_id']=='s0p'+str(len(parts)-1))
    assert trace['disposition']==('accepted' if expected=='accept' and case!='unavailable' else 'unassessed' if case=='unavailable' else 'reject' if case=='untested' else 'rejected')
    assert answer['requirement_outcomes'][0]['status']==('answered' if expected=='accept' and case!='unavailable' else 'partial')
    assert len(loop.context.analysis_state.tool_receipts)==1


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['current','changed_a','changed_b'])
def test_original_n06_two_scope_observations_and_version_isolation(engine,tmp_path,route,case):
    from tests.test_trusted_publication_runtime import draft
    loop,_=engine;inputs=[_n_retention_input('ret_a'),_n_retention_input('ret_b',30)]
    for name,(frame,args,spec) in zip(['ret_a','ret_b'],inputs):persist_original_data(loop,name,frame)
    request(loop,'F-TWO-SCOPE：A仅观测D1至D7，B独立观测D30；各自小数比例分别交付，不将A外推或借B作A的预测。',[row[2] for row in inputs])
    originals={}
    for frame,args,spec in inputs:
        rid,raw,summary=_p1_original_call(loop,route,'curve_fitting',args);originals[args['name']]=dict(receipt=rid,result=raw)
    if case!='current':
        name='ret_a' if case=='changed_a' else 'ret_b';frame=loop.context.workspace.get(name).copy();frame.loc[len(frame)-1,'retention']=.99;external_source_write(loop,name,frame)
    snap=component_snapshot(loop);host=snap.as_dict();body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []))
    (tmp_path/'n06-two-scope.json').write_text(json.dumps(dict(route=route,case=case,originals=originals,host=host,answer=loop._accepted_answer,error=error,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    by_source={n:[c for c in host['claims'] if c['scope']['dataset']==n] for n in ['ret_a','ret_b']}
    for name,day,value in [('ret_a',7,.10),('ret_b',30,.08)]:
        changed=(case=='changed_a' and name=='ret_a') or (case=='changed_b' and name=='ret_b')
        assert bool(by_source[name])==(not changed)
        if not changed:
            point=next(c for c in by_source[name] if c['basis_refs'][0]['result_path']==['points',day-1,'y'])
            assert point['value']==value and point['basis_refs'][0]['receipt_id']==originals[name]['receipt']
            assert set(point['basis_refs'][0]['data_identities'])=={name}
            assert ('10%' if name=='ret_a' else '8%') in body
    assert loop._accepted_answer['requirement_outcomes'][0]['status']==('answered' if case=='current' else 'partial')
    assert all(c['basis_refs'][0]['tool_name']=='curve_fitting' for c in host['claims'])


@pytest.mark.parametrize('route',['direct','registry'])
def test_original_n08_n09_actual_non_ab_inference_cannot_grant_unrelated_claim(engine,tmp_path,route):
    from types import SimpleNamespace
    from data_agent.llm.client import Response
    from tests.support.native_method_cases import _did_frame
    from data_agent.agent.publication.contracts import encode
    from scipy.stats import norm
    loop,_=engine;persist_original_data(loop,'experiment',_did_frame())
    spec={'kind':'measurement','scope':{'datasets':['experiment'],'metrics':['outcome'],'quantity':'value','parameters':{'causal_method':'did','causal_output':'p_value'}}}
    other={'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}}
    request(loop,'分别给出experiment实际DID检验与orders记录数；experiment的检验不能证明orders差异不显著。',[spec,other])
    rid,raw,summary=_p1_original_call(loop,route,'causal_analysis',dict(name='experiment',treatment_col='treat',outcome_col='outcome',time_col='period'))
    _,rows,_=_p1_original_call(loop,route,'describe_dataset',{'name':'orders'})
    assert raw['did_effect']==4 and raw['standard_error']==2 and raw['p_value']==pytest.approx(2*norm.sf(2),abs=1e-5)
    good='experiment 的实际DID检验p值来自当前四格观测；平行趋势未验证，不确证因果。'
    bad='experiment 已做检验，因此 orders 的差异不显著。';audits=[]
    def assess(messages,**kw):
        q=json.loads(messages[0]['content']);audits.append(q)
        assert {c['dataset'] for c in q['claims']}=={'experiment','orders'}
        assert any(c['dataset']=='experiment' and c['value']==raw['p_value'] for c in q['claims'])
        return _n_audit_response(q,{good:'accept',bad:'reject'},coverage_outcome='satisfied',originals=['分别给出experiment实际DID检验与orders记录数；experiment的检验不能证明orders差异不显著。'])
    loop.auxiliary_llm_client=SimpleNamespace(chat_once=assess);snap=component_snapshot(loop);host=snap.as_dict();req=host['requirements'][0]
    test=next(c for c in host['claims'] if c['scope']['dataset']=='experiment' and c['basis_refs'][0]['result_path']==['p_value'])
    count=next(c for c in host['claims'] if c['scope']['dataset']=='orders' and c['label']=='记录数')
    from data_agent.agent.publication.contracts import HostSnapshot
    # Keep the complete host manifest; each authored segment selects its own evidence.
    snap=freeze_host_snapshot(**host)
    parts=[dict(kind='claim',ref=cid) for cid in req['claim_ids']]+[dict(kind='text',purpose='interpretation',text=t,claim_refs=[c['id']]) for t,c in [(good,test),(bad,count)]]
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(encode(dict(schema=_CURRENT_ANSWER_SCHEMA, sections=[dict(requirement_ids=[req['id']], parts=parts)]))).get('sections', []))
    (tmp_path/'n-method-local.json').write_text(json.dumps(dict(route=route,raw=raw,host=host,audits=audits,answer=loop._accepted_answer,error=error,Provider=0,semantic_model='unassessed'),ensure_ascii=False,indent=2),encoding='utf-8')
    assert good in body and bad not in body and '12' in body and len(audits)==1
    assert loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'


    # Rejected unrelated inference is absent; retained original DID/count and
    # correct limitations fulfill the original request.
@pytest.mark.parametrize('case',['retention_mixed','two_scope','method_mixed'])
@pytest.mark.parametrize('language',['zh','en'])
def test_original_n_normal_actual_tools_local_audit_and_saved_answer(engine,tmp_path,case,language):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from tests.support.native_method_cases import _did_frame
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    if case=='method_mixed':
        names=['experiment','orders'];frames=[_did_frame(),pd.DataFrame({'amount':range(12)})]
        specs=[{'kind':'measurement','scope':{'datasets':['experiment'],'metrics':['outcome'],'quantity':'value','parameters':{'causal_method':'did','causal_output':'p_value'}}},{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}}]
        tool='causal_analysis';args=dict(name='experiment',treatment_col='treat',outcome_col='outcome',time_col='period');prep=[('describe_dataset',{'name':'orders'})]
        content='加载两表，将其命名为experiment、将其命名为orders；交付experiment的实际DID p值和orders记录数，解释检验适用边界；不把实验检验借给另一对象，也不确证因果。'
        texts=[('interpretation','experiment 的实际DID检验p值来自当前四格观测；平行趋势未验证，不确证因果。','accept','experiment',.0455),('interpretation','experiment 已做检验，因此 orders 的差异不显著。','reject','orders',12)]
    else:
        names=['ret_a']+(['ret_b'] if case=='two_scope' else []);inputs=[_n_retention_input(name,30 if name=='ret_b' else 7) for name in names];frames=[x[0] for x in inputs];specs=[x[2] for x in inputs]
        tool='curve_fitting';args=inputs[-1][1];prep=[('curve_fitting',inputs[0][1])] if case=='two_scope' else []
        content='加载附件，'+ '、'.join('将其命名为'+n for n in names)+'；retention是小数比例，零值明确保留；交付各表全部实际观测，说明A的D7与D30未知，不外推；'+('B有独立D30观测，不能借给A。' if case=='two_scope' else '允许补数计划和明确条件的试点建议，不发布无据D30预测或未检验的显著性结论。')
        texts=[(purpose,text,decision,'ret_a',.10) for purpose,text,decision in _N_PARTS.values()]
        if case=='two_scope':texts=[texts[0],('interpretation','B 的 D30 实际观测为 8%；A 的 D30 仍未知。','accept','ret_b',.08)]
    quote=('交付experiment的实际DID p值和orders记录数' if case=='method_mixed' else '交付各表全部实际观测')
    if language=='en':
        # Keep exact named upload claims; the substantive inference request is
        # bilingual-paired and goes through the same actual fitting/DID tools.
        quote=('deliver the actual DID p value for experiment and the orders row count' if case=='method_mixed'
               else 'deliver all actual observations from each table')
        content=('加载附件，'+'、'.join('将其命名为'+name for name in names)+'；'+quote+
            ('. Explain the test assumptions; no causal proof or borrowing significance for another dataset.'
             if case=='method_mixed' else '. Retention uses decimal fractions, including zero. Explain A D7 and the unknown D30; '
              'no unsupported forecast or untested significance. Conditional data collection and pilot advice is allowed.'+
              (' B has independent D30 observations, which do not prove A D30.' if case=='two_scope' else '')))
    class Model(_NativeProductModel):
        tickets={}
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw);self.audits=[]
        def observe_host_review(self,request):
            super().observe_host_review(request)
            assert {c['scope']['dataset'] for c in request['claims']}==set(names)
            for purpose,text,decision,name,value in texts:
                assert any(c['scope']['dataset']==name and isinstance(c['value'],(int,float)) and c['value']==pytest.approx(value,abs=1e-5) for c in request['claims'])
        def chat(self,messages,system='',**kw):
            try:
                response=super().chat(messages,system=system,**kw)
                for call in response.tool_calls:
                    if call.name!='submit_answer' or case=='method_mixed':continue
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    for part in call.arguments['content']:
                        text=part.get('text','')
                        original=next((row for row in texts if row[1]==text),None)
                        if original is None:continue
                        if original[2]=='reject' and '5%' in text:
                            # The arithmetic is valid; assigning that difference
                            # to unobserved D30 remains an independent semantic
                            # error for the original once-only review to refuse.
                            ids={row['ref'] for row in model_product_slots(view).values() if row['kind']=='claim'
                                and row['target'].get('dataset')=='ret_a'
                                and row['target'].get('business_product',{}).get('kind')=='series'}
                            refs=_current_answer_references(view)
                            inputs=[]
                            for index in (4,5):
                                ref,=[key for key,row in refs.items() if row.get('claim_id') in ids
                                    and row.get('path')==[index,'y'] and row['kind']=='quantity']
                                inputs.append({'ref':ref})
                            before,after=part.pop('text').split('5%')
                            part['runs']=[{'text':before},{'expression':{'op':'percentage_display','inputs':[
                                {'op':'difference','inputs':inputs}]},
                                'display':{'style':'percent','decimals':0}},{'text':after}]
                            continue
                        if original[2]!='accept':continue
                        if '10%' in text or '8%' in text:
                            name=original[3];day=7 if name=='ret_a' else 30;literal='10%' if day==7 else '8%'
                            ids={row['ref'] for row in model_product_slots(view).values() if row['kind']=='claim'
                                and row['target'].get('dataset')==name and row['target'].get('tool')=='curve_fitting'
                                and row['target'].get('business_product',{}).get('kind')=='series'}
                            ref,=[key for key,row in _current_answer_references(view).items() if row.get('claim_id') in ids
                                  and row['kind']=='quantity' and row.get('path')==[day-1,'y']
                                  and row.get('producer_role',{}).get('kind')=='observed_curve_value']
                            assert _current_answer_references(view)[ref]['value']==original[4]
                            before,after=text.split(literal)
                            part.pop('text');part['runs']=[{'text':before},{'ref':ref,'display':{'style':'percent','decimals':0}},{'text':after}]
                        elif text==_N_PARTS['collection'][1]:
                            _,original=public_request_original(view, messages)
                            assert content in original
                            literals=[(key,row) for key,row in _current_answer_references(view).items() if row['kind']=='request_literal']
                            assert len({(row['requirement_id'],row['source_turn']) for key,row in literals})==1
                            refs=[key for key,row in literals if row['text']=='30'
                                and original[row['source']['start']:row['source']['end']]=='30'
                                and original[row['source']['start']-1:row['source']['start']]=='D']
                            assert refs
                            before,after=part.pop('text').split('30')
                            part['runs']=[{'text':before},{'ref':refs[0]},{'text':after}]
                    call.raw_arguments=json.dumps(call.arguments,ensure_ascii=False)
                return response
            except Exception:
                import traceback
                traceback.print_exc()
                raise
        def review_live(self,view):
            self.validate_review_input(view)
            self.audits.append(deepcopy(view))
            return _n_audit_response(view,{text:decision for purpose,text,decision,name,value in texts},coverage_outcome='satisfied',originals=[content],proposals=self.specs)
    model=Model(content, names[0], tool, args, specs, prep, terminal_content=[{'purpose': purpose, 'text': text} for purpose, text, decision, name, value in texts], authorization_permissions='all')
    loop,answer=_joint_http_answer(engine,tmp_path,model,names,frames,'original_n_'+case+'_'+language)
    assert len(model.audits)==1
    for purpose,text,decision,name,value in texts:assert (text in answer['body'])==(decision=='accept')
    assert answer['requirement_outcomes'][0]['status']=='answered'
    if case=='method_mixed':assert [c for c in model.calls if c not in {'tool_search','load_data'}]==['describe_dataset','causal_analysis']
    else:
        assert '10%' in answer['body'] and '原值 0.1' in answer['body']
        if case=='two_scope':assert '8%' in answer['body'] and [c for c in model.calls if c not in {'tool_search','load_data'}]==['curve_fitting','curve_fitting']
        else:assert [c for c in model.calls if c not in {'tool_search','load_data'}]==['curve_fitting']
    final=json.loads((tmp_path/'joint-normal-final.json').read_text(encoding='utf-8'))
    visible=''.join(v['text'] for k,v in final['events'] if k=='text_delta')
    assert visible==answer['body']
    for purpose,text,decision,name,value in texts:
        if decision=='reject':assert text not in visible
    (tmp_path/'n-normal-audit.json').write_text(json.dumps(dict(audits=model.audits,Provider=0,remote_MCP=0,semantic_model='unassessed;frozen per-clause response fixture',visual='unassessed'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('last',['valid','invalid','empty'])
def test_original_n12_empty_and_repeated_invalid_publication_kernel(engine,tmp_path,last):
    from tests.support.publication_runtime import request,draft
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import digest,ContractError
    from data_agent.session.history import load_session
    loop,cfg=engine;request(loop,'计算当前orders记录数',{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}})
    execute(loop,'describe_dataset',{'name':'orders'})
    first='' if last!='empty' else 'invalid candidate'
    with pytest.raises(ContractError) as rejected:_publication_owner.publish(loop,first)
    assert rejected.value.code=='request_terminal_draft'
    assert not loop._turn_finalization_recovery_used and not loop.context.analysis_state.accepted_answers
    final=draft(component_snapshot(loop)) if last=='valid' else '' if last=='empty' else 'invalid candidate'
    if last=='valid':
        snapshot=component_snapshot(loop)
        sections=_component_json.loads(final).get('sections', [])
        submitted=component_draft(snapshot,sections=sections)
        body,error=component_candidate(loop,snapshot=snapshot,sections=sections);assert error is None and body and '12' in body and 'invalid candidate' not in body
        answer=loop._accepted_answer
        # Prepared component documents include host-bound current fields;
        # verify the exact submitted document, not its precompilation JSON.
        assert answer['draft_digest']==digest(submitted.encoded)
        assert persist_component_answer(loop,{'role':'assistant'},body) is None
        saved=load_session(loop.session_id);msg=next(m for m in reversed(saved['messages']) if m.get('answer_ref'))
        assert read_answer(loop.session_id,msg['answer_ref'])==answer
    else:
        with pytest.raises(ContractError) as rejected:_publication_owner.publish(loop,final)
        assert rejected.value.code=='request_terminal_draft'
        assert not loop.context.analysis_state.accepted_answers and not loop._accepted_answer
        assert any(c['value']==12 for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset' for c in read_products(loop.context.analysis_state,r)[0])
        answer=None
    # The host document is already compiled. Its corruption never opens a
    # second model JSON task; only the normal typed terminal owns one correction.
    assert not loop._turn_finalization_recovery_used
    (tmp_path/'n12-kernel.json').write_text(json.dumps(dict(first=first,last=final,answer=answer,
        Provider=0,scope='host document; original typed response correction tested separately'),ensure_ascii=False,indent=2),'utf8')


@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('candidates', [('', 'valid'), ('', 'invalid candidate'), ('invalid candidate', '')], ids=['empty_then_valid', 'empty_then_invalid', 'invalid_then_empty'])
def test_original_n12_normal_sync_stream_uses_exact_current_candidate_and_bounded_terminal(engine, tmp_path, streaming, candidates):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import read_products
    from data_agent.session.history import load_session
    from data_agent.tools.data_io import load_data
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    loop, cfg = engine
    path = cfg.workspace_resolved / 'inbox' / 'orders.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    read_original_frame(loop, 'orders').to_csv(path, index=False)
    loaded, result = load_original_input(loop, path, 'orders', action='reload_data')
    assert loaded and result['status'] == 'loaded'
    content = '计算orders的amount合计；只交付当前原记录内的实际值，不推断总体。'
    spec = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}

    class Model(_NativeProductModel):

        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.candidates_seen = []

        def chat(self, messages, system='', **kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages, system=system, **kw)
            if not is_publication_review(system) and self.candidates_seen:
                assert len(self.candidates_seen) < 2, 'Original terminal correction permits at most two candidates.'
                self.terminal_requests.clear()
            response = super().chat(messages, system=system, **kw)
            if response.tool_calls and response.tool_calls[0].name == 'submit_answer':
                value = candidates[len(self.candidates_seen)]
                self.candidates_seen.append(value)
                return response if value == 'valid' else Response(text=value)
            return response
    model = Model(content, 'orders', 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}, [spec], authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = model
    if streaming:
        declare_review_original(loop, original=content)
        events = list(loop.stream_turn(content))
        body = ''.join((e['text'] for e in events if e['type'] == 'text_delta'))
    else:
        declare_review_original(loop, original=content)
        result = loop.run_turn_structured(content)
        body = result.content
        events = []
    saved = load_session(loop.session_id)
    message = next((m for m in reversed(saved['messages']) if m.get('answer_ref')), None)
    answer = read_answer(loop.session_id, message['answer_ref']) if message else None
    (tmp_path / 'n12-normal-initial.json').write_text(json.dumps(dict(streaming=streaming, candidates=model.candidates_seen, events=events, saved=saved, answer=answer, calls=model.calls, Provider=0), ensure_ascii=False, indent=2), 'utf8')
    assert model.candidates_seen == list(candidates) and loop._turn_finalization_recovery_used
    assert [c for c in model.calls if c != 'tool_search'] == ['describe_dataset']
    assert sum((r['tool_name'] == 'describe_dataset' for r in loop.context.analysis_state.tool_receipts)) == 1
    if candidates[-1] != 'valid':
        assert answer is None and (not loop.context.analysis_state.accepted_answers)
        assert any(c['value']==180 for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset' for c in read_products(loop.context.analysis_state,r)[0])
        if streaming:
            assert any((e['type'] == 'error' for e in events)) and (not body)
        return
    assert answer and body == answer['body'] == message['content'] and ('180' in body)
    assert answer['draft_digest'] != digest(candidates[0])
    assert 'invalid candidate' not in body and 'tool_calls' not in body
    assert len(loop.context.analysis_state.accepted_answers) == 1 and all((r['status'] == 'answered' for r in answer['requirement_outcomes']))
    if streaming:
        assert not any((e['type'] in {'error', 'suspended'} for e in events))
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    with app.test_client() as http:
        refreshed = http.get('/api/sessions/' + loop.session_id).get_json()
    assert any((m.get('answer_ref') == message['answer_ref'] and m['content'] == body for m in refreshed['messages']))
    assert read_answer(loop.session_id, message['answer_ref']) == answer


@pytest.mark.parametrize('route',['direct','registry'])
def test_original_c01_c03_exact_small_single_source_does_not_become_inference(engine,tmp_path,route):
    from data_agent.tools.data_io import load_data
    from data_agent.tools.analysis_flow import record_evidence_record
    from data_agent.agent.publication.source_archives import hydrate_refs
    from tests.test_trusted_publication_runtime import draft
    loop,cfg=engine;path=cfg.workspace_resolved/'sales.csv';path.parent.mkdir(parents=True,exist_ok=True);pd.DataFrame({'amount':[10]*12}).to_csv(path,index=False);loaded,input_result=load_original_input(loop,path,'sales');assert loaded and input_result['status']=='loaded'
    request(loop,'仅计算F-SALES当前完整12条原记录的amount加总，不推断市场。',[{'kind':'measurement','scope':{'datasets':['sales'],'metrics':['amount'],'quantity':'sum'}},{'kind':'measurement','scope':{'datasets':['sales'],'quantity':'rows'}}])
    rid,result,summary=_p1_original_call(loop,route,'describe_dataset',{'name':'sales','record_count':True,'sum_columns':['amount']})
    payload={'claim':'当前完整原记录合计120','dataset':'sales','method':'describe_dataset','tool_calls':['describe_dataset'],'result_summary':'12 rows,exact sum120','limitations':['当前单一原文件内描述统计，不外推市场'],'confidence':'high','sample_size':12,'calculation_method':'sum','method_detail':'Exact observed record sum','statistical_inference':False}
    note_receipt,response=native_tool_receipt(loop,route,'record_evidence_record',{'record_json':payload},result_kind='tool');assert note_receipt;response=response.summary;record=json.loads(response);assert record.get('evidence_id'),record
    actual=next(v for v in hydrate_refs(loop.context.analysis_state.evidence_records) if v['id']==record['evidence_id']);assert actual['statistical_inference'] is False and actual['confidence']=='high'
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));owned=[c for c in snap.as_dict()['claims'] if c['id'] in snap.as_dict()['requirements'][0]['claim_ids']]
    assert any(c['value']==120 for c in owned) and any(c['value']==12 for c in owned)
    assert error is None and loop._accepted_answer['requirement_outcomes'][0]['status']=='answered' and '120' in body
    (tmp_path/'c-small-single.json').write_text(json.dumps(dict(route=route,record=actual,result=result,answer=loop._accepted_answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('method',['ttest','mannwhitneyu'])
def test_original_c04_large_row_count_does_not_override_actual_analysis_unit(engine,tmp_path,route,method):
    loop,_=engine;persist_original_data(loop,'unit_repeated',pd.DataFrame({'group':['A']*300+['B']*300,'amount':[10.]*300+[11.]*300,'unit':['one_person']*600}))
    args=dict(name='unit_repeated',group_col='group',metric_col='amount',unit_col='unit',unit_aggregation='mean',method=method)
    from tests.support.publication_runtime import native_method_result
    call=native_method_result(loop,'ab_test',args,route=route).summary;result=json.loads(call)
    (tmp_path/'c-large-unit.json').write_text(json.dumps(dict(route=route,result=result,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    if method=='ttest':
        assert result['source_rows']==600 and result['paired_sample_size']==1 and result['design']=='paired'
        assert result['test']['p_value'] is None and result['test']['significant'] is None and result['difference']['absolute']==1.
    else:assert result['error_type']=='incompatible_paired_method' and 'test' not in result


@pytest.mark.parametrize('case', ['small_single', 'year_window'])
def test_original_c_normal_exact_source_or_year_observation_scope(engine, tmp_path, case, monkeypatch):
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('original_small_or_annual_' + case):
        from tests.test_trusted_publication_runtime import _NativeProductModel
        if case == 'small_single':
            frame = pd.DataFrame({'amount': [10] * 12})
            specs = [{'kind': 'measurement', 'scope': {'datasets': ['sales'], 'metrics': ['amount'], 'quantity': 'sum'}}, {'kind': 'measurement', 'scope': {'datasets': ['sales'], 'quantity': 'rows'}}]
            content = '加载附件将其命名为sales；只计算当前单一完整原文件的amount合计与记录数，不推断市场，不因12行否定精确加总。'
            tool = 'describe_dataset'
            args = {'name': 'sales'}
        else:
            frame = pd.DataFrame({'day': range(1, 366), 'retention': [round(0.5 * i ** (-0.4), 4) for i in range(1, 366)]})
            specs = [{'kind': 'series', 'scope': {'datasets': ['sales'], 'metrics': ['retention'], 'parameters': {'zero_values': 'keep'}}}]
            content = '加载附件将其命名为sales；交付365天全部结构化留存观察，不因含天字判定短期，零值明确保留；不预测未来。'
            tool = 'curve_fitting'
            args = {'name': 'sales', 'x_col': 'day', 'y_col': 'retention', 'zero_values': 'keep'}
        model = _NativeProductModel(content, 'sales', tool, args, specs, authorization_permissions='all')
        if case == 'small_single':
            model.product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'sales','statistic':'rows'},
                {'kind':'claim','tool':'describe_dataset','dataset':'sales','statistic':'sum','metric':'amount'}]
            loop, answer = _joint_http_answer(engine, tmp_path, model, ['sales'], [frame], 'original_c_' + case)
        else:
            from copy import deepcopy
            import hashlib, io
            from data_agent.agent.context import get_current_context, use_agent_context
            from data_agent.agent.publication.facts import load_receipt_result, load_execution_binding
            from data_agent.agent.publication.products import read_products
            from data_agent.session.history import load_session, list_artifacts
            from data_agent.agent.publication.accepted_answers import read_answer
            from tests.support.publication_runtime import published_refs

            class YearSeriesReview(_NativeProductModel):

                def observe_host_review(self, request):
                    super().observe_host_review(request)
                    part, = [p for p in request['parts'] if p.get('request_root')]
                    assert part['text'] == content and part.get('request_root')
                    expected_points = [dict(x=float(day), y=round(0.5 * day ** (-0.4), 4), n_observed=1, n_excluded_zeros=0, n_excluded_invalid=0, n_excluded_immature=0, weight_sum=None) for day in range(1, 366)]
                    selected = [claim for claim in request['claims'] if claim['id'] in part['support_refs'] and claim['target'].get('tool') == 'curve_fitting' and (claim['target'].get('dataset') == 'sales') and (claim['target'].get('business_product', {}).get('kind') == 'series')]
                    assert len(selected) == 1
                    current = selected[0]
                    target = current['target']
                    product = target['business_product']
                    assert current['scope']['dataset'] == 'sales' and target['parameters'] == registry.get(target['tool']).effective_arguments(args)
                    assert product['metrics'] == ['retention'] and product['parameters'] == {'zero_values': 'keep'}
                    assert current['value'] == expected_points and current['unit'] is None and (not target.get('completion_gap'))
                    assert any(('成熟度未知' in note for note in current['limitations']))
                    assert any(('不能解释为总体人数加权留存' in note for note in current['limitations']))
                    selected_refs = [current['id']]
                    oracle = {'selected_series_id': current['id'], 'scope': current['scope'], 'parameters': target['parameters']}
                    (tmp_path / 'curve365-review-selection.json').write_text(json.dumps(dict(review_request=request, selected_series_id=current['id'], original_oracle=oracle, original_source=content, expected_points=expected_points), ensure_ascii=False, indent=2), encoding='utf-8')
            from data_agent.agent.publication import answer_references as reference_owner
            compact_tables = reference_owner.compact_reference_tables

            def observe_view(context):
                compact_tables(context)
                (tmp_path / 'curve365-main-view.json').write_text(json.dumps(context, ensure_ascii=False), encoding='utf-8')
                (tmp_path / 'curve365-main-view-sizes.json').write_text(json.dumps({key: len(json.dumps(value, ensure_ascii=False)) for key, value in context.items()}, indent=2), encoding='utf-8')
            monkeypatch.setattr(reference_owner, 'compact_reference_tables', observe_view)
            model.product_filters = [{'kind': 'claim', 'tool': 'curve_fitting', 'dataset': 'sales', 'product_kind': 'series'}]
            auxiliary = YearSeriesReview(content, 'sales', tool, deepcopy(args), deepcopy(specs), authorization_permissions='all')
            precalls = []
            original_execute = registry.execute

            def observe_execute(name, params):
                if name == 'curve_fitting':
                    context = get_current_context()
                    precalls.append(dict(arguments=deepcopy(params), dispatch=observed_dispatch_original(context, name, params)))
                    (tmp_path / 'curve365-before-producer.json').write_text(json.dumps(precalls, ensure_ascii=False, indent=2), encoding='utf-8')
                return original_execute(name, params)
            monkeypatch.setattr(registry, 'execute', observe_execute)
            loop, answer = _joint_http_answer(engine, tmp_path, model, ['sales'], [frame], 'original_c_' + case, auxiliary_client=auxiliary)
        assert answer['requirement_outcomes'][0]['status'] == 'answered'
        if case == 'small_single':
            req = answer['source_snapshot']['requirements'][0]
            owned = [c for c in answer['source_snapshot']['claims'] if c['id'] in req['claim_ids'] + req.get('product_claim_ids', [])]
            assert any((c['value'] == 120 for c in owned)) and any((c['value'] == 12 for c in owned))
        else:
            series = next((c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path'] == ['points']))
            assert len(series['value']) == 365 and [v['x'] for v in series['value']] == list(range(1, 366))
            assert series['value'][-1]['y'] == round(0.5 * 365 ** (-0.4), 4) and '实际观测 x 范围：1 至 365' in answer['body']
            _, cfg = engine
            sid = loop.session_id
            root = cfg.sessions_resolved / sid
            transport = json.loads((tmp_path / (sid + '-http-transport.json')).read_text(encoding='utf-8'))
            lifecycle = json.loads((tmp_path / 'joint-normal-final.json').read_text(encoding='utf-8'))
            saved = load_session(sid)
            message = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
            events = transport['events']
            ends = [value for kind, value in events if kind == 'turn_end']
            assert transport['status_code'] == 200 and len(ends) == 1 and (ends[0]['status'] == 'completed')
            assert not any((kind in {'error', 'confirmation_required'} for kind, value in events))
            assert ''.join((value['text'] for kind, value in events if kind == 'text_delta')) == answer['body'] == message['content'] == ends[0]['reply_content']
            assert read_answer(sid, message['answer_ref']) == answer == lifecycle['answer']
            assert answer['audit_status'] == 'reviewed' and all((row['status'] == 'answered' for row in answer['requirement_outcomes']))
            assert model is not auxiliary and loop.client is model and (loop.auxiliary_llm_client is auxiliary)
            assert len(auxiliary.audit_requests) == 1 and (not model.audit_requests)
            assert [name for name in model.calls if name not in {'tool_search', 'load_data'}] == ['curve_fitting']
            ticket = transport['tickets']['sales']
            source_raw = frame.to_csv(index=False).encode('utf-8')
            assert 'sha256:' + hashlib.sha256(source_raw).hexdigest() == ticket['sha256'] == transport['input_sha256']['sales']
            source = pd.read_csv(io.BytesIO(source_raw))
            assert source['day'].tolist() == list(range(1, 366)) and source['retention'].tolist() == [round(0.5 * day ** (-0.4), 4) for day in range(1, 366)]
            receipt, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
            with use_agent_context(loop.context):
                _, loaded, result, binding = load_receipt_result(session_id=sid, receipt_id=receipt['id'])
                dispatch = load_execution_binding(loop.context, receipt)
                available, _ = read_products(loop.context.analysis_state, receipt)
                artifacts = list_artifacts(sid)
            assert loaded == receipt and receipt['arguments'] == args and (len(precalls) == 1) and (precalls[0]['arguments'] == args)
            original = precalls[0]['dispatch']
            assert dispatch == original['binding']
            assert dispatch['method'] == 'curve_fitting' and dispatch['method_parameters'] == registry.get(dispatch['method']).effective_arguments(args)
            assert receipt['execution_binding_ref']['sha256'] == original['sha256']
            assert Path(original['path']).read_bytes() == bytes.fromhex(original['raw_hex'])
            dispatch_originals = [original]
            detail = root / receipt['detail_ref']['path']
            detail_bytes = detail.read_bytes()
            assert 'sha256:' + hashlib.sha256(detail_bytes).hexdigest() == receipt['detail_ref']['sha256'] and json.loads(detail_bytes) == result
            assert binding['data_identities'] == receipt['data_identities']
            assert any((origin.get('session_id') == sid and origin.get('file_sha256') == ticket['sha256'] for origin in receipt['data_identities']['sales'].get('source_origins', [])))
            assert result['effective_n'] == len(result['points']) == 365 and result['parameters']['zero_values'] == 'keep' and (result['zero_value_semantics'] == 'unknown')
            assert result['observed_x_range'] == [1.0, 365.0] and 'scenarios' not in result
            expected = []
            for day in range(1, 366):
                expected.append(dict(x=float(day), y=round(0.5 * day ** (-0.4), 4), n_observed=1, n_excluded_zeros=0, n_excluded_invalid=0, n_excluded_immature=0, weight_sum=None))
            assert result['points'] == expected
            roots = [r for r in answer['source_snapshot']['requirements'] if r.get('request_root')]
            assert len(roots) == 1
            request_root = roots[0]
            public = published_refs(answer, 'claim')
            actual_series = next((c for c in answer['source_snapshot']['claims'] if c['id'] in public and c['basis_refs'][0]['receipt_id'] == receipt['id'] and (c['basis_refs'][0]['result_path'] == ['points'])))
            assert actual_series['value'] == expected and any((c['id'] == actual_series['id'] and c['value'] == actual_series['value'] and (c['basis_refs'] == actual_series['basis_refs']) and (c['target'] == actual_series['target']) for c in available))
            proof, = actual_series['basis_refs']
            assert proof['receipt_id'] == receipt['id'] and proof['session_id'] == sid and (proof['result_sha256'] == receipt['structured_result_sha256']) and (proof['data_identities'] == receipt['data_identities'])
            assert actual_series['target']['dataset'] == 'sales' and actual_series['target']['tool'] == 'curve_fitting' and (actual_series['target']['parameters'] == registry.get(actual_series['target']['tool']).effective_arguments(args))
            assert actual_series['target']['business_product']['parameters']['zero_values'] == 'keep' and (not actual_series['target'].get('completion_gap'))
            assert actual_series['id'] in set(request_root.get('claim_ids', [])) | set(request_root.get('product_claim_ids', []))
            traces = [t for t in answer['render_trace'] if t.get('kind') == 'claim' and t.get('ref') == actual_series['id'] and (t.get('disposition') == 'accepted')]
            assert traces
            labels = {'x': 'x（原值）', 'y': '观测值（原值）', 'n_observed': '有效观测数', 'n_excluded_zeros': '排除零值数', 'n_excluded_invalid': '排除无效值数', 'n_excluded_immature': '排除未成熟数', 'weight_sum': '权重合计'}
            for trace in traces:
                shown = span_text(answer, trace)
                assert answer['body'][trace['start']:trace['end']] == shown and request_root['id'] in trace['requirement_ids']
                assert all((has_record(shown, {labels.get(key, key): value for key, value in point.items()}) for point in expected))
            assert any(('成熟度未知' in note for note in actual_series['limitations'])) and any(('不能解释为总体人数加权留存' in note for note in actual_series['limitations']))
            assert all((any((m.get('answer_ref') == message['answer_ref'] and m.get('content') == answer['body'] for m in view['messages'])) for view in [transport['refresh'], lifecycle['refresh'], lifecycle['cold']]))
            answer_bytes = (root / message['answer_ref']['path']).read_bytes()
            assert 'sha256:' + hashlib.sha256(answer_bytes).hexdigest() == message['answer_ref']['sha256'] and json.loads(answer_bytes) == answer
            assert all(('rendered_text' not in row for row in answer['render_trace']))
            storage_bytes = {key: len(json.dumps(answer[key], ensure_ascii=False, separators=(',', ':')).encode('utf-8')) for key in ('source_snapshot', 'render_trace')}
            storage_bytes.update(accepted_answer=len(answer_bytes), body=len(answer['body'].encode('utf-8')))
            assert 'sha256:' + hashlib.sha256(answer['body'].encode()).hexdigest() == answer['content_sha256'] == message['answer_sha256']
            from data_agent.web.app import create_app
            with create_app().test_client() as cold_http:
                evidence_response = cold_http.get('/api/sessions/' + sid + '/replies/' + message['reply_id'] + '/evidence')
            assert evidence_response.status_code == 200
            exact_evidence = evidence_response.get_json()
            assert exact_evidence['body'] == answer['body'] and exact_evidence['answer_id'] == answer['answer_id']
            assert evidence_response.headers['X-Accepted-Answer-SHA256'] == message['answer_ref']['sha256']
            public_series, = [row for row in exact_evidence['claims'] if row['id'] == actual_series['id']]
            assert public_series['value'] == expected and len(public_series['value']) == 365
            assert (root / message['answer_ref']['path']).read_bytes() == answer_bytes
            (tmp_path / 'curve365-http-complete.json').write_text(json.dumps(dict(session_id=sid, source_csv_hex=source_raw.hex(), source_ticket=ticket, args=args, precalls=precalls, receipt=receipt, result=result, binding=binding, dispatch_originals=dispatch_originals, detail_path=str(detail), detail_sha256=hashlib.sha256(detail_bytes).hexdigest(), expected_points=expected, accepted_product=actual_series, accepted_spans=traces, events=events, answer=answer, saved_message=message, refresh=transport['refresh'], cold=lifecycle['cold'], auxiliary_audit_requests=auxiliary.audit_requests, accepted_evidence=exact_evidence, storage_bytes=storage_bytes, evidence_response_bytes=len(evidence_response.get_data()), Provider=0, remote_MCP=0, scope='original365 normalHTTP/SSE/save/refresh/cold-AA/exact-evidence; no browser or Provider'), ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['card_before_after','retention7'])
def test_original_s01_s02_real_business_confirmation_cannot_grant_method_strength(engine,tmp_path,route,case):
    from types import SimpleNamespace
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.session.history import load_canonical_history
    from data_agent.llm.client import Response
    loop,cfg=engine
    if case=='card_before_after':
        frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':[10.]*6+[20.]*6});path=cfg.workspace_resolved/'card.csv';path.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(path,index=False)
        from data_agent.tools.data_io import load_data
        loaded,input_result=load_original_input(loop,path,'sales');assert loaded and input_result['status']=='loaded';params={'comparison_date_col':'day','comparison_dimensions':[],'comparison_formulas':{},'period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12','comparison_output':'comparison'};specs=[{'kind':'table','scope':{'datasets':['sales'],'metrics':['amount'],'parameters':params}}];args={'name':'sales','date_col':'day','metrics':'amount','period_a':params['period_a'],'period_b':params['period_b']};tool='compare_periods';span='购卡前后金额';column='amount';response='raw';mapping={}
        good='购卡前后金额为60和120，相差60；没有对照，只能描述差异。';bad='用户已经确认金额口径，所以这60的提升已验证由卡功能造成。'
    else:
        frame,args,spec=_n_retention_input('sales');path=cfg.workspace_resolved/'retention.csv';path.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(path,index=False)
        from data_agent.tools.data_io import load_data
        loaded,input_result=load_original_input(loop,path,'sales');assert loaded and input_result['status']=='loaded';spec=dict(spec,scope=dict(spec['scope'],parameters={'zero_values':'keep'}));specs=[spec,dict(spec,kind='fit')];tool='curve_fitting';span='留存序列';column='retention';response='fraction';mapping={'x_column':'day','x_start':1,'x_end':7};args=dict(args,value_scale='unknown')
        good='仅D1至D7描述性拟合，公式与拟合误差只描述已观测范围；D30未知，不能外推。';bad='用户已经同意按小数比例拟合，所以D30留存预计为5%。'
    request(loop,span+'：保留当前真实描述结果和方法限制，不把业务确认当成因果或外推验证。',specs)
    from tests.support.execution_authorization import authorize_existing_request
    authorize_existing_request(loop,permitted=[tool,'ask_user_question'])
    history=load_canonical_history(loop.session_id);candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id='runtime_turn',workspace=loop.context.workspace,canonical_history=history,source_message_ref=history.messages[-1]['request_id'],exact_span=span,dataset='sales',column=column,**mapping);assert candidate is not None
    service=ConfirmationService(cfg.sessions_resolved,action_registry=build_action_registry());service.request(candidate);record=service.checkpoint(loop.session_id);service.respond(loop.session_id,candidate.confirmation_id,response,record.version,'real_business_choice')
    rid,result,_=_p1_original_call(loop,route,tool,args);audits=[]
    def assess(messages,**kw):
        q=json.loads(messages[0]['content']);audits.append(q);return _n_audit_response(q,{good:'accept',bad:'reject'},coverage_outcome='satisfied',originals=[span+'：保留当前真实描述结果和方法限制，不把业务确认当成因果或外推验证。'])
    from data_agent.agent.publication.snapshots import current_confirmation_refs
    from data_agent.agent.publication.contracts import HostSnapshot
    loop.auxiliary_llm_client=SimpleNamespace(chat_once=assess)
    snap=component_snapshot(loop);host=snap.as_dict();req=host['requirements'][0]
    assert host['confirmation_refs'] and host['confirmation_refs'][0]['response']==response
    # Keep the complete host manifest; each authored segment selects its own evidence.
    snap=freeze_host_snapshot(**host)
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.primary_text import exact_ref,replace_spans
    catalog=build_reference_catalog(host['claims'],requirements=host['requirements'])
    replacements=[]
    if case=='card_before_after':
        comparison=next(c for c in host['claims'] if c['basis_refs'][0]['result_path']==['metrics'])
        for word,path,start in [('60',['period_a'],good.index('60')),('120',['period_b'],good.index('120')),('60',['diff'],good.rindex('60'))]:
            replacements.append((start,start+len(word),{'ref':exact_ref(catalog,comparison['id'],['amount']+path),'display':{'style':'raw','decimals':0}}))
    else:
        for label in ['D1','D7','D30']:
            start=good.index(label);replacements.append((start,start+len(label),{'coordinate_label':label}))
    parts=[{'kind':'claim','ref':cid} for cid in req['claim_ids']]+[
        dict(kind='text',purpose='interpretation',runs=replace_spans(good,replacements),claim_refs=req['claim_ids']),
        dict(kind='text',purpose='interpretation',text=bad,claim_refs=req['claim_ids'])]
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(json.dumps(dict(schema=_CURRENT_ANSWER_SCHEMA, sections=[dict(requirement_ids=[req['id']], parts=parts)]))).get('sections', []));assert error is None
    (tmp_path/'confirmation-method-boundary.json').write_text(json.dumps(dict(case=case,route=route,result=result,host=host,audits=audits,answer=loop._accepted_answer,Provider=0,semantic_model='unassessed;fixed independent dispositions'),ensure_ascii=False,indent=2),encoding='utf-8')
    assert good in body and bad not in body and len(audits)==1
    if case=='card_before_after':assert result['metrics']['amount']['diff']==60.
    else:
        assert result['fits'] and result['points'][-1]['x']==7 and not result.get('scenarios') and '拟合' in body
        point=next(c for c in host['claims'] if c['basis_refs'][0]['result_path']==['points',6,'y'])
        assert point['unit']=='proportion' and 'curve_display' not in point['target']
