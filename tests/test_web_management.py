"""Read-only materials use the existing reference index; writer routes retired."""
from data_agent.config import AgentConfig
from data_agent.web.app import create_app


from data_agent.knowledge.library import KnowledgeLibrary
from tests.support.reference_materials import reference_item

def test_reference_search_reads_exact_controlled_material(tmp_path,monkeypatch):
    import data_agent.config as config
    cfg=AgentConfig(WORKSPACE_DIR=tmp_path/'workspace',SESSIONS_DIR=tmp_path/'sessions')
    monkeypatch.setattr(config,'_config',cfg)
    library=KnowledgeLibrary(cfg.knowledge_dir)
    item=reference_item(library,'GMV definition','ecommerce','GMV excludes canceled orders.')
    raw=(library.root/item.path).read_bytes()
    with create_app().test_client() as http:
        response=http.get('/api/management/knowledge/search?q=canceled&domain=ecommerce')
        assert response.status_code==200
        found,=response.get_json()
        assert found['id']==item.id and found['content']=='GMV excludes canceled orders.'
        assert http.get('/api/management/knowledge/search?q=canceled&domain=gaming').get_json()==[]
        routes={str(rule):set(rule.methods) for rule in http.application.url_map.iter_rules()}
    assert all(methods<={'GET','HEAD','OPTIONS'} for path,methods in routes.items() if path.startswith('/api/management/knowledge'))
    assert not any(path.startswith('/api/management/memory') for path in routes)
    assert (library.root/item.path).read_bytes()==raw
