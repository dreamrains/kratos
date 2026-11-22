"""Retained read-only reference originals across the normal persisted answer chain.

Rule/knowledge writers and the memory lifecycle exited under core design §6.
Reference text, exact UTF-8 bytes and the independent three-row data oracle stay.
"""
import ast
import io
import json
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.reference_materials import reference_item
from tests.support.publication_runtime import _NativeProductModel,published_refs
from tests.support.review_observation import observe_review

@pytest.mark.parametrize('status',['active','deprecated'])
@pytest.mark.parametrize('text',['METRIC_CTX OLD\r\nreference\nend\r','METRIC_CTX 中文 <rule> & "原件"'])
def test_readonly_reference_exact_bytes_do_not_replace_actual_data(engine,monkeypatch,status,text):
    from data_agent.knowledge.library import KnowledgeLibrary
    from data_agent.knowledge.models import KnowledgeStatus
    from data_agent.tools import knowledge_tools
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;sid='reference_original'
    library=KnowledgeLibrary(cfg.knowledge_dir)
    item=reference_item(library,'METRIC_CTX','general',text,status=KnowledgeStatus(status))
    path=library.root/item.path;original=path.read_bytes()
    monkeypatch.setattr(knowledge_tools,'_knowledge_library',library)
    content='加载上传文件为experiment，查阅METRIC_CTX参考资料；只报告该表真实记录数，资料不能代替计算事实。'
    model=_NativeProductModel(content,'experiment','describe_dataset',{'name':'experiment','record_count':True},[],
        [('search_knowledge',{'query':'METRIC_CTX'})],product_filters=[{'kind':'claim','statistic':'rows','dataset':'experiment'}])
    factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    manager=factory();app=create_app();app.config['agent_manager']=manager
    with app.test_client() as http,observe_review(model):
        model.ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n30\n'),'experiment.csv')},content_type='multipart/form-data').get_json()
        response=http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[model.ticket]})
        events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refreshed=http.get('/api/sessions/'+sid).get_json()
        found=http.get('/api/management/knowledge/search?q=METRIC_CTX').get_json()
    saved=load_session(sid)['messages'][-1];answer=read_answer(sid,saved['answer_ref'])
    ends=[value for kind,value in events if kind=='turn_end']
    assert len(ends)==1 and ends[0]['status']=='completed'
    assert saved['content']==answer['body']==ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status']=='answered'
    claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')]
    assert len(claims)==1 and claims[0]['value']==3 and claims[0]['basis_refs'][0]['tool_name']=='describe_dataset'
    raw=next(value['web']['summary'] for kind,value in events if kind=='tool_result' and value['name']=='search_knowledge')
    selected=ast.literal_eval(raw)
    assert len(selected)==len(found)==(1 if status=='active' else 0)
    if selected:assert selected[0]['content']==found[0]['content']==text
    assert path.read_bytes()==original==text.encode('utf-8')
    assert any(m.get('answer_ref')==saved['answer_ref'] and m['content']==answer['body'] for m in refreshed['messages'])
    with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer['body'],'md',reply_id=saved['reply_id'])
    assert exported['status']=='exported'
    assert answer['body'] in (cfg.sessions_resolved/sid/'reports'/exported['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+sid).get_json()
    assert any(m.get('answer_ref')==saved['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert read_answer(sid,saved['answer_ref'])==answer
