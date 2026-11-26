from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Program citations retain actual values and never settle business methods."""
from copy import deepcopy
from decimal import Decimal

import pandas as pd
import pytest

from data_agent.agent.publication.answer_references import build_reference_catalog,compile_runs,validate_host_bindings
from data_agent.agent.publication.contracts import ContractError,encode,digest,SCHEMA
from data_agent.agent.publication.program_arithmetic import INTRO,AUTHORITY
from data_agent.agent.publication.service import PublicationService
from tests.support.primary_text import exact_ref
from tests.test_trusted_publication_semantics import engine,execute
from tests.test_trusted_publication_runtime import request
from tests.test_s5_retained_publication import fixed_review
from tests.support.publication_inputs import persist_original_data


def _program_snapshot(loop,dataset,keys):
    host=component_snapshot(loop).as_dict()
    requirement,=host['requirements']
    context=[c['id'] for c in host['claims'] if c['scope']['dataset']==dataset
        and c['basis_refs'][0]['result_path'] in [['result_data',key] for key in keys]]
    assert len(context)==len(keys)
    # These bounded-expression cases own a rootless component oracle. Keep
    # actual producer claims and method gaps; do not retarget a live root.
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    host.pop('schema')
    host['requirements']=[dict(id=requirement['id'],text=requirement['text'],
        source_turn=requirement['source_turn'],source_request=requirement['source_request'],
        claim_ids=context,artifact_ids=[],effect_ids=[],open_purposes=['interpretation'],withdrawn=False,
        gap={'status':'evidence_insufficient','reason':'原程序输出没有专业业务方法的独立证明。'})]
    return freeze_host_snapshot(**host)


def original_program(engine,*,zero=False):
    loop,_=engine
    persist_original_data(loop,'program_source',pd.DataFrame({'baseline':[0 if zero else .16803],'comparison':[.1708]}))
    request(loop,'保留当前程序算术及方法未核边界。',[
        {'kind':'table','scope':{'datasets':['program_source'],'parameters':{'python_output':key}}}
        for key in ('published','neighbor')],purposes=['interpretation'])
    code="df=get_dataset('program_source');a=float(df['baseline'].iloc[0]);b=float(df['comparison'].iloc[0]);d=b-a;v={'baseline':a,'comparison':b,'difference':d,'points':100*d,'relative':100*d/a if a else 0};result={'published':v,'neighbor':dict(v)}"
    _,result=execute(loop,'run_python',{'code':code,'inputs':['program_source'],
        'outputs':[{'key':key,'kind':'table'} for key in ('published','neighbor')]})
    host=_program_snapshot(loop,'program_source',('published','neighbor'));claims=host.as_dict()['claims']
    by_key={claim['basis_refs'][0]['result_path'][1]:claim for claim in claims}
    assert set(by_key)=={'published','neighbor'}
    assert by_key['published']['value']==by_key['neighbor']['value']==result['result_data']['published']
    assert all(claim['unit'] is None and claim['target']['completion_gap'] for claim in claims)
    return host,build_reference_catalog(claims),by_key


def declaration(catalog,claim):
    def ref(field):return {'ref':exact_ref(catalog,claim['id'],[field])}
    def calc(op,result,decimals):
        return {'calculation':{'op':op,'inputs':[ref('baseline'),ref('comparison')],'result':ref(result)},'decimals':decimals}
    return {'runs':[{'text':'比例差约'},calc('difference','difference',5),{'text':'，即'},
        calc('percentage_points','points',3),{'text':'；相对变化以'},dict(ref('baseline'),decimals=5),
        {'text':'为分母，约'},calc('relative_percent','relative',6),{'text':'。'}]}


@pytest.mark.parametrize('coverage',['accept','reject'])
def test_program_citation_keeps_independent_arithmetic_actual_origins_and_method_gap(engine,coverage):
    host,catalog,claims=original_program(engine)
    run={'program_arithmetic':declaration(catalog,claims['published'])}
    compiled=compile_runs([run],catalog)
    old='比例差约0.00277，即0.277个百分点；相对变化以0.16803为分母，约1.648515%。'
    assert Decimal('.1708')-Decimal('.16803')==Decimal('.00277')
    assert compiled['text']==INTRO+'“'+old+'”'
    assert compiled['claim_refs']==[claims['published']['id']] and compiled['selected_claim_refs']==[]
    binding,=compiled['host_bindings']
    assert binding['proof']['authority']==AUTHORITY and len(binding['proof']['origins'])==5
    owner=host.as_dict()['requirements'][0]['id']
    raw={'schema':SCHEMA,'sections':[{'requirement_ids':[owner],'parts':[
        {'kind':'claim','ref':claim['id']} for claim in claims.values()]+[
        {'kind':'text','purpose':'interpretation','runs':[run],'claim_refs':[claims['published']['id']]}]}]}
    seen=[];answer=compose_component(PublicationService(host,auditor=fixed_review(seen,coverage=coverage)), sections=_component_json.loads(encode(raw)).get('sections', [])).as_dict()
    assert len(seen)==1 and compiled['text'] in answer['body']
    assert answer['requirement_outcomes'][0]['status']=='partial'
    assert answer['source_snapshot']==host.as_dict()
    assert all(claim['unit'] is None and claim['target']['completion_gap'] for claim in answer['source_snapshot']['claims'])
    part=next(p for p in seen[0]['parts'] if p['kind']=='text')
    assert validate_host_bindings(seen[0],part)==part['host_bindings']


@pytest.mark.parametrize('fault',['wrong_result','foreign_product','unknown_operation','bare_number','precision','zero_denominator'])
def test_program_citation_rejects_invalid_calculation_and_preserves_neighbor(engine,fault):
    host,catalog,claims=original_program(engine,zero=fault=='zero_denominator')
    value=declaration(catalog,claims['published'])
    node=value['runs'][1]
    if fault=='wrong_result':node['calculation']['result']['ref']=exact_ref(catalog,claims['published']['id'],['relative'])
    elif fault=='foreign_product':node['calculation']['result']['ref']=exact_ref(catalog,claims['neighbor']['id'],['difference'])
    elif fault=='unknown_operation':node['calculation']['op']='eval'
    elif fault=='bare_number':value['runs'].append({'text':'实际结果99。'})
    elif fault=='precision':node['decimals']=9
    with pytest.raises(ContractError) as failure:
        compile_runs([{'program_arithmetic':value}],catalog)
    assert failure.value.code==('answer_reference_schema' if fault in {'unknown_operation','precision'}
                               else 'answer_reference_program_arithmetic')
    owner=host.as_dict()['requirements'][0]['id']
    raw={'schema':SCHEMA,'sections':[{'requirement_ids':[owner],'parts':[
        {'kind':'text','purpose':'interpretation','runs':[{'program_arithmetic':value}],'claim_refs':[c['id'] for c in claims.values()]},
        {'kind':'text','purpose':'limitation','text':'独立程序原值保留，业务方法仍未核。','claim_refs':[]}]}]}
    seen=[];answer=compose_component(PublicationService(host,auditor=fixed_review(seen,coverage='reject')), sections=_component_json.loads(encode(raw)).get('sections', [])).as_dict()
    assert '独立程序原值保留，业务方法仍未核。' in answer['body']
    assert answer['source_snapshot']==host.as_dict() and answer['requirement_outcomes'][0]['status']=='partial'
    assert any(issue['code'] in {'answer_reference_schema','answer_reference_program_arithmetic'} for issue in answer['issues'])


@pytest.mark.parametrize('fault',['lost_disclosure','wrong_sha'])
def test_program_citation_cannot_lose_disclosure_or_borrow_source_hash(engine,fault):
    host,catalog,claims=original_program(engine)
    compiled=compile_runs([{'program_arithmetic':declaration(catalog,claims['published'])}],catalog)
    owner=host.as_dict()['requirements'][0]['id']
    part={'part_id':'p','kind':'text','purpose':'interpretation','text':compiled['text'],
        'requirement_ids':[owner],'claim_refs':[claims['published']['id']],'host_bindings':deepcopy(compiled['host_bindings'])}
    if fault=='lost_disclosure':
        part['text']=part['text'].removeprefix(INTRO)
        binding=part['host_bindings'][0];binding['literal']=part['text']
        binding['source']={'start':0,'end':len(part['text'])};binding['text_sha256']=digest(part['text'])
    else:part['host_bindings'][0]['proof']['origins'][0]['claim_sha256']=digest('another program')
    q={'claims':host.as_dict()['claims'],'requirements':host.as_dict()['requirements']}
    with pytest.raises(ContractError):validate_host_bindings(q,part)


def test_non_program_producer_cannot_borrow_program_arithmetic_authority(engine):
    original_program(engine)
    loop,_=engine
    execute(loop,'describe_dataset',{'name':'program_source','record_count':True})
    host=component_snapshot(loop)
    claim,=[c for c in host.as_dict()['claims'] if c.get('target',{}).get('statistic')=='rows']
    assert claim['value']==1 and claim['target']['tool']=='describe_dataset'
    catalog=build_reference_catalog(host.as_dict()['claims']);ref={'ref':exact_ref(catalog,claim['id'],[])}
    value={'runs':[{'calculation':{'op':'difference','inputs':[ref,ref],'result':ref},'decimals':0}]}
    with pytest.raises(ContractError) as failure:compile_runs([{'program_arithmetic':value}],catalog)
    assert failure.value.code=='answer_reference_program_arithmetic'
    assert '原程序输出' in str(failure.value)


def test_original_unqualified_cp24_sentence_still_fails_forced_accept(engine):
    from tests.support.slice3_original_inputs import _original_cp_numeric_input
    loop,_=engine;frame,code,literal,texts=_original_cp_numeric_input()
    persist_original_data(loop,'numeric_source',frame)
    request(loop,'按当前原表计算两组人数乘积/整数显示、比例差/百分点/相对变化，并保留日期/版本及用户引文原文；未知不冒充正确。',
        [{'kind':'table','scope':{'datasets':['numeric_source']}}],purposes=['interpretation'])
    _,result=execute(loop,'run_python',{'code':code+"\nresult={'calculation':result}",
        'inputs':['numeric_source'],'outputs':[{'key':'calculation','kind':'table'}]})
    assert result['result_data']['calculation']['original_note']==literal
    host=_program_snapshot(loop,'numeric_source',('calculation',));owner=host.as_dict()['requirements'][0]['id'];original=texts['ac24'][0]
    raw={'schema':SCHEMA,'sections':[{'requirement_ids':[owner],'parts':[
        {'kind':'text','purpose':'interpretation','text':original,'claim_refs':[c['id'] for c in host.as_dict()['claims']]},
        {'kind':'text','purpose':'limitation','text':'独立原文件和程序输出保留；方法仍待核。','claim_refs':[]}]}]}
    seen=[];answer=compose_component(PublicationService(host,auditor=fixed_review(seen)), sections=_component_json.loads(encode(raw)).get('sections', [])).as_dict()
    assert len(seen)==1 and original not in answer['body']
    assert '独立原文件和程序输出保留；方法仍待核。' in answer['body']
    assert any(issue['code']=='unbound_text_quantity' for issue in answer['issues'])
    assert answer['source_snapshot']==host.as_dict() and answer['requirement_outcomes'][0]['status']=='partial'
