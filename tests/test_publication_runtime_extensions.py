from data_agent.llm.client import ToolCall
from data_agent.agent import operation_effects
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.publication_runtime import audit_execution_errors
from tests.support.publication_runtime import audit_reasons
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
"""Publication contract tests: extensions. Shared fixtures have one owner."""
from copy import deepcopy
from data_agent.agent.publication.contracts import encode
from data_agent.session.history import load_session
from data_agent.session.history import save_session
from data_agent.tools.registry import ToolRegistry
from data_agent.tools.registry import registry
from pathlib import Path
from tests.support.native_publication_cases import _operation_spec
from tests.test_trusted_publication_semantics import execute
from types import SimpleNamespace
import asyncio
import builtins
import hashlib
import io
import json
import pytest
from tests.support.publication_runtime import _NativeProductModel, draft, request,native_tool_receipt,native_operation_request,native_method_result

_SKILLS_CATALOG_OUT=Path('tmp/s3-skills-catalog-20261013-r1')


_SKILLS_CATALOG_CASE_OUT=_SKILLS_CATALOG_OUT


def _setup_skills_catalog(engine, tmp_path, monkeypatch, empty):
 import data_agent.skills.catalogue as catalogue
 import data_agent.tools.skill_tools as tools
 root=tmp_path/'method_materials';root.mkdir()
 if not empty:
  for name in ['catalog_on','catalog_off']:
   p=root/name/'SKILL.md';p.parent.mkdir();p.write_text('---\nname: '+name+'\ndescription: Catalogue fixture\nversion: "1.0"\n---\nFixture reference only.',encoding='utf-8')
 monkeypatch.setattr(catalogue,'MATERIALS_ROOT',root)
 monkeypatch.setattr(tools,'MATERIALS_ROOT',root)
 return catalogue,root


@pytest.mark.parametrize('empty',[False,True])
@pytest.mark.parametrize('route',['store','registry'])
def test_actual_skill_catalogue_can_be_empty_without_missing_data(engine,tmp_path,monkeypatch,empty,route):
 owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,empty)
 loop,_=engine
 if route=='store':result={'skills':owner.method_catalogue()[0]}
 else:
  native_operation_request(loop,'仅列出当前静态方法目录，保真实空目录及所有来源字节。',['list_skills'])
  rid,result=native_tool_receipt(loop,'registry','list_skills',{});assert rid,result
 assert len(result['skills'])==(0 if empty else 2)
 for row in result['skills']:
  assert set(row)=={'name','description','version','path','sha256'}
  assert row['sha256']=='sha256:'+hashlib.sha256(owner.method_path(row['path']).read_bytes()).hexdigest()


@pytest.mark.parametrize('empty', [False, True])
def test_normal_standalone_skill_catalogue_delivers_actual_scope(http_engine, tmp_path, monkeypatch, empty):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    owner, root = _setup_skills_catalog(http_engine, tmp_path, monkeypatch, empty)
    sid = 'skills_catalog_' + str(empty)
    content = '只列出当前静态分析方法材料名称、说明及版本；空目录也如实列出，不需要数据文件。'
    script = _NativeProductModel(content, '', 'list_skills', {}, [_skills_catalog_spec()], authorization_permissions=('list_skills','tool_search'),product_filters=[{'kind':'claim','tool':'list_skills'}])
    manager = AgentManager(client_factory=lambda **kw: script, auxiliary_client_factory=lambda: script)
    app = create_app()
    app.config['agent_manager'] = manager
    with app.test_client() as http:
        response = http.post('/api/chat', json={'session_id': sid, 'message': content})
        from tests.support.publication_runtime import read_sse_events
        events=read_sse_events(response)
        assert len([d for e,d in events if e=='turn_end' and d['status']=='completed'])==1,events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)
    answer = read_answer(sid, saved['messages'][-1]['answer_ref']) if saved['messages'][-1].get('answer_ref') else None
    assert answer is not None and answer['requirement_outcomes'][0]['status'] == 'answered'
    assert answer['source_snapshot']['data_identities'] == {} and len(answer['source_snapshot']['claims']) == 1
    assert answer['source_snapshot']['claims'][0]['value'] == owner.method_catalogue()[0]
    assert '单位未知' not in answer['body'] and (not empty or '0项' in answer['body'])
    assert refreshed['messages'][-1]['content'] == answer['body']


def _skills_catalog_spec():
 return {'kind':'table','scope':{'parameters':{'catalog_scope':'current_visible','catalog_output':'skills'}}}


@pytest.mark.parametrize('fault',['result','missing_binding','session','permission','directories','file_sha','snapshot_sha','arguments','source','add_source','remove_source','configuration'])
def test_skills_catalog_rejects_tampered_result_source_configuration_and_loading(engine,tmp_path,monkeypatch,fault):
 from data_agent.agent.publication.native import resolve_native_products
 from tests.test_r3_comparison_host_claims import _tamper
 import data_agent.skills.catalogue as catalogue
 import data_agent.tools.skill_tools as tools
 loop,cfg=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False);rid,result=execute(loop,'list_skills',{});receipt=loop.context.analysis_state.tool_receipts[-1]
 if fault=='result':result['skills'][0]['description']='forged description';_tamper(loop,cfg,rid,result)
 elif fault=='missing_binding':receipt.pop('skills_binding')
 elif fault in {'session','permission','directories','file_sha','snapshot_sha'}:
  binding=receipt['skills_binding']
  if fault=='session':binding['session_id']='another_session'
  elif fault=='permission':binding['permission_scope']='another_permission'
  elif fault=='directories':binding['directories'][0]['path']=str(tmp_path/'another')
  elif fault=='file_sha':binding['files'][0]['sha256']='sha256:'+'0'*64
  else:binding['snapshot_sha256']='sha256:'+'0'*64
 elif fault=='arguments':receipt['arguments']={'name':'catalog_on'}
 elif fault=='source':(root/'catalog_on/SKILL.md').write_text('changed source',encoding='utf-8')
 elif fault=='add_source':p=root/'new/SKILL.md';p.parent.mkdir();p.write_text('new source',encoding='utf-8')
 elif fault=='remove_source':(root/'catalog_on/SKILL.md').unlink()
 else:monkeypatch.setattr(catalogue,'MATERIALS_ROOT',tmp_path/'another');monkeypatch.setattr(tools,'MATERIALS_ROOT',tmp_path/'another')
 with pytest.raises((ValueError,OSError)):resolve_native_products(session_id=loop.session_id,receipt_id=rid)


def _damage_method_materials(monkeypatch,owner,root,fault,tmp_path):
 if fault=='read_denied':
  original=Path.read_bytes
  def read(path):
   if path.name=='SKILL.md':raise PermissionError('injected actual read denial')
   return original(path)
  monkeypatch.setattr(Path,'read_bytes',read)
 elif fault=='parse_failure':(root/'catalog_on/SKILL.md').write_text('---\n[invalid\n---\nbody',encoding='utf-8')
 else:monkeypatch.setattr(owner,'MATERIALS_ROOT',tmp_path/'absent')


@pytest.mark.parametrize('fault',['read_denied','parse_failure','missing_materials'])
def test_unavailable_method_materials_block_front_preparation_without_effects(engine,tmp_path,monkeypatch,fault):
 from tests.support.publication_runtime import kernel_request_frame
 loop,_=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False)
 native_operation_request(loop,'列出当前方法材料；来源不可用不称为空目录。',['list_skills'])
 before=deepcopy(loop.context.analysis_state.tool_receipts)
 _damage_method_materials(monkeypatch,owner,root,fault,tmp_path)
 expected={'read_denied':(PermissionError,'injected actual read denial'),
           'parse_failure':(ValueError,'Method material metadata is invalid'),
           'missing_materials':(FileNotFoundError,'Packaged method materials are unavailable')}
 error,message=expected[fault]
 with pytest.raises(error,match=message):
  kernel_request_frame(loop,['list_skills'],proposed=[ToolCall('unavailable_catalogue','list_skills',{})])
 assert loop.context.analysis_state.tool_receipts==before
 assert not loop.context.analysis_state.accepted_answers
 assert not loop.auxiliary_llm_client.authorization_requests


@pytest.mark.parametrize('fault',['read_denied','parse_failure','missing_materials'])
def test_skills_catalog_unreadable_or_unverified_source_is_not_empty_success(engine,tmp_path,monkeypatch,fault):
 from data_agent.tools.skill_tools import _capture_skills_binding
 from tests.support.execution_authorization import authorize_existing_request
 loop,_=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False)
 native_operation_request(loop,'列出当前方法材料；来源不可读、坏元信息或目录缺失时须报告故障，不能称为空目录。',['list_skills'])
 author=authorize_existing_request(loop,permitted=('list_skills',),proposed=[ToolCall('catalogue','list_skills',{})])
 _damage_method_materials(monkeypatch,owner,root,fault,tmp_path)
 with pytest.raises((ValueError,OSError)):_capture_skills_binding(loop.context)
 rid,result=native_tool_receipt(loop,'automatic','list_skills',{})
 assert not rid and result['error_type']=='workspace_scope_guard_error' and 'skills' not in result
 assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('kind',['measurement','forecast','chart','fit','series','scenario'])
def test_skills_catalog_cannot_borrow_dataset_or_method_authority(kind):
 from data_agent.agent.delivery_contracts import delivery_schema
 from jsonschema import Draft7Validator
 value=_skills_catalog_spec();value['kind']=kind
 if kind=='measurement':value['scope']['quantity']='count'
 assert list(Draft7Validator(delivery_schema()).iter_errors(dict(value,requirement_id='rq',label='wrong kind')))


@pytest.mark.parametrize('fault',['datasets','metrics','quantity','no_scope','wrong_scope','wrong_output'])
def test_skills_catalog_scope_requires_exact_metadata_only_boundary(fault):
 from data_agent.agent.delivery_contracts import validate_business_scope
 scope=_skills_catalog_spec()['scope']
 if fault=='datasets':scope['datasets']=['orders']
 elif fault=='metrics':scope['metrics']=['amount']
 elif fault=='quantity':scope['quantity']='mean'
 elif fault=='no_scope':scope['parameters'].pop('catalog_scope')
 elif fault=='wrong_scope':scope['parameters']['catalog_scope']='all_system_files'
 else:scope['parameters']['catalog_output']='unknown_catalogue'
 with pytest.raises(ValueError):validate_business_scope(scope,required=True,metadata=True)


@pytest.mark.parametrize('fault',['source','rebound_receipt'])
def test_skills_catalog_commit_rechecks_original_binding_after_render(engine,tmp_path,monkeypatch,fault):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from data_agent.tools.skill_tools import _skills_catalog_snapshot
    loop,cfg=engine
    owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False)
    original='列出当前Skills目录'
    model=_NativeProductModel(original,None,'list_skills',{},[_skills_catalog_spec()], authorization_permissions=('list_skills','tool_search'),product_filters=[{'kind':'claim','tool':'list_skills'}])
    def change_before_commit(loop,message,body):
        assert loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'
        if True:
            path=root/'catalog_on/SKILL.md'
            path.write_text(path.read_text('utf-8')+'\nChanged instructions.',encoding='utf-8')
            if fault=='rebound_receipt':
                next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='list_skills')['skills_binding']=_skills_catalog_snapshot(loop.context)[1]
    loop.client=loop.auxiliary_llm_client=model
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    assert len(records)==1,records
    record,=records
    assert record['error'],record
    assert record['before'].messages==record['after'].messages
    assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('fault',['unlisted','changed','forged_catalog','no_producer'])
def test_static_method_reads_follow_actual_current_catalogue_without_directory_grants(engine,tmp_path,monkeypatch,route,fault):
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine;owner,root=_setup_skills_catalog(engine,tmp_path,monkeypatch,False)
    selected='methods/catalog_on/SKILL.md';source=root/'catalog_on/SKILL.md';raw=source.read_bytes()
    other=root/'catalog_on/private.txt';other.write_bytes(raw)
    native_operation_request(loop,'列出当前静态方法目录并读取catalog_on材料原文片段；只引用目录实际列出的材料，不安装或注入。',['list_skills','read_file'])
    author=authorize_existing_request(loop,proposed=[ToolCall('catalogue','list_skills',{}) if fault!='no_producer' else ToolCall('unproduced_read','read_file',{'path':selected})],permitted=['list_skills','read_file'],
        files=[] if fault=='no_producer' else [{'path':selected,'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()}])
    receipt=None
    if fault!='no_producer':
        rid,result=native_tool_receipt(loop,route,'list_skills',{});assert rid and len(result['skills'])==2
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
        binding=deepcopy(receipt['skills_binding'])
    target=selected
    if fault=='unlisted':target='methods/catalog_on/private.txt'
    elif fault=='changed':source.write_bytes(raw+b'changed')
    elif fault=='forged_catalog':
        target='methods/catalog_on/private.txt'
        receipt['skills_binding']['files'].append({'path':str(other.resolve()),'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()})
    candidate=other if fault in {'unlisted','forged_catalog'} else source
    read=Path.read_bytes;reads=[]
    def observe(path):
        if path.resolve()==candidate.resolve():reads.append(str(path))
        return read(path)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'read_bytes',observe)
        denied,result=native_tool_receipt(loop,route,'read_file',{'path':target})
    assert not denied and result['error_type']=='execution_not_authorized'
    if fault in {'unlisted','forged_catalog','no_producer'}:assert not reads
    if fault=='changed':source.write_bytes(raw)
    elif fault=='forged_catalog':receipt['skills_binding']=binding
    elif fault=='no_producer':
        rid,catalogue=native_tool_receipt(loop,route,'list_skills',{});assert rid and len(catalogue['skills'])==2
    good,page=native_tool_receipt(loop,route,'read_file',{'path':selected,'expected_sha256':hashlib.sha256(raw).hexdigest()})
    assert good and page['content']==raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n')[:2000]
    assert source.read_bytes()==raw and len(author.requests)==1
    assert not loop.context.analysis_state.accepted_answers
