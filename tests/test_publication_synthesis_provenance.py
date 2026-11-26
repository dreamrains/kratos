from tests.support.publication_inputs import persist_original_data
"""Source provenance, bounded language, and unsupported descriptions of original data."""
from tests.support.component_drafts import component_snapshot

import pytest

from tests.support.synthesis_publication import (
    _calendar_comparison,
    _open_answer,
    _period_percent_run,
    _python_result,
)
from tests.test_trusted_publication_runtime import request as _v2_request
from tests.test_trusted_publication_semantics import engine, execute as _v2_execute


def test_constant_sample_does_not_license_data_origin_or_population_claims(engine):
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    for text,disposition in [('amount 全等于 10，极可能是脱敏/占位/示意数据，真实业务波动为零。', 'reject'), ('amount 全等于 10；需确认该文件是否为占位或样例数据。', 'accept')]:
        runs=_table_number(host,text,'10',['amount'])
        answer,calls=_open_answer(host,text,disposition,runs=runs)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


def test_program_literal_citation_never_grants_method_or_unknown_percentage(engine):
    from data_agent.agent.publication.answer_references import build_reference_catalog,compile_runs
    from data_agent.agent.publication.contracts import ContractError
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    text='amount 原程序输出为10；方法仍未独立验证。'
    runs=_table_number(host,text,'10',['amount'])
    answer,_=_open_answer(host,text,'accept',runs=runs)
    assert text in answer['body'] and answer['requirement_outcomes'][0]['status']=='partial'
    assert all(c['target']['completion_gap'] for c in answer['source_snapshot']['claims'])
    catalog=build_reference_catalog(host.as_dict()['claims'])
    from tests.support.primary_text import exact_ref
    cid=host.as_dict()['claims'][0]['id']
    ref=exact_ref(catalog,cid,['amount'])
    with pytest.raises(ContractError) as failure:
        compile_runs([{'ref':ref,'display':{'style':'percent','decimals':0}}],catalog)
    assert failure.value.code=='answer_reference_unit'


def test_plain_language_non_ledger_inference_is_rejected(engine):
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    for text,disposition in [('每笔 amount 都是 10。这大概率是份占位/样例数据，不是真账本。', 'reject')]:
        answer,calls=_open_answer(host,text,disposition)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


def test_unqualified_human_rule_and_constructed_sample_claims_are_rejected(engine):
    loop,_=_calendar_comparison(engine,('2026-01-01','2026-01-06','2026-01-07','2026-01-12'))
    host=component_snapshot(loop)
    for text,disposition in [('样本极小（12 行）且为人为规则数据。', 'reject'), ('各来源均上涨 10%，呈现出构造样例特征，更可能是数据本身为样例。', 'reject'), ('各来源均上涨 10%；需确认该文件是否为构造样例。', 'accept')]:
        runs=_period_percent_run(host,text) if '10%' in text else None
        answer,calls=_open_answer(host,text,disposition,runs=runs)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


@pytest.mark.parametrize('text', [
    '该数据是测试数据。',
    '该样本由机器生成。',
    '这是合成数据。',
    '这个文件是人工构造的。',
    '这些记录并非真实账本。',
    '该文件是单一取值的样例数据。',
    '数据来源分类：占位数据。',
    '当前交付的这份文件属于测试数据。',
])
def test_fixed_provenance_rejection_preserves_eight_original_inputs_and_host_facts(text, engine):
    # The eight distinct original inputs remain. A supplied reject tests the
    # host's local disposition only, not natural provenance classification.
    loop, _ = _python_result(engine, {'amount': 10, 'rows': 7})
    host = component_snapshot(loop)
    answer, calls = _open_answer(host, text, 'reject')
    assert len(calls) == 1 and calls[0]['parts'][0]['text'] == text
    assert text not in answer['body']
    assert answer['source_snapshot']['claims'] == host.as_dict()['claims']


@pytest.mark.parametrize("text", [
    "需确认该数据是否为测试数据。",
    "尚不清楚该样本是否由机器生成。",
    "无法判断这些记录是否来自真实账本。",
    "分析文件: M01-sales.csv",
])
def test_bounded_provenance_language_and_source_labels_publish(text,engine):
    loop,_=_python_result(engine,{'amount':10,'rows':7},dataset='M01-sales.csv' if text=='分析文件: M01-sales.csv' else 'original')
    host=component_snapshot(loop)
    runs=None
    if text=='分析文件: M01-sales.csv':
        from data_agent.agent.publication.answer_references import build_reference_catalog
        catalog=build_reference_catalog(host.as_dict()['claims'])
        ref,=[key for key,row in catalog.items() if row['kind']=='identifier' and row['text']=='M01-sales.csv']
        runs=[{'text':'分析文件: '},{'ref':ref}]
    answer,calls=_open_answer(host,text,'accept',runs=runs)
    assert len(calls)==1 and calls[0]['parts'][0]['text']==text
    assert (text in answer['body'])==('accept'=='accept')
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']


def test_structured_provenance_fact_licenses_the_matching_assertion_only(engine):
    loop,_=_python_result(engine,{'metadata':{'provenance':'synthetic'}})
    host=component_snapshot(loop)
    assert host.as_dict()['claims'][0]['value']['metadata']['provenance']=='synthetic'
    for text,disposition in [('这是合成数据。','accept'),('该样本由机器生成。','reject')]:
        answer,calls=_open_answer(host,text,disposition)
        assert (text in answer['body'])==(disposition=='accept')
        assert calls[0]['claims'][0]['value']=={'metadata':{'provenance':'synthetic'}}


def test_provenance_question_is_not_misread_as_an_asserted_origin(engine):
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    for text,disposition in [('请确认该文件是完整、抽样还是测试数据？', 'accept')]:
        answer,calls=_open_answer(host,text,disposition)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


def test_ordinary_sample_size_language_is_not_a_provenance_classification(engine):
    import pandas as pd
    loop,_=engine
    persist_original_data(loop,'observations',pd.DataFrame({'amount':[10]*7}))
    _v2_request(loop,'说明当前七条观测的样本量与不确定性。',{'kind':'measurement',
        'scope':{'datasets':['observations'],'quantity':'rows'}},purposes=['interpretation'])
    _,receipt=_v2_execute(loop,'describe_dataset',{'name':'observations','record_count':True})
    assert receipt['shape']['rows']==7
    host=component_snapshot(loop)
    for text,disposition in [('The observed sample size is 7, so uncertainty remains high.', 'accept')]:
        from data_agent.agent.publication.answer_references import build_reference_catalog
        from tests.support.primary_text import exact_ref,replace_spans
        claim,=[c for c in host.as_dict()['claims'] if c['target'].get('statistic')=='rows']
        assert claim['value']==7
        ref=exact_ref(build_reference_catalog(host.as_dict()['claims']),claim['id'],[])
        start=text.index('7')
        answer,calls=_open_answer(host,text,disposition,runs=replace_spans(text,[(start,start+1,{'ref':ref})]))
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


@pytest.mark.parametrize("text,disposition", [
    ("下面用一个样例说明计算过程。",'accept'),
    ("附上演示数据的加载代码。",'accept'),
    ("这不是占位数据，是真实流水。",'reject'),
    ("请问这是不是测试数据？",'accept'),
    ("这是否为真实流水尚未证实；文件字节与计算身份可核不等于真实业务来源已证实。",'accept'),
])
def test_non_assertive_or_negated_provenance_mentions_publish(text,disposition,engine):
    loop,_=_python_result(engine,{'amount':10,'rows':7})
    host=component_snapshot(loop)
    # Concrete counterevidence to the original false-positive classification:
    # the true program returned only two numbers, with no provenance assertion.
    assert [c['value'] for c in host.as_dict()['claims']]==[{'amount':10,'rows':7}]
    answer,calls=_open_answer(host,text,disposition)
    assert len(calls)==1 and calls[0]['parts'][0]['text']==text
    assert (text in answer['body'])==(disposition=='accept')
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']


def _table_number(host,text,literal,path):
    """Name the original Python output field before checking its display."""
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.primary_text import exact_ref,replace_spans
    claim,=[c for c in host.as_dict()['claims'] if any(
        b['result_path']==['result_data','published'] for b in c['basis_refs'])]
    ref=exact_ref(build_reference_catalog(host.as_dict()['claims']),claim['id'],path)
    assert text.count(literal)==1
    start=text.index(literal)
    return replace_spans(text,[(start,start+len(literal),{'ref':ref})])
