"""P2-1：修订候选落盘 + 证据抽取跳过被拒内容。

RED 素材为 r2 批次 M02 真实轨迹（08c2ac223941）：
- 第二次被拒的修订候选全文只在失败通知的引文里，conversation/analyses
  均无——审计不可达；
- 被拒候选全文却作为 evidence 记录泄漏进 knowledge.sqlite3（且因散文
  含"不是"被误分类为 user_correction），可被检索注入未来上下文。
"""
from tests.support.publication_runtime import declare_review_original
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner
from tests.support.publication_runtime import rejected_untyped_terminal

from data_agent.agent.loop import AgentLoop
from data_agent.config import get_config
from data_agent.session.history import save_session
import pytest


def _make_loop(tmp_path, monkeypatch, sid):
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "skill_auto_discover", False)
    return AgentLoop(client=None, session_id=sid)




from tests.test_trusted_publication_semantics import engine,execute
from tests.test_trusted_publication_runtime import request


def _normal_terminal_author(originals):
    from tests.support.publication_runtime import _NativeProductModel,is_publication_review
    from tests.support.execution_authorization import is_authorization_request
    from data_agent.llm.client import Response
    class Author(_NativeProductModel):
        def __init__(self):
            super().__init__('计算当前记录数','orders','describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]},
                [{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}}],
                product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}])
            self.pending=list(originals);self.invalid=[]
        def chat(self,messages,system='',tools=None,**kwargs):
            if (not is_authorization_request(tools) and not is_publication_review(system)
                    and self.business_started and not self.actions and self.pending):
                raw=self.pending.pop(0);self.invalid.append(raw)
                return Response(text=raw)
            return super().chat(messages,system=system,tools=tools,**kwargs)
    return Author()


def test_second_rejected_candidate_is_persisted_for_audit(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import ContractError
    from tests.test_trusted_publication_runtime import draft
    from data_agent.session.history import load_session
    from data_agent.agent.publication.contracts import digest
    import json
    loop,cfg=engine
    from tests.test_native_business_contracts import seed
    seed(loop)
    first="第一稿候选：D30 外推 3.6%。"
    second="第二稿候选：D30 外推 5%。"
    author=_normal_terminal_author([first,second])
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original='计算当前记录数')
    events=list(loop.stream_turn('计算当前记录数'))
    assert author.invalid==[first,second] and any(e.get('code')=='typed_terminal_required' for e in events)
    assert not loop.context.analysis_state.accepted_answers
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset'])==1
    assert any('12' in r['result_preview'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset')
    records=[json.loads(p.read_text(encoding="utf-8")) for p in (cfg.sessions_resolved/loop.session_id/"publication_rejected").glob("candidate_*.json")]
    assert {r["raw_draft"] for r in records}=={first,second}
    assert all(r["draft_digest"]==digest(r["raw_draft"]) and r["reasons"] for r in records)
    assert len(author.authorization_requests)==1 and not author.audit_requests


def test_first_rejected_candidate_is_persisted_alongside_recovery(engine):
    from data_agent.agent.publication.contracts import ContractError
    from tests.test_trusted_publication_runtime import draft
    import json
    loop,cfg=engine
    from tests.test_native_business_contracts import seed
    seed(loop)
    candidate="第一稿候选全文。"
    author=_normal_terminal_author([candidate])
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original='计算当前记录数')
    events=list(loop.stream_turn('计算当前记录数'))
    assert not [e for e in events if e['type']=='error'],events
    files=list((cfg.sessions_resolved/loop.session_id/"publication_rejected").glob("candidate_*.json"))
    assert len(files)==1 and json.loads(files[0].read_text(encoding="utf-8"))["raw_draft"]==candidate
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.agent.publication.contracts import digest
    saved=load_session(loop.session_id)['messages'][-1]
    answer=read_answer(loop.session_id,saved['answer_ref']);body=answer['body']
    assert '12' in body and candidate not in body and saved['content']==body
    assert answer['draft_digest']!=digest(candidate) and author.invalid==[candidate]
    assert len(author.authorization_requests)==len(author.audit_requests)==1
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])


def test_normal_terminal_first_and_last_shell_failures_keep_exact_originals(engine):
    import json
    from data_agent.llm.client import Response,StreamComplete
    from data_agent.agent.publication.contracts import digest
    loop,cfg=engine
    originals=['第一稿候选：D30 外推 3.6%。','第二稿候选：D30 外推 5%。']
    class InvalidMain:
        count=0
        def stream_chat_structured(self,messages,**kwargs):
            assert self.count<len(originals),'The original one B allowance must stop further generation'
            raw=originals[self.count];self.count+=1
            yield StreamComplete(response=Response(text=raw))
    class NoReview:
        def chat(self,*args,**kwargs):raise AssertionError('Invalid shells cannot enter semantic review')
        def chat_once(self,*args,**kwargs):return self.chat(*args,**kwargs)
    author=InvalidMain();loop.client=author;loop.auxiliary_llm_client=NoReview()
    declare_review_original(loop,original='解释留存的观察与外推边界。')
    events=list(loop.stream_turn('解释留存的观察与外推边界。'))
    assert author.count==2 and any(e.get('code')=='typed_terminal_required' for e in events)
    assert not loop.context.analysis_state.accepted_answers and not loop.context.analysis_state.tool_receipts
    rows=[json.loads(p.read_text('utf-8')) for p in (cfg.sessions_resolved/loop.session_id/'publication_rejected').glob('candidate_*.json')]
    assert {r['raw_draft'] for r in rows}==set(originals)
    assert all(r['draft_digest']==digest(r['raw_draft']) and r['reasons'][0]['code']=='typed_terminal_required' for r in rows)


def test_index_session_skips_rejected_messages(tmp_path, monkeypatch):
    """被拒发布候选不得进入证据库（此前以 user_correction 泄漏并可检索）。"""
    from data_agent.knowledge.evidence import EvidenceStore

    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    sid = "rej_evidence"
    rejected_text = "被拒候选：这不是结论，D30 外推 3.6% 应为情景值。"
    save_session([
        {"role": "user", "content": "请分析留存"},
        {"role": "assistant", "content": rejected_text, "publication_rejected": True},
        {"role": "assistant", "content": "合规终稿：D7 留存 10%。"},
    ], sid)

    store = EvidenceStore(
        root=tmp_path / "knowledge", sessions_dir=tmp_path / "sessions",
    )
    store.index_session(sid)

    with store.db.connect() as conn:
        rows = conn.execute(
            "SELECT id, kind FROM evidence_records WHERE session_id = ?", (sid,),
        ).fetchall()
    by_index = {row[0].split("_")[-1]: row[1] for row in rows}
    assert "1" not in by_index, "被拒候选不得进入证据库"
    assert by_index.get("0") == "message"
    assert by_index.get("2") == "message"
    hits = store.search("D30 外推")
    assert all(rejected_text[:20] not in (hit.content or "") for hit in hits)
