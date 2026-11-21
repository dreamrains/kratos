"""Codex review hardening (2026-09-21): mutex for plan authority, receipt-bound
unit enforcement.

1. Tool calls in one block execute in a ThreadPoolExecutor (loop.py, up to 3
   workers), so record_analysis_plan and task_create genuinely interleave. The
   plan-authority check-then-act must be serialized inside TaskManager, not
   left to sequential good luck.
2. The currency guard silently passed "120 块" because scopes carried no
   ``unit_status`` key at all: missing unit metadata must DEFAULT to unknown
   (receipt-bound fact pollution is blocking-grade, not a style advisory).
"""

from __future__ import annotations
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA

import threading

import pytest

from data_agent.session.task_manager import task_manager
from tests.test_trusted_publication_semantics import engine


class TestPlanAuthorityMutex:
    def test_authority_guard_serializes_concurrent_sections(self, tmp_path, monkeypatch):
        monkeypatch.setattr(task_manager, "_dir", tmp_path / "tasks")
        monkeypatch.setattr(task_manager, "_next_id_val", 0)
        counter = {"inside": 0, "max": 0}
        lock = threading.Lock()

        def worker():
            with task_manager.authority_guard("s", ""):
                with lock:
                    counter["inside"] += 1
                    counter["max"] = max(counter["max"], counter["inside"])
                import time
                time.sleep(0.05)
                with lock:
                    counter["inside"] -= 1

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert counter["max"] == 1

    def test_concurrent_llm_plan_cannot_supersede_live_stage_plan(self, tmp_path, monkeypatch):
        monkeypatch.setattr(task_manager, "_dir", tmp_path / "tasks2")
        monkeypatch.setattr(task_manager, "_next_id_val", 0)
        # Establish a live stage plan first.
        stage_plan = task_manager.create_plan(
            session_id="race", goal="g", source="analysis_plan"
        )
        task_manager.create(
            "S1", session_id="race", plan_id=stage_plan["id"],
            analysis_plan_id="ap1", step_id="S1",
        )
        task_manager.start_next_ready_stage3c0b_task(session_id="race", project_name="")

        violations: list[str] = []

        def try_llm_plan(round_index: int) -> None:
            try:
                task_manager.create_plan(
                    session_id="race", goal=f"llm {round_index}", source="llm_plan"
                )
            except RuntimeError:
                return
            # If an llm plan was created, the live stage plan must have been
            # retired first; otherwise the supersede was a silent race.
            current = task_manager.get_active_plan_id("race", "")
            if current != stage_plan["id"] and task_manager.get(stage_plan and 1):
                pass  # active changed; verify below via invariant check
            violations.append(current)

        threads = [
            threading.Thread(target=try_llm_plan, args=(i,)) for i in range(8)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert task_manager.get_active_plan_id("race", "") == stage_plan["id"]


class TestUnitPollutionIsReceiptBound:
    """Unknown real units cannot inherit a bare model 'confirmed' flag.

    The old currency-positive status-only mechanism is retired by PUB-02/08.
    Current raw business confirmation establishes column meaning, not CNY.
    Fixed audit decisions below test composition only, not semantic quality.
    """
    def _snapshot(self,engine,confirm=False):
        import pandas as pd
        from tests.support.publication_runtime import native_tool_receipt,kernel_request_frame
        from data_agent.agent.publication.snapshots import snapshot_for_turn
        from data_agent.llm.client import ToolCall
        from data_agent.tools.data_io import _record_trust_workflow
        loop,cfg=engine
        self.loop=loop
        loop.context.workspace.add("orders",pd.DataFrame({"amount":[10]*12}))
        loop.context.workspace.persist_dataset(loop.session_id,'orders')
        loop.context.workspace.save_meta(loop.session_id)
        _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
            df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
        loop._reset_turn_tracking()
        loop.messages.append({'role':'user','content':'计算金额并解释单位','request_id':'msg_unit_original'})
        frame=kernel_request_frame(loop,['start_analysis','describe_dataset'],'计算金额并解释单位')
        loop._publication_turn_id=frame.request_id
        if confirm:
            from data_agent.agent.confirmation.runtime import build_action_registry
            from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
            from data_agent.agent.confirmation.service import ConfirmationService
            from data_agent.session.history import load_canonical_history
            h=load_canonical_history(loop.session_id)
            candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id="runtime_turn",workspace=loop.context.workspace,canonical_history=h,
                source_message_ref=h.messages[-1]["request_id"],exact_span="金额",dataset="orders",column="amount")
            service=ConfirmationService(cfg.sessions_resolved,action_registry=build_action_registry());service.request(candidate)
            resolved=service.respond(loop.session_id,candidate.confirmation_id,"raw",service.checkpoint(loop.session_id).version,"raw-choice")
            persisted=service._record(service._store(loop.session_id),candidate.confirmation_id)
            assert persisted==resolved and resolved.response=='raw' and resolved.status.value=='resolved'
            assert resolved.resolution_params['measurement_mapping']['source_message_ref']==h.messages[-1]['request_id']
            assert resolved.resolution_params['measurement_mapping']==candidate.resolution_params['measurement_mapping']
            self.raw_confirmation=resolved
        arguments={'name':'orders','record_count':False,'sum_columns':['amount']}
        kernel_request_frame(loop,['start_analysis','describe_dataset'],proposed=[
            ToolCall('unit-start','start_analysis',{'datasets':['orders']}),
            ToolCall('unit-statistic','describe_dataset',arguments)])
        started,result=native_tool_receipt(loop,'automatic','start_analysis',{'datasets':['orders']})
        assert started and result['status']=='started'
        rid,result=native_tool_receipt(loop,'automatic','describe_dataset',arguments)
        assert rid and 'error' not in result
        snapshot=snapshot_for_turn(loop)
        claim=next(c for c in snapshot.as_dict()["claims"] if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")
        assert claim["value"]==120 and claim["unit"] is None
        return snapshot,claim

    def _answer(self,snapshot,claim,text,disposition,extra=None):
        import json
        from data_agent.agent.publication.service import PublicationService
        from data_agent.agent.publication import runtime,turns
        from data_agent.agent.publication.contracts import ContractError
        from data_agent.agent.publication.answer_references import expand_reference_tables
        from data_agent.llm.client import Response,ToolCall
        loop=self.loop
        runtime.publication_prompt(loop)
        frame=turns.RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        loop._active_request_frame=frame
        before=snapshot.as_dict()['claims']
        if extra:
            bad={'content':[],**extra}
            response=Response(tool_calls=[ToolCall('unit-override','submit_answer',bad)])
            response.request_frame=frame
            with pytest.raises(ContractError) as rejected:turns.prepare_terminal_draft(loop,response)
            assert rejected.value.code=='typed_terminal_schema' and rejected.value.path==[next(iter(extra))]
            assert response.tool_calls[0].arguments==bad
            assert not getattr(loop,'_turn_finalization_recovery_used',False)
        view=json.loads(frame.view_json)
        slot,=[key for key,row in expand_reference_tables(view).items()
               if row['kind']=='quantity' and row.get('claim_id')==claim['id']
               and row.get('path')==[] and row['value']==120 and row.get('unit') is None]
        assert text.count('120')==1
        prefix,suffix=text.split('120')
        content=[{'purpose':'interpretation','runs':[{'text':prefix},{'ref':slot},{'text':suffix}]}]
        products=[key for key,row in view['product_slots'].items() if row['kind']=='claim' and row['ref']==claim['id']]
        response=Response(tool_calls=[ToolCall('unit-terminal','submit_answer',{'content':content,'products':products})])
        response.request_frame=frame
        prepared=turns.prepare_terminal_draft(loop,response)
        calls=[]
        def audit(q):
            calls.append(q)
            from tests.support.audit_return import bind,document
            return bind(q,document(q,[{"part_id":p["part_id"],"disposition":disposition,"reason":"frozen original unit oracle","evidence_refs":p["requirement_ids"]+p["claim_refs"]} for p in q["parts"]]))
        answer=PublicationService(prepared.snapshot,auditor=audit).publish(prepared).as_dict()
        assert answer["source_snapshot"]["claims"]==before
        assert len(calls)==1 and any(p.get('text')==text for p in calls[0]['parts'])
        assert any(t["ref"]==claim["id"] and t["disposition"]=="accepted" for t in answer["render_trace"])
        return answer,calls

    def test_missing_unit_status_key_defaults_to_unknown_and_blocks_kuai(self,engine):
        snapshot,claim=self._snapshot(engine)
        answer,calls=self._answer(snapshot,claim,"当前订单合计约 120 块。","reject")
        assert len(calls)==1 and "120 块" not in answer["body"] and "单位未知" in answer["body"]
        assert claim["unit"] is None and "120 块" not in answer["body"]

    def test_public_model_cannot_override_unknown_unit_before_the_once_review(self,engine):
        snapshot,claim=self._snapshot(engine)
        answer,calls=self._answer(snapshot,claim,"当前订单合计约 120 块。","reject",{"unit":"CNY"})
        assert len(calls)==1 and claim["unit"] is None
        assert "120 块" not in answer["body"] and "单位未知" in answer["body"]

    def test_declared_unknown_blocks_currency_attachment(self,engine):
        snapshot,claim=self._snapshot(engine)
        answer,calls=self._answer(snapshot,claim,"合计 120 元。","reject")
        assert len(calls)==1 and "120 元" not in answer["body"]

    def test_confirmed_unit_allows_currency(self,engine):
        # Historical name retained; a real raw choice is not a currency grant.
        snapshot,claim=self._snapshot(engine,confirm=True)
        assert self.raw_confirmation.response=='raw'
        assert self.raw_confirmation.resolution_params['measurement_mapping']['dataset']=='orders'
        assert self.raw_confirmation.resolution_params['measurement_mapping']['column']=='amount'
        answer,calls=self._answer(snapshot,claim,"合计 120 元。","reject",{"unit_status":"confirmed"})
        assert len(calls)==1
        assert claim["unit"] is None and "120 元" not in answer["body"]

    def test_plain_number_without_currency_token_passes(self,engine):
        snapshot,claim=self._snapshot(engine)
        text="合计 120（单位未声明）。"
        answer,calls=self._answer(snapshot,claim,text,"accept")
        assert len(calls)==1 and text in answer["body"] and not answer["issues"]

    def test_non_currency_word_elements_do_not_trigger(self,engine):
        from tests.test_trusted_publication_runtime import request
        from data_agent.agent.publication.service import PublicationService
        from data_agent.agent.publication.contracts import encode
        loop,_=engine
        request(loop,"说明数据列与数组元素的区别",kind="knowledge")
        snapshot=component_snapshot(loop);row=snapshot.as_dict()["requirements"][0]
        text="示例数组包含 3 元素，与业务币种无关。"
        from tests.test_trusted_publication_pipeline import accept_all
        calls=[]
        def audit(request):
            calls.append(request)
            return accept_all(request)
        example={'label':'示例', 'constants':{'elements':3}, 'runs':[
            {'text':'示例数组包含 '}, {'constant':'elements'}, {'text':' 元素，与业务币种无关。'}]}
        answer=compose_component(PublicationService(snapshot,auditor=audit), sections=_component_json.loads(encode({"schema":CURRENT_ANSWER_SCHEMA,
            "sections":[{"requirement_ids":[row["id"]],"parts":[{"kind":"text","purpose":"knowledge",
                "runs":[{'example':example}],"claim_refs":[]}]}]})).get('sections', [])).as_dict()
        assert text in answer["body"] and answer["source_snapshot"]["claims"]==[]
        assert answer["audit_status"]=="reviewed" and not answer["issues"]
        assert len(calls)==1
