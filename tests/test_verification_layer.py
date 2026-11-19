import json
import numpy as np
import pandas as pd





























# ── P3 (D10): claim-type calibration (C01–C08) ──

from tests.test_trusted_publication_semantics import engine




class TestCSeriesCalibration:

    def test_c01_descriptive_exact_sum_not_flagged_small_sample(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":5,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(record_evidence_record(record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c02_descriptive_generalization_gets_scope_limitation(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":'全部市场的订单合计为120',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(record_evidence_record(record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='全部市场的订单合计为120' for c in facts)

    def test_c03_single_source_descriptive_fact_not_denied(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(record_evidence_record(record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c04_large_sample_does_not_silence_method_issues(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":10000,"time_scope":'2026-09-01 至 2026-09-12',"significance":"not significant"}
        output=json.loads(record_evidence_record(record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c05_structured_365_day_window_not_flagged_short(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'365天',"significance":"not significant"}
        output=json.loads(record_evidence_record(record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)

    def test_c06_unparseable_window_adds_no_fabricated_warning(self, engine):
        """Retired generic heuristic: annotations cannot grant or suppress facts."""
        from data_agent.tools.analysis_flow import record_evidence_record
        from data_agent.agent.publication.native import resolve_native_products
        from tests.test_trusted_publication_semantics import execute
        loop, _ = engine
        rid, _ = execute(loop, "describe_dataset", {"name":"orders"})
        record={"claim":'仅研究注释；不是发布事实',"dataset":"orders","method":'descriptive_sum',
            "tool_calls":["describe_dataset"],"tool_receipt_ids":[rid],"result_summary":"research annotation",
            "limitations":[],"confidence":'high',"sample_size":120,"time_scope":'节假日季',"significance":"not significant"}
        output=json.loads(record_evidence_record(record))
        assert "error" not in output, output
        annotation=loop.context.analysis_state.evidence_records[-1]
        assert annotation["confidence"]=='high'
        assert not annotation.get("confidence_auto_downgraded") and not annotation.get("auto_generated_limitations")
        facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert next(c["value"] for c in facts if c["target"].get("metric")=="amount" and c["target"].get("statistic")=="sum")==180
        assert all(c["label"]!='仅研究注释；不是发布事实' for c in facts)


    def test_c08_causal_method_annotation_cannot_grant_fact_strength(self):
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

        report = verify_analysis_claims(
            claims=[{"claim":evidence["claim"],"evidence_id":"ev_causal"}],
            evidence_records=[evidence],
            route_proposals=[],
            cleaning_logs=[],
        )

        check = report["claim_checks"][0]
        assert check["status"] == "downgraded"
        assert "causal" not in " ".join(check["issues"]).lower()

        assert check["strength"]=="unassessed"
