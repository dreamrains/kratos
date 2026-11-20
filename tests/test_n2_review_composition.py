"""Independent fixed verdicts exercise review contracts, not model detection."""
from copy import deepcopy
import pytest

from tests.test_single_review_v8 import request
from tests.support.audit_return import bind, review_parts
from data_agent.agent.publication.live_review import scoped_request, review_view, INSTRUCTIONS


def source():
    q=request('比较之前应核对分组和观察口径。',curve=False,root=True)
    q['answer_context']={'nodes':[]}
    return scoped_request(q)


def test_excluded_draft_diagnostics_never_enter_the_dispatched_review_view():
    q=source();before=review_view(q)
    q['parts'][1]['submission_issues']=[{'code':'foreign','reason':'已剔除的可选段。'}]
    assert review_view(scoped_request(q))==before


def verdict(q, reason='完整原问的字段、方法和边界均在本轮实际正文中。'):
    return {'command':'submit_review','decisions':{
        slot:{'disposition':'accept','reason':reason} for slot in review_view(q)['parts']}}


@pytest.mark.parametrize('length',[501,1500,6000])
def test_full_legal_reason_survives_wire_and_admission_without_truncation(length):
    q=source(); reason='原问核对依据。'*(length//7+1);raw=verdict(q,reason)
    out,status=review_parts(q,lambda actual:bind(actual,raw))
    assert status=='reviewed' and out['root']['disposition']=='accept'
    assert out['root']['reason']==reason and len(out['root']['reason'])>500
    for p in review_view(q)['parts'].values():
        assert p['return_contract']['accept']['required']==(['disposition','reason'] if p['kind']=='request' else ['disposition'])


@pytest.mark.parametrize('fault',['missing','wrong_slot','illegal_fix','identity','over_capacity'])
def test_long_reason_never_repairs_missing_vote_slot_correction_or_identity(fault):
    q=source(); raw=verdict(q,'理由。'*300)
    if fault=='missing':raw['decisions'].pop('part_1')
    if fault=='wrong_slot':raw['decisions']['foreign']=raw['decisions'].pop('part_1')
    if fault=='illegal_fix':raw['decisions']['part_0']={'disposition':'fix','fixed_text':'结果为999。','reason':'理由。'*300}
    if fault=='over_capacity':raw['decisions']['part_0']['reason']='大'*64000
    def author(actual):
        response=bind(actual,raw)
        if fault=='identity':return type(response)('foreign',response.arguments)
        return response
    out,status=review_parts(q,author)
    assert status!='reviewed' and out['root']['disposition']!='accept'


@pytest.mark.parametrize('bad,good',[
    ('合计、均值和标准差完全一致。','合计、均值和标准差是不同统计量，不能称完全一致。'),
    ('任一窗口指标改善就增加预算。','净贡献与成本每单两项同时满足原条件才考虑受控试验，否则暂停增加预算。'),
    ('样本内拟合优度证明未来留存预测有效。','样本内拟合不证明外推有效，未来真实留存仍未知。')])
def test_relationship_and_condition_counterexamples_reach_one_narrow_review(bad,good):
    # This authored rejection is an independent counterexample of the semantic
    # responsibility. It is not evidence that a natural reviewer detects it.
    q=source();q['parts'][0]['text']=bad;q=scoped_request(q)
    assert '整句关系' in INSTRUCTIONS and 'AND' in INSTRUCTIONS and '宿主证明事实并固定实际产品' in INSTRUCTIONS
    raw=verdict(q);raw['decisions']['part_0']={'disposition':'fix','fixed_text':good,'reason':'纠正原关系或条件，不改变产品或来源。'}
    out,status=review_parts(q,lambda actual:bind(actual,raw))
    assert status=='reviewed' and out['p']['correction']['text']==good
    assert out['root']['disposition']=='accept'
    rejected=deepcopy(raw);rejected['decisions']['part_0']={'disposition':'gap'}
    out,_=review_parts(q,lambda actual:bind(actual,rejected))
    assert out['root']['disposition']!='accept'
