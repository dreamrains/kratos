
from data_agent.session.history import committed_answer_refs
import json





























# ── P3 (D10): claim-type calibration (C01–C08) ──

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request, native_method_call, native_tool_receipt
from tests.support.publication_inputs import persist_original_data




class TestCSeriesCalibration:

    def test_c01_descriptive_exact_sum_not_flagged_small_sample(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'真实计算orders的amount合计，再保留研究注解；自报样本、时间、置信度或因果方法不授事实。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(native_method_call(loop,"record_evidence_record",record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c02_descriptive_generalization_gets_scope_limitation(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'真实计算orders的amount合计，再保留研究注解；自报样本、时间、置信度或因果方法不授事实。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":'全部市场的订单合计为120',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(native_method_call(loop,"record_evidence_record",record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='全部市场的订单合计为120' for c in facts)

    def test_c03_single_source_descriptive_fact_not_denied(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'真实计算orders的amount合计，再保留研究注解；自报样本、时间、置信度或因果方法不授事实。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(native_method_call(loop,"record_evidence_record",record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c04_large_sample_does_not_silence_method_issues(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'真实计算orders的amount合计，再保留研究注解；自报样本、时间、置信度或因果方法不授事实。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":10000,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(native_method_call(loop,"record_evidence_record",record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c05_structured_365_day_window_not_flagged_short(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'真实计算orders的amount合计，再保留研究注解；自报样本、时间、置信度或因果方法不授事实。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'365天',"significance":"not significant"}
        output=json.loads(native_method_call(loop,"record_evidence_record",record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c06_unparseable_window_adds_no_fabricated_warning(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        native_operation_request(loop,'真实计算orders的amount合计，再保留研究注解；自报样本、时间、置信度或因果方法不授事实。',['describe_dataset','record_evidence_record'])
        rid, _ = execute(loop, "describe_dataset", {"name":"orders","record_count":False,"sum_columns":["amount"]})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'节假日季',"significance":"not significant"}
        output=json.loads(native_method_call(loop,"record_evidence_record",record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)


    def test_c08_causal_method_annotation_cannot_grant_fact_strength(self,engine):
        evidence = {
            "id": "ev_causal",
            "claim": "营销活动导致收入提升。",
            "dataset": "sales",
            "method": "did",
            "sample_size": 1200,
            "time_scope": "2026-05-01 to 2026-05-31",
            "calculation_method": "difference in differences",
            "method_detail": "treated vs control periods",
            "limitations": ["parallel trends assumption not fully checked"],
            "confidence": "medium",
        }

        import pandas as pd
        from data_agent.agent.publication.native import resolve_native_products
        loop,_=engine
        persist_original_data(loop,'sales',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':[10]*6+[20]*6}))
        native_operation_request(loop,'只计算sales的amount实际合计，再保存原did研究注解；没有执行DID，不能以方法名或1200样本声明因果。',['describe_dataset','record_evidence_record'])
        receipt,actual=native_tool_receipt(loop,'registry','describe_dataset',{'name':'sales','record_count':False,'sum_columns':['amount']})
        assert receipt and not actual.get('error')
        result=json.loads(native_method_call(loop,'record_evidence_record',{**evidence,'tool_calls':['describe_dataset'],
            'tool_receipt_ids':[receipt],'result_summary':'原did方法与1200样本仅为研究注解，实际只执行12条描述合计。'}))
        assert result['type']=='evidence_record'
        saved=loop.context.analysis_state.evidence_records[-1]
        assert saved['claim']==evidence['claim'] and saved['method']=='did'
        assert saved['limitations']==evidence['limitations'] and saved['confidence']=='medium'
        assert saved['reported_statistical_details']['sample_size']==1200 and saved['sample_size']==12
        assert saved['statistical_inference'] is False and saved['tool_receipt_ids']==[receipt]
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=receipt)[0]
        assert next(c['value'] for c in facts if c['target'].get('statistic')=='sum' and c['target'].get('metric')=='amount')==180
        assert all(c['label']!=evidence['claim'] for c in facts)
        assert not any(r['tool_name']=='causal_analysis' for r in loop.context.analysis_state.tool_receipts)
        assert not committed_answer_refs(loop.session_id)
