from tests.support.audit_return import submitted_text_part
"""Exact numeric claims, missing units or costs, and original arithmetic."""
from tests.support.component_drafts import component_snapshot

import pytest

from tests.support.synthesis_publication import _claim_override, _open_answer, _python_result
from tests.test_trusted_publication_semantics import engine


def test_explicit_arithmetic_mismatch_is_rejected_but_correct_rounding_passes(engine):
    from decimal import Decimal
    loop,_=_python_result(engine,{'users':22400,'rate':.051},code="df=get_dataset('original'); result={'users':int(df['users'].iloc[0]),'rate':float(df['rate'].iloc[0]),'product':float(df['users'].iloc[0]*df['rate'].iloc[0])}")
    actual=component_snapshot(loop)
    assert actual.as_dict()['claims'][0]['value']['product']==pytest.approx(1142.4)
    bad=_claim_override(loop,actual,value=11400)
    assert bad.code=='typed_terminal_schema' and actual.as_dict()['claims'][0]['value']['product']==pytest.approx(1142.4)
    assert Decimal(22400)*Decimal('.051')==Decimal('1142.4')
    # Git fc9ae7a used publication_scope=[]: this was a pure arithmetic
    # validator, not authority for observed people or an unverified data scale.
    host=_arithmetic_consultation()
    wrong='日新增22400人，D7留存5.1%，约为1.14万人。'
    answer,_=_open_answer(host,wrong,'reject',expect_error='unbound_text_quantity');assert wrong not in answer['body']
    original,text,runs=_original_arithmetic_example()
    answer,calls=_open_answer(host,text,'accept',runs=runs)
    assert original in answer['body'] and calls[0]['claims']==[]
    assert answer['source_snapshot']['claims']==[] and answer['requirement_outcomes'][0]['status']=='answered'


@pytest.mark.parametrize('mean',[10.,0.])
def test_nonzero_mean_cannot_be_described_as_zero_cv_denominator(engine,mean):
    loop,_=_python_result(engine,{'amount':mean},code="df=get_dataset('original'); mean=float(df['amount'].mean()); std=float(df['amount'].std(ddof=0)); result={'mean':mean,'std':std,'cv':None if mean==0 else std/mean}")
    host=component_snapshot(loop);value=next(c['value'] for c in host.as_dict()['claims'] if c['basis_refs'][0]['result_path']==['result_data','published'])
    assert value=={'mean':mean,'std':0.,'cv':None if mean==0 else 0.}
    wrong='amount 描述统计：mean=10.0、std=0.0、min=10，变差系数 CV 无定义（分母为 0）。'
    correct='amount 描述统计：mean=0.0、std=0.0，变差系数 CV 无定义（分母为 0）。' if mean==0 else 'amount 描述统计：mean=10.0、std=0.0，变差系数 CV=0。'
    # Select the denominator/CV position directly, avoiding the digits
    # inside an earlier decimal or the same-valued neighboring field.
    from tests.support.primary_text import exact_ref,replace_spans
    from data_agent.agent.publication.answer_references import build_reference_catalog
    cid=host.as_dict()['claims'][0]['id'];catalog=build_reference_catalog(host.as_dict()['claims'])
    replacements=[]
    for label,field in [('mean=','mean'),('std=','std')]:
        start=correct.index(label)+len(label);end=correct.index('、' if field=='mean' else '，',start)
        replacements.append((start,end,{'ref':exact_ref(catalog,cid,[field]),'display':{'style':'raw','decimals':1}}))
    start=correct.rindex('0')
    replacements.append((start,start+1,{'ref':exact_ref(catalog,cid,['mean' if mean==0 else 'cv']),
        'display':{'style':'raw','decimals':0}}))
    answer,calls=_open_answer(host,correct,'accept',runs=replace_spans(correct,replacements));assert correct in answer['body']
    if mean:
        answer,calls=_open_answer(host,wrong,'reject',expect_error='unbound_text_quantity');assert wrong not in answer['body']
    assert next(c['value'] for c in calls[0]['claims'] if isinstance(c['value'],dict))==value


def test_missing_cost_cannot_be_rewritten_as_zero_by_pronoun(engine):
    loop,_=_python_result(engine,{'channel_cost':0,'coupon_cost':None})
    host=component_snapshot(loop)
    for text,disposition in [('渠道成本字段未提供，因此净收益无法计算。口径决定怎么减，数据决定减多少，后者当前为零。', 'reject'), ('渠道成本由账本计算为零；代金券成本字段未提供，因此净收益无法计算。', 'accept')]:
        answer,calls=_open_answer(host,text,disposition)
        assert len(calls)==1 and submitted_text_part(calls[0])['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==host.as_dict()['claims']


def test_arithmetic_ignores_date_prefix_and_an_explicitly_corrected_quote(engine):
    loop,_=_python_result(engine,{'users':22400,'rate':.051},code="df=get_dataset('original'); result={'users':22400,'rate':.051,'product':float(df['users'].iloc[0]*df['rate'].iloc[0])}")
    assert component_snapshot(loop).as_dict()['claims'][0]['value']['product']==pytest.approx(1142.4)
    # Preserve both original pure-arithmetic strings; actual mixed-data CP26
    # separately retains its real code/source/table/normal HTTP obligations.
    host=_arithmetic_consultation()
    for options in [dict(dated=True),dict(correction=True)]:
        original,text,runs=_original_arithmetic_example(**options)
        answer,calls=_open_answer(host,text,'accept',runs=runs)
        assert original in answer['body'] and calls[0]['claims']==[]
        assert answer['source_snapshot']['claims']==[] and answer['requirement_outcomes'][0]['status']=='answered'


def test_unconfirmed_amount_unit_rejects_currency_rewrite_but_allows_explicit_unknown(engine):
    loop,_=_python_result(engine,{'amount':120,'orders':12})
    host=component_snapshot(loop)
    assert all(c['unit'] is None for c in host.as_dict()['claims'])
    for text,decision in [('每单都是10块钱，12单合计120块。','reject'),('amount 合计为120，金额单位未知，不能写成120元。','accept'),('金额单位未知，但每单10元。','reject'),('合计120元（金额单位未知）。','reject')]:
        runs=_table_fields(host,text,[('120',['amount'],0,0),('120',['amount'],0,1)]) if decision=='accept' else None
        answer,calls=_open_answer(host,text,decision,runs=runs,expect_error=None if decision=='accept' else 'unbound_text_quantity')
        assert (text in answer['body'])==(decision=='accept')
    assert _claim_override(loop,host,unit='CNY').code=='typed_terminal_schema'


def _table_fields(host,text,declarations):
    """Bind explicitly named original fields at explicit authored occurrences."""
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.primary_text import exact_ref,replace_spans
    claim,=[c for c in host.as_dict()['claims'] if any(b['result_path']==['result_data','published'] for b in c['basis_refs'])]
    catalog=build_reference_catalog(host.as_dict()['claims']);replacements=[]
    for literal,path,decimals,occurrence in declarations:
        starts=[];cursor=0
        while (start:=text.find(literal,cursor))>=0:starts.append(start);cursor=start+len(literal)
        start=starts[occurrence]
        replacements.append((start,start+len(literal),{'ref':exact_ref(catalog,claim['id'],path),
            'display':{'style':'raw','decimals':decimals}}))
    return replace_spans(text,replacements)


def _arithmetic_consultation():
    from tests.test_trusted_publication_pipeline import snapshot,requirement
    req=requirement(purposes=['interpretation'])
    req.update(text='解释给定数字的乘法与舍入。',source_request='解释给定数字的乘法与舍入；这里只做数学说明，不核定实际人群或来源。')
    return snapshot(requirements=[req],mode='consultation',data_identities={})


def _original_arithmetic_example(*,dated=False,correction=False):
    from data_agent.agent.publication.answer_references import compile_runs
    prefix='演算示例：'
    constants={'population':22400,'rate':.051,'day':7,'year':2026}
    if correction:
        body=[{'text':'“'},{'denied_quote':'22400人乘5.1%约为1.14万人','denial':'这个说法错误'},
            {'text':'”这个说法错误，正确约为'}]
        old='“22400人乘5.1%约为1.14万人”这个说法错误，正确约为1142人。'
    else:
        body=([{'constant':'year'},{'text':'年新增'}] if dated else [{'text':'日新增'}])+[
            {'constant':'population'},{'text':'人，D'},{'constant':'day'},{'text':'留存'},
            {'constant':'rate','display':{'style':'percent','decimals':1}},{'text':'，约为'}]
        old=('2026年新增' if dated else '日新增')+'22400人，D7留存5.1%，约为1142人。'
    body += [{'calculation':{'op':'product','inputs':['population','rate']},'display':{'style':'raw','decimals':0}}, {'text':'人。'}]
    runs=[{'example':{'label':prefix,'constants':constants,'runs':[{'text':prefix}]+body}}]
    text=compile_runs(runs,{})['text']
    assert text==prefix+old
    return old,text,runs
