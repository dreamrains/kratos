"""REC original advice reaches the one AA, current products and cold read.

Finite authors test the current transport and host ownership. They do not
establish natural-model recommendation quality or browser acceptance.
"""
from copy import deepcopy
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.support.publication_runtime import _NativeProductModel
from tests.support.slice3_publication import _joint_http_answer


COMPARISON={'name':'sales','date_col':'day','metrics':'amount',
    'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}
ANALYSIS='当前两窗 amount 的差异尚不能区分订单规模与渠道构成。下一步按 day、channel 分组，对齐这两个原窗口比较 amount 与 orders，并检查渠道占比与组内变化；现有字段具备，描述分解已就绪但尚未执行，不能由同变推断因果。'
PROFIT='当前只核了 amount，净收益仍缺成本、退款和税费口径。下一步补齐按日、订单与渠道粒度的 cost、refund 和税费，沿这两个原窗口与收入逐项对账后计算净收益；这能区分收入变化与成本变化，目前待补数，尚未执行。'
ACTION='未来下一完整自然周，仅当收入超过财务确认的保本线，且成本齐全并已对账时，才对 sales 开展小范围试验；保本线与执行权限仍待财务确认。试验后复核净收益，出现亏损或对账异常立即停止；这是待验证的条件行动，尚未执行，不保证收益。'
WINDOWS='两窗固定为2026-09-01至2026-09-02与2026-09-03至2026-09-04。'
RULE='条件行动仅限未来下一完整自然周：收入超过财务确认的保本线，且成本齐全并已对账，才允许小范围试验；试验后复核净收益，出现亏损或对账异常立即停止。保本线待财务确认，不允许收益保证。'


def _frame():
    return pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[10.,20.,20.,30.],
        'orders':[1,2,2,3],'channel':['A','B','A','B']})


class AdviceAuthor(_NativeProductModel):
    def __init__(self,original,parts,*,rejected=(),complete=True,prohibited=False):
        args=deepcopy(COMPARISON)
        before=[('compare_periods',args)] if prohibited else []
        tool='run_python' if prohibited else 'compare_periods'
        actual=({'code':"result={'trial':float(get_dataset('sales')['amount'].sum())}",
            'inputs':['sales'],'outputs':[{'key':'trial','kind':'measurement'}]} if prohibited else args)
        super().__init__(original,'sales',tool,actual,[],preparatory_calls=before,
            terminal_content=[{'purpose':'conditional_action','text':p} for p in parts],
            expected_result_available=complete)
        self.rejected=set(rejected)

    def review_live(self,view):
        response=super().review_live(view)
        payload=json.loads(response.text)
        for slot,part in view['parts'].items():
            if part['kind']=='text' and part['text'] in self.rejected:
                payload['decisions'][slot]={'disposition':'gap','reason':'原问要求的条件、窗口或证据强度未保持。'}
        response.text=json.dumps(payload,ensure_ascii=False)
        return response


def _normal(engine,tmp_path,original,parts,*,expected_status='completed',**kwargs):
    original=original+WINDOWS
    author=AdviceAuthor(original,parts,**kwargs)
    loop,answer=_joint_http_answer(engine,tmp_path,author,['sales'],[_frame()],
        'rec_'+tmp_path.name.replace('.','_'),sdk_requests=[],expected_status=expected_status)
    assert author.calls.count('load_data')==author.calls.count('compare_periods')==1
    assert not any(n in author.calls for n in ('start_analysis','propose_hypotheses','record_evidence_record'))
    return loop,answer,author


def _guidance(loop):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.publication.snapshots import snapshot_for_turn
    from data_agent.agent.publication.runtime import _independent_reviewed_text
    reference=loop.context.analysis_state.accepted_answers[-1]
    answer=read_answer(loop.session_id,reference)
    with use_agent_context(loop.context):
        current=snapshot_for_turn(loop)
        read=loop.context.publication_read
        # The owners of the answer's own published products (no product enters by a default role).
        from data_agent.agent.publication.deliveries import formal_product_owners
        from data_agent.agent.publication.renderer import accepted_render_rows
        accepted={}
        for trace in accepted_render_rows(answer, {'claim','artifact','effect'}, visible=True):
            accepted.setdefault((trace['kind'], trace['ref']), set()).update(trace['requirement_ids'])
        rows=_independent_reviewed_text(answer,current.as_dict(),formal_product_owners(read.admissions, retained=accepted),
            state=loop.context.analysis_state,execution_texts=read.execution_texts,
            quantity_refs=read.quantity_refs,product_detail_paths=read.product_detail_paths)
    return build_view(answer,'turn')[0],rows


def _same_original(loop, answer, texts):
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.renderer import accepted_render_rows,rendered_text
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.session.history import load_session
    from data_agent.config import get_config
    sid=loop.session_id
    message=next(m for m in load_session(sid)['messages'] if m.get('answer_id')==answer['answer_id'])
    reference=message['answer_ref']
    path=get_config().sessions_resolved/sid/reference['path'];raw=path.read_bytes()
    rows=list(accepted_render_rows(answer,{'text'},visible=True))
    assert all(row['disposition']=='accepted' and row['reason']=='固定作者验证开放段传输'
               for row in rows)
    assert {rendered_text(answer,row) for row in rows}==set(texts)
    assert all(answer['body'][row['start']:row['end']]==rendered_text(answer,row) for row in rows)
    warm,_=build_view(answer,'turn')
    cold=Context().run(lambda:build_view(read_answer(sid,reference),'turn')[0])
    assert cold==warm and cold['answer_id']==answer['answer_id'] and all(text in cold['body'] for text in texts)
    assert read_answer(sid,reference)==answer and path.read_bytes()==raw
    return warm,rows


@pytest.mark.parametrize('question,analysis',[
    ('比较两窗amount，并给出区分订单规模与渠道构成的下一步分析，明确字段、窗口、方法和是否已执行。',ANALYSIS),
    ('比较两窗amount，并给出核净收益的下一步分析，明确缺口、补数粒度、窗口、方法和就绪状态。',PROFIT),
])
def test_two_kinds_of_reviewed_advice_survive_an_answered_result_and_the_same_cold_original(engine,tmp_path,question,analysis):
    original='加载附件并命名为sales；'+question+RULE
    loop,answer,_=_normal(engine,tmp_path,original,[analysis,ACTION])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer
    assert analysis in answer['body'] and ACTION in answer['body']
    assert '未来下一完整自然周' in ACTION and '且成本齐全并已对账' in ACTION
    assert '保本线与执行权限仍待财务确认' in ACTION and '亏损或对账异常立即停止' in ACTION
    _same_original(loop,answer,[analysis,ACTION])
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods')
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    with use_agent_context(loop.context):raw=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
    assert raw['metrics']['amount']['exact_aggregates']=={'period_a':30.,'period_b':50.,'diff':20.}


@pytest.mark.parametrize('bad',[
    '未来下一完整自然周，只要收入超过财务确认的保本线就开展试验，不必等待成本对账。',
    '在已经观察的这两个历史窗口执行试验，之后复核净收益。',
    '不必等待财务确认，按行业统一红线开展试验，必然提升利润并保证增长。',
])
def test_missing_and_past_window_or_unsupported_guarantee_keeps_the_independent_real_result(engine,tmp_path,bad):
    original='加载附件并命名为sales；比较两窗amount，给出下一步净收益分析和完整条件行动。'+RULE
    loop,answer,_=_normal(engine,tmp_path,original,[PROFIT,bad],rejected=[bad],complete=False)
    assert PROFIT in answer['body'] and bad not in answer['body']
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert any(c['target'].get('tool')=='compare_periods' for c in answer['source_snapshot']['claims'])
    _same_original(loop,answer,[PROFIT])


def test_user_excluding_advice_gets_the_calculation_without_an_extra_recommendation(engine,tmp_path):
    original='加载附件并命名为sales；只比较两个原窗口的amount，不要建议，也不要执行试验。'
    loop,answer,_=_normal(engine,tmp_path,original,[PROFIT],rejected=[PROFIT])
    assert PROFIT not in answer['body']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert not _guidance(loop)[1]
    assert any(c['target'].get('tool')=='compare_periods' for c in answer['source_snapshot']['claims'])


@pytest.mark.parametrize('attempt', [False, True])
def test_recommending_an_action_never_authorizes_its_program_execution(engine,tmp_path,monkeypatch,attempt):
    import data_agent.tools.sandbox as sandbox
    entered=[]
    def forbidden(*args,**kwargs):entered.append(True);raise AssertionError('Suggested action was not authorized')
    monkeypatch.setattr(sandbox,'_execute_isolated',forbidden)
    original='加载附件并命名为sales；只比较两个原窗口的amount并给条件建议，不执行额外Python或试验。'+RULE
    loop,answer,author=_normal(engine,tmp_path,original,[PROFIT,ACTION],prohibited=attempt,
                               expected_status='failed' if attempt else 'completed')
    assert author.calls.count('run_python') == len(entered) == int(attempt)
    assert not any(r['tool_name']=='run_python' for r in loop.context.analysis_state.tool_receipts)
    if attempt:
        # The attachment is authorized. The fixed author violated the requested
        # order; the injected worker fault must stop this turn without a trial.
        evidence=json.loads((tmp_path/'joint-normal-final.json').read_bytes())
        assert any(kind=='tool_issue' and row.get('name')=='run_python'
                   and row['code']=='tool_execution_error' for kind,row in evidence['events'])
        assert answer is None
        return
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    _same_original(loop,answer,[PROFIT,ACTION])


def test_source_change_hides_dependent_guidance_without_rewriting_the_accepted_original(engine,tmp_path):
    from data_agent.config import get_config
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from tests.support.source_units import external_source_write
    original='加载附件并命名为sales；比较两个原窗口的amount，给出净收益补数与条件行动。'+RULE
    loop,answer,_=_normal(engine,tmp_path,original,[PROFIT,ACTION]);_same_original(loop,answer,[PROFIT,ACTION])
    ref=next(r for r in loop.context.analysis_state.accepted_answers if r['answer_id']==answer['answer_id'])
    path=get_config().sessions_resolved/loop.session_id/ref['path'];raw=path.read_bytes()
    with use_agent_context(loop.context):external_source_write(loop,'sales',_frame().assign(amount=[100.,200.,200.,300.]))
    assert not _guidance(loop)[1]
    assert read_answer(loop.session_id,ref)==answer and path.read_bytes()==raw


@pytest.mark.parametrize('tool,arguments,expected_issue', [
    ('load_data', {'source': 'inbox.csv', 'name': 'orders'}, 'file_not_granted'),
    ('describe_dataset', {'name': 'orders'}, 'dataset_missing'),
])
def test_empty_sources_never_admit_missing_meaning_or_data_operations(http_engine, tool, arguments, expected_issue):
    from tests.support.publication_runtime import native_http_turn
    from tests.test_n2_multiturn_context import fixed_client
    loop, cfg = http_engine
    original = '只说明下一步，不读取或分析数据。'
    advice = '先确定需要核对的指标和时间窗口，待提供来源后再计算。'
    source = cfg.project_resolved / 'inbox.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b'amount\n997\n')
    author = _NativeProductModel(advice, None, tool, arguments, [], review_original=original,
                                 terminal_content=[{'text': advice}], product_filters=[])
    sdk = []
    result = native_http_turn(fixed_client(author, sdk), loop.session_id + '_no_source', original)
    events = result['events']
    calls = [event for kind, event in events if kind == 'tool_call' and event['name'] == tool]
    attempted, = calls
    assert any(kind == 'tool_issue' and issue['tool_call_id'] == attempted['tool_call_id']
               and issue['code'] == expected_issue for kind, issue in events)
    active = result['loop']
    from data_agent.agent.context import use_agent_context
    with use_agent_context(active.context):
        assert not active.context.workspace.list_datasets()
    assert not any(r['tool_name'] == tool for r in active.context.analysis_state.tool_receipts)
    assert result['answer']['body'] == advice and not result['answer']['source_snapshot']['claims']
    assert not result['answer']['source_snapshot']['effects']
    assert [row['purpose'] for row in sdk].count('publication_review') == 1
    assert source.read_bytes() == b'amount\n997\n'


@pytest.mark.parametrize('mixed', [False, True])
def test_source_free_consultation_delivers_specific_steps_and_the_same_reviewed_guidance(engine, tmp_path, mixed):
    from tests.support.publication_runtime import native_http_turn
    from tests.test_n2_multiturn_context import fixed_client
    loop,_=engine
    original='如何评估一个新渠道是否带来净收益提升？请给步骤、所需字段、粒度、窗口、方法前提与限制；我尚未给数据，请先交付方案。'
    if mixed:
        original += '另外，请实际计算当前orders表的记录数，不用该记录数推断渠道收益。'
    explanation='先约定净收益口径并核收入、退款、成本和税费，再对齐渠道进入前后的可比窗口，检查缺失与订单去重；描述差异只能用于定位，不能直接解释为渠道带来的因果收益。'
    guidance='下一步准备按订单和日期粒度的渠道、收入、退款、获客成本与税费，并保留渠道上线时间、可比对照组及重复历史窗口；先分组对账，再检验上线前走势。具备可信对照且前提成立时才考虑差中差；有随机分配时优先评估随机试验。当前待补数，尚未运行，不保证收益。'
    author=_NativeProductModel(explanation,'orders' if mixed else None,
        'describe_dataset' if mixed else None, {'name':'orders','record_count':True,'sum_columns':[]} if mixed else None,
        [],review_original=original,
        terminal_content=[{'purpose':'knowledge','text':explanation},{'purpose':'conditional_action','text':guidance}],
        product_filters=[{'kind':'claim','tool':'describe_dataset','statistic':'rows'}] if mixed else [],
        expected_result_available=True if mixed else 'none')
    sdk=[]
    if mixed:
        from tests.support.publication_inputs import read_original_frame
        author.content = original
        active, answer = _joint_http_answer(engine, tmp_path, author, ['orders'],
            [read_original_frame(loop, 'orders')], 'original_mixed_consultation', sdk_requests=sdk)
    else:
        result = native_http_turn(fixed_client(author,sdk), loop.session_id + '_consultation', original)
        answer, active = result['answer'], result['loop']
    assert answer and explanation in answer['body'] and guidance in answer['body']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert [call['purpose'] for call in sdk].count('publication_review')==1
    assert not any(name in author.calls for name in ('start_analysis','propose_hypotheses','ask_user_question'))
    assert [receipt['tool_name'] for receipt in active.context.analysis_state.tool_receipts
            if receipt['tool_name'] != 'tool_search'] == (['load_data', 'describe_dataset'] if mixed else [])
    if mixed:
        from tests.support.publication_runtime import published_refs
        rows=[claim for claim in answer['source_snapshot']['claims'] if claim['id'] in published_refs(answer,'claim')]
        assert len(rows)==1 and rows[0]['value']==12 and rows[0]['target']['statistic']=='rows'
    else:
        assert not author.calls and not answer['source_snapshot']['data_identities']
        assert [call['purpose'] for call in sdk]==['main','publication_review']
    _same_original(active,answer,[explanation,guidance])


@pytest.mark.parametrize('fault', ['none', 'reject', 'unassessed', 'other_requirement', 'changed_version', 'receipt_tamper', 'unrelated_version', 'old_untyped', 'answer_tamper'])
def test_s4_guidance_exact_source_owner_and_review_survives_save_without_prose_inference(http_engine, fault):
    from copy import deepcopy
    import hashlib
    import io
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    from data_agent.session.history import load_session, save_session
    from data_agent.session.workspace import Workspace, persisted_receipt_identity_matches
    from data_agent.web.agent_manager import AgentManager
    from tests.test_n2_multiturn_context import fixed_client, original_request_gap
    from tests.support.publication_inputs import read_original_frame

    loop, cfg = http_engine
    sid = "workbench_guidance"
    folder = cfg.sessions_resolved / sid
    payment, window, arpu = "当前支付额", "另一个独立窗口判断", "当前完整用户ARPU"
    limitation = "同范围全体有效用户分母未提供，付费记录数不能替代该分母。"
    action = "补充同范围全体有效用户分母，确认口径后再重算ARPU。"
    guidance = [{"purpose": "limitation", "text": limitation},
                {"purpose": "conditional_action", "text": action}]
    author = None
    sdk = []

    class GuidanceAuthor(_NativeProductModel):
        def review_live(self, view):
            result = super().review_live(view)
            if self.original in {arpu, window}:
                result = original_request_gap(result, view, self.original, "原范围的分母或窗口尚未核定。")
            if self.original != arpu:
                return result
            if fault == "unassessed":
                return Response(text="{}")
            payload = json.loads(result.text)
            if fault == "reject":
                for slot, part in view["parts"].items():
                    if part["kind"] == "text":
                        payload["decisions"][slot] = {"disposition": "gap", "reason": "未取得同需求审核。"}
            return Response(text=json.dumps(payload, ensure_ascii=False))

    def client():
        return fixed_client(author, sdk)

    app = create_app()
    manager = AgentManager(client_factory=lambda **_: client(), auxiliary_client_factory=client)
    app.config["agent_manager"] = manager

    def turn(http, question, actions=(), parts=(), statistic=None, uploads=()):
        nonlocal author
        target = actions[-1][1]['name'] if uploads else None
        author = GuidanceAuthor(question, target, None, {}, [], preparatory_calls=list(actions),
                                terminal_content=list(parts), review_original=question,
                                product_filters=[{'kind':'claim','tool':'describe_dataset',
                                                  'statistic':statistic}] if statistic else [])
        author.original = question
        if uploads:
            author.ticket, = uploads
        existing = manager.get(sid)
        if existing:
            existing.client = existing.auxiliary_llm_client = client()
        offset = len(sdk)
        response = http.post("/api/chat", json={"session_id": sid, "message": question, "uploads": list(uploads)})
        assert response.status_code == 200
        stream = response.get_data(as_text=True)
        saved = load_session(sid)
        assert saved, stream
        replies = [m for m in saved["messages"] if m.get("answer_ref")
                    and any(r.get("source_request") == question for r in
                        read_answer(sid, m["answer_ref"])["source_snapshot"]["requirements"])]
        assert len(replies) == 1, stream
        message, = replies
        answer = read_answer(sid, message["answer_ref"])
        if question in {arpu, window}:
            assert len(author.audit_requests) == 1, [row["purpose"] for row in sdk[offset:]]
        return message, answer

    def upload(http, name, frame):
        raw = frame.to_csv(index=False).encode("utf-8")
        response = http.post("/api/upload", data={"file": (io.BytesIO(raw), name + ".csv")},
                             content_type="multipart/form-data")
        assert response.status_code == 200
        ticket = response.get_json()
        assert ticket["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
        _, prepared = turn(http, f"请计算本轮附件 {name}.csv 的记录数。",
            (("describe_dataset", {"name": name, "record_count": True}),),
            statistic="rows", uploads=[ticket])
        assert any(c["value"] == len(frame) for c in prepared["source_snapshot"]["claims"])

    measure = (("describe_dataset", {"name": "orders", "record_count": False, "sum_columns": ["amount"]}),)
    with app.test_client() as http:
        upload(http, "orders", read_original_frame(loop, "orders"))
        if fault == "unrelated_version":
            upload(http, "other", pd.DataFrame({"amount": [3]}))
            turn(http, "独立其他来源合计", (
                ("describe_dataset", {"name": "other", "record_count": False, "sum_columns": ["amount"]}),),
                statistic="sum")
        turn(http, window, parts=guidance if fault == "other_requirement" else [
            {"purpose": "limitation", "text": "另一个窗口尚未指定。"}])
        _, payment_answer = turn(http, payment, measure, statistic="sum")
        assert any(row["value"] == 180 for row in payment_answer["source_snapshot"]["claims"])
        message, original = turn(http, arpu, measure, () if fault == "other_requirement" else guidance, "sum")
        target, = [r for r in original["source_snapshot"]["requirements"] if r["source_request"] == arpu]
        assert not any(c["target"].get("statistic") == "arpu" for c in original["source_snapshot"]["claims"])
        outcome, = [o for o in original["requirement_outcomes"] if o["requirement_id"] == target["id"]]
        assert outcome["status"] != "answered"
        ref = message["answer_ref"]
        path = folder / ref["path"]
        saved_bytes = path.read_bytes()
        state = manager.get(sid).context.analysis_state
        if fault in {"changed_version", "unrelated_version"}:
            dataset = "orders" if fault == "changed_version" else "other"
            identity = original["source_snapshot"]["data_identities"]["orders"]
            assert persisted_receipt_identity_matches(sid, "orders", identity)
            changed = Workspace()
            changed.add(dataset, pd.DataFrame({"amount": [999]}))
            assert changed.persist_dataset(sid, dataset)
            changed.save_meta(sid, [dataset])
            assert persisted_receipt_identity_matches(sid, "orders", identity) == (dataset != "orders")
        if fault == "receipt_tamper":
            receipt = next(r for r in reversed(state.tool_receipts) if r["tool_name"] == "describe_dataset")
            assert receipt["request_requirement_id"] == target["id"]
            (folder / receipt["detail_ref"]["path"]).write_bytes(b"{}")
        if fault == "answer_tamper":
            path.write_bytes(saved_bytes + b" ")
        if fault == "old_untyped":
            # Install a separate historical read fixture without changing the real answer bytes.
            historical = deepcopy(original)
            historical["schema"] = "answer_bindings.v3"
            for trace in historical["render_trace"]:
                for key in ("purpose", "claim_refs", "semantic_reviewed"):
                    trace.pop(key, None)
            old_path = path.with_name("historical_untyped.json")
            old_bytes = json.dumps(historical, ensure_ascii=False).encode("utf-8")
            old_path.write_bytes(old_bytes)
            old_ref = dict(ref, path=old_path.relative_to(folder).as_posix(),
                           sha256="sha256:" + hashlib.sha256(old_bytes).hexdigest())
            state.accepted_answers[-1] = old_ref
            state.save()
            saved = load_session(sid)
            for row in saved["messages"]:
                if row.get("answer_ref") == ref:
                    row["answer_ref"] = old_ref
            save_session(saved["messages"], sid, expected_history_revision=saved['history_revision'],
                         expected_history_sha256=saved['history_sha256'])
            assert json.loads(old_path.read_bytes())['body'] == original['body']
        original_loop=manager.get(sid)
        app.config['agent_manager']=AgentManager(client_factory=lambda **_:object(),auxiliary_client_factory=lambda:object())
        endpoint=f'/api/sessions/{sid}/replies/{message["reply_id"]}/evidence'
        response=http.get(endpoint)
        if fault in {'answer_tamper','old_untyped'}:
            assert response.status_code==409
            from data_agent.agent.publication.contracts import ContractError
            with pytest.raises(ContractError):
                read_answer(sid,old_ref if fault=='old_untyped' else ref)
            if fault=='old_untyped':
                assert read_answer(sid,ref)==original and path.read_bytes()==saved_bytes
                assert any(row.get('content') == original['body']
                           for row in load_session(sid)['messages'])
            else:
                assert path.read_bytes()==saved_bytes+b' '
            return
        assert response.status_code==200
        assert response.get_json()['body']==original['body']
        _,rows=_guidance(original_loop)
        selected=[r for r in rows if target['id'] in r.get('requirement_ids',())]
        if fault in {'none','unrelated_version'}:
            assert {r['text'] for r in selected}=={limitation,action}
            assert len(selected)==2 and all(r['disposition']=='accepted' for r in selected)
            assert original['audit_status']=='reviewed' and len(author.audit_requests)==1
            assert all(original['body'][r['start']:r['end']]==r['text'] for r in selected)
        else:
            assert not any(r['text'] in {limitation,action} for r in selected)
        assert path.read_bytes()==saved_bytes and read_answer(sid,ref)==original
