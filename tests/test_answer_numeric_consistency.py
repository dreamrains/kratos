from tests.support.publication_inputs import persist_original_data
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_candidate, component_snapshot
import pytest
from tests.test_shared_contract_normal_chains import engine as http_engine
import json as _component_json
from tests.support.component_drafts import compose_component
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
import json


from data_agent.agent.evidence_contracts import validate_derived_measurements

from tests.test_trusted_publication_semantics import engine


def _measurement(mid, value, unit="count", identity="v1"):

    return {

        "id": mid,

        "metric": mid,

        "definition": mid,

        "value": value,

        "unit": unit,

        "grain": "user",

        "population_scope": "new users",

        "time_scope": "2026-09",

        "method": "computed",

        "denominator": "all new users",

        "limitations": [],

        "data_identity": identity,

    }


def _derived(operation, refs, result, unit, *, scenario=False):

    return {

        "id": "dm_result",

        "operation": operation,

        "operand_refs": refs,

        "result": result,

        "unit": unit,

        "scale": "1",

        "rounding": "nearest displayed precision",

        "scope_ref": "new_users_2026_09",

        "scenario": scenario,

    }


@pytest.mark.parametrize("incorrect", [False, True])
def test_ac22_bound_product_rejects_tenfold_display_and_accepts_integer_rounding(http_engine,tmp_path,incorrect):
    _actual_product(http_engine,tmp_path,incorrect,"0.051",1142,"1.14万人")


@pytest.mark.parametrize("incorrect", [False, True])
def test_ac23_small_rate_product_rejects_3200_and_accepts_317(http_engine,tmp_path,incorrect):
    _actual_product(http_engine,tmp_path,incorrect,"0.01417",317,"3200人")


def test_ac24_percentage_points_and_relative_percent_are_different_operations():

    measurements = [_measurement("ordinary", "0.16803", "ratio"), _measurement("weighted", "0.17080", "ratio")]

    pp = _derived("percentage_point_change", ["ordinary", "weighted"], "0.277", "percentage_point")

    relative = _derived("percent_change", ["ordinary", "weighted"], "1.648515146104862", "percent")

    assert validate_derived_measurements([pp], measurements).ok

    assert validate_derived_measurements([relative], measurements).ok

    wrong = dict(relative, result="0.277")

    assert validate_derived_measurements([wrong], measurements).error_type == "derived_result_mismatch"


def test_ac25_undefined_and_nonfinite_derivations_fail_closed():

    zero = [_measurement("a", 0, "ratio"), _measurement("b", 1, "ratio")]

    assert validate_derived_measurements([_derived("ratio", ["b", "a"], 0, "ratio")], zero).error_type == "undefined_derived_measurement"

    assert validate_derived_measurements([_derived("ratio", ["a", "b"], "NaN", "ratio")], zero).error_type == "invalid_derived_result"

    negative = [_measurement("a", -2, "count"), _measurement("b", 1, "count")]

    assert validate_derived_measurements([_derived("percent_change", ["a", "b"], -150, "percent")], negative).error_type == "undefined_derived_measurement"

    mixed = [_measurement("a", 1, "CNY"), _measurement("b", 2, "USD")]

    assert validate_derived_measurements([_derived("sum", ["a", "b"], 3, "currency")], mixed).error_type == "derived_unit_mismatch"


def test_ac26_dates_versions_and_quoted_corrections_are_not_new_arithmetic_claims():
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from data_agent.agent.publication.service import PublicationService
    requirement={"id":"rq_knowledge","text":"解释舍入示例","source_turn":"actual_request",
        "claim_ids":[],"artifact_ids":[],"open_purposes":["knowledge"],"gap":None,"withdrawn":False}
    snapshot=freeze_host_snapshot(session_id="knowledge",turn_id="example",history_revision=1,requirement_revision=1,
        mode="consultation",requirements=[requirement],claims=[],artifacts=[],data_identities={})
    text="2026-09-07使用版本v2。原文‘22400人×5.1%约1.14万人’是错误说法；正确约1142人。"
    from tests.test_trusted_publication_pipeline import accept_all
    calls=[]
    def audit(request):
        calls.append(request)
        return accept_all(request)
    from tests.test_p4_illustrations import correction_example
    answer=compose_component(PublicationService(snapshot,auditor=audit), sections=_component_json.loads(encode({"schema":CURRENT_ANSWER_SCHEMA,
        "sections":[{"requirement_ids":["rq_knowledge"],"parts":[{"kind":"text","purpose":"knowledge",
            "runs":[{"example":correction_example()}],"claim_refs":[]}]}]})).get('sections', [])).as_dict()
    assert answer["body"].startswith(text) and answer["source_snapshot"]["claims"]==[]
    assert answer["audit_status"]=="reviewed" and answer["issues"]==[]
    assert len(calls)==1 and [p["kind"] for p in calls[0]["parts"]]==["text"]


def test_ac27_cross_version_operands_and_unlabelled_scenario_fail(engine):
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    import pandas as pd
    mixed=[_measurement("a",10,identity="v1"),_measurement("b",12,identity="v2")]
    assert validate_derived_measurements([_derived("difference",["a","b"],-2,"count")],mixed).error_type=="derived_source_mismatch"
    loop,_=engine
    persist_original_data(loop,"retention",pd.DataFrame({"day":range(1,8),"value":[.55,.42,.31,.24,.18,.13,.1]}))
    request(loop,"显示未验证参数情景",{'kind': 'series', 'scope': {'datasets': ['retention'], 'parameters': {'scenario_points': [30]}}})
    execute(loop,"curve_fitting",{"name":"retention","x_col":"day","y_col":"value","scenario_points":[30]})
    snapshot=component_snapshot(loop);answer=compose_component(PublicationService(snapshot), sections=_component_json.loads(draft(snapshot)).get('sections', [])).as_dict()
    scenario=next(c for c in answer["source_snapshot"]["claims"] if c["target"].get("statistic")=="scenario")
    assert "未验证参数情景" in answer["body"] and "未来真实值未知" in answer["body"]
    assert all(row["validation"]=="none" and row["status"]=="unvalidated" for row in scenario["value"])
    assert any(row["value"]<0 for row in scenario["value"])


def test_ac29_multiple_issue_classes_are_returned_together(engine):
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop,_=engine
    request(loop,"计算记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop);rid=snapshot.as_dict()["requirements"][0]["id"]
    answer=compose_component(PublicationService(snapshot), sections=_component_json.loads(encode({"schema":CURRENT_ANSWER_SCHEMA,
        "sections":[{"requirement_ids":["foreign_requirement"],"parts":[]},
                    {"requirement_ids":[rid],"parts":[{"kind":"claim","ref":"foreign_claim"}]}]})).get('sections', [])).as_dict()
    assert {i["code"] for i in answer["issues"]}=={"unknown_requirement_ref","unknown_claim_ref"}
    assert any(c["label"]=="记录数" and c["value"]==12 for c in answer["source_snapshot"]["claims"])
    assert answer["requirement_outcomes"][0]["status"]!="answered"
    from tests.support.publication_runtime import draft
    _,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    assert error is None and loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'


def _actual_product(engine,tmp_path,incorrect,rate,expected_rounded,wrong_display):
    from decimal import Decimal
    import pandas as pd
    from data_agent.agent.publication.contracts import encode
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.slice3_publication import _joint_http_answer
    from tests.support.rendered_text import visible_text

    question="计算当前留存人数示例"
    frame=pd.DataFrame({"population":[22400],"rate":[float(rate)]})
    exact=Decimal(22400)*Decimal(rate)
    assert round(exact)==expected_rounded
    rate_fact=f"总体为22400人，留存率为{rate}。"
    display=wrong_display if incorrect else f"{expected_rounded}人"
    statement=f"按整数显示，约为{display}。"
    args={"code":"df=get_dataset('population')\nvalue=float(df['population'].iloc[0])*float(df['rate'].iloc[0])\nresult={'summary':{'rounded_count':round(value),'raw_product':value}}\nresult",
          "inputs":["population"],"outputs":[{"key":"summary","kind":"table"}]}

    class Author(_NativeProductModel):
        def review_live(self,view):
            response=super().review_live(view)
            votes=json.loads(response.text)
            open_parts={part['text']:slot for slot,part in view['parts'].items() if part['kind']=='text'}
            assert {rate_fact,statement}==set(open_parts)
            if incorrect:
                votes['decisions'][open_parts[statement]]={'disposition':'gap','reason':'候选人数与原乘积的整数舍入不符。'}
            response.text=encode(votes)
            return response

    author=Author(question,'population','run_python',args,[],terminal_content=[{'text':rate_fact},{'text':statement}],
                  product_filters=[{'kind':'claim','tool':'run_python'}],expected_result_available=not incorrect)
    source_result={'summary':{'rounded_count':expected_rounded,'raw_product':22400*float(rate)}}
    author.review_execution_data.add(encode(source_result))
    sdk=[]
    active,answer=_joint_http_answer(engine,tmp_path,author,['population'],[frame],'ac_count',sdk_requests=sdk)
    receipts=[r for r in active.context.analysis_state.tool_receipts if r['tool_name']=='run_python']
    receipt,=receipts
    claim,=[c for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='run_python'
            and any(b['receipt_id']==receipt['id'] for b in c['basis_refs'])]
    value=claim['value']
    assert value['rounded_count']==expected_rounded
    assert abs(Decimal(str(value['raw_product']))-exact)<Decimal('0.000000001')
    assert encode(source_result) in visible_text(answer['body'])
    assert rate_fact in answer['body'] and wrong_display not in answer['body']
    assert (statement in answer['body']) is (not incorrect)
    assert all((r['status']=='answered') is (not incorrect) for r in answer['requirement_outcomes'])
    assert len(author.audit_requests)==1 and sum(r['purpose']=='publication_review' for r in sdk)==1
