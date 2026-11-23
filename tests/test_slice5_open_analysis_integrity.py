import json

from data_agent.agent.compact import CompactState, compact_history
from data_agent.knowledge.retrieval import KnowledgeRetrievalService
from data_agent.tools.registry import registry, tool_search
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request,native_method_call


def test_tool_search_discovers_then_reaches_advanced_group():
    registry.reset_groups()
    result = json.loads(tool_search("synthesize"))

    assert "synthesize_time_series" in {item["name"] for item in result["tools"]}
    assert "eda" in registry._get_active_groups()


def test_run_python_blocks_pandas_and_numpy_io_and_emits_replay_receipt(engine):
    loop,_=engine
    native_operation_request(loop,'执行封闭算术1+1并保重放原件；pandas或numpy文件I/O均不授权，不读secret.csv或写secret.npy。',['run_python'])
    for code in ("pd.read_csv('secret.csv')", "np.save('secret.npy', [1])"):
        blocked = json.loads(native_method_call(loop,'run_python',code,inputs=[],outputs=[{'key':'calculation','kind':'table'}]))
        assert blocked["error_type"] == "sandbox_violation"
        assert "I/O" in blocked["error"]

    receipt = json.loads(native_method_call(loop,'run_python',"result={'calculation':{'value':1+1}}", inputs=[],
        outputs=[{'key':'calculation','kind':'table'}],purpose="unsupported calculation"))
    assert receipt['result_data']=={'calculation':{'value':2}}
    assert receipt["execution_label"] == "exploratory_sandbox"
    assert receipt["replay"]["contract_version"] == "sandbox_replay.v1"
    assert len(receipt["replay"]["code_sha256"]) == 64




def test_conflict_detection_requires_explicit_shared_identifier_not_token_overlap():
    service = KnowledgeRetrievalService()

    assert service._looks_conflicting("Revenue excludes platform fees", "Costs include platform fees") is False
    assert service._looks_conflicting("GMV excludes canceled orders", "GMV includes all orders") is True


def test_compaction_deterministically_carries_identity_and_user_obligations(tmp_path,monkeypatch):
    from data_agent.config import get_config
    from data_agent.session.history import read_canonical_prefix
    monkeypatch.setattr(get_config(),'sessions_dir',tmp_path/'sessions')
    messages=[{'role':'user','content':'dataset=orders; version_id=v17; fingerprint=abc123'},
        {'role':'assistant','content':'ack'},
        {'role':'user','content':'不得把旧数据当作当前证据。'},
        {'role':'assistant','content':'保留原限制。'}]
    for index in range(12):messages.extend([{'role':'user','content':f'turn {index}'},
        {'role':'assistant','content':('原对话'+str(index)+' ')*50}])
    class Client:
        requests=[]
        def chat(self,**kwargs):
            self.requests.append(kwargs)
            from types import SimpleNamespace
            return SimpleNamespace(text='LLM summary that omitted details',finish_reason='stop')
    client=Client();state=CompactState()
    result=compact_history('slice5',client,messages,state,token_threshold=100)
    assert state.has_compacted and len(result)<len(messages) and len(client.requests)==1
    marker=result[0];reference=marker['canonical_transcript'];stop=reference['early_range']['stop']
    original=read_canonical_prefix('slice5',reference,marker)
    assert original==messages[:stop] and original+result[1:]==messages
    original_text='\n'.join(m['content'] for m in original)
    assert 'version_id=v17' in original_text and '不得把旧数据当作当前证据。' in original_text
    offered=json.loads(client.requests[0]['messages'][-1]['content'])['messages']
    assert offered==messages[:stop]
    # This is exact archive/summarizer supply evidence, not proof that a main
    # SDK later selected these members or delivered an AcceptedAnswer.
