"""REC original advice reaches the one AA, workbench, cold read and exports.

Finite authors test the current transport and host ownership. They do not
establish natural-model recommendation quality or browser acceptance.
"""
from copy import deepcopy
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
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
            expected_result_available=complete,authorization_permissions=('load_data','compare_periods','tool_search'))
        self.rejected=set(rejected)

    def review_live(self,view):
        response=super().review_live(view)
        payload=json.loads(response.text)
        for slot,part in view['parts'].items():
            if part['kind']=='text' and part['text'] in self.rejected:
                payload['decisions'][slot]={'disposition':'gap','reason':'原问要求的条件、窗口或证据强度未保持。'}
        response.text=json.dumps(payload,ensure_ascii=False)
        return response


def _normal(engine,tmp_path,original,parts,**kwargs):
    original=original+WINDOWS
    author=AdviceAuthor(original,parts,**kwargs)
    loop,answer=_joint_http_answer(engine,tmp_path,author,['sales'],[_frame()],
        'rec_'+tmp_path.name.replace('.','_'),sdk_requests=[])
    assert len(author.authorization_requests)==len(author.audit_requests)==1
    assert author.calls.count('load_data')==author.calls.count('compare_periods')==1
    assert not any(n in author.calls for n in ('start_analysis','propose_hypotheses','record_evidence_record'))
    return loop,answer,author


def _guidance(loop):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.workbench_view import build_workbench_view
    with use_agent_context(loop.context):view=build_workbench_view(loop.context.analysis_state)
    return view,view['reviewed_guidance']


def _same_original(loop,answer,texts):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.history import load_session
    from data_agent.config import get_config
    cfg=get_config();sid=loop.session_id
    message=next(m for m in load_session(sid)['messages'] if m.get('answer_id')==answer['answer_id'])
    ref=message['answer_ref'];path=cfg.sessions_resolved/sid/ref['path'];original=path.read_bytes()
    warm,rows=_guidance(loop)
    from data_agent.agent.trust_view import build_trust_view
    with use_agent_context(loop.context):assert build_trust_view(loop.context.analysis_state)['status']=='ready'
    assert {r['text'] for r in rows}==set(texts)
    assert all(r['answer_id']==answer['answer_id'] and answer['body'][r['start']:r['end']]==r['text'] for r in rows)
    # A cold display reads the exact accepted fragments without a model or
    # replaying a suggested analysis. Its currentness uses the same sources.
    restored=load_analysis_state(sid)
    with use_agent_context(None):cold=build_workbench_view(restored)
    assert cold['reviewed_guidance']==rows
    for fmt in ('md','html'):
        with use_agent_context(loop.context):export=export_assistant_reply(sid,answer['body'],fmt,reply_id=message['reply_id'])
        assert export['status']=='exported',export
        rendered=(cfg.sessions_resolved/sid/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
        assert all(text in rendered for text in texts)
    assert read_answer(sid,ref)==answer and path.read_bytes()==original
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


def test_recommending_an_action_never_authorizes_its_program_execution(engine,tmp_path,monkeypatch):
    import data_agent.tools.sandbox as sandbox
    entered=[]
    def forbidden(*args,**kwargs):entered.append(True);raise AssertionError('Suggested action was not authorized')
    monkeypatch.setattr(sandbox,'_execute_isolated',forbidden)
    original='加载附件并命名为sales；只比较两个原窗口的amount并给条件建议，不执行额外Python或试验。'+RULE
    loop,answer,author=_normal(engine,tmp_path,original,[PROFIT,ACTION],prohibited=True)
    assert 'run_python' in author.calls and not entered
    assert not any(r['tool_name']=='run_python' for r in loop.context.analysis_state.tool_receipts)
    assert any(m.get('tool_issue',{}).get('code')=='execution_not_authorized' for m in loop.messages)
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


@pytest.mark.parametrize('mixed', [False, True])
def test_source_free_consultation_delivers_specific_steps_and_the_same_reviewed_guidance(engine, mixed):
    from tests.support.publication_runtime import native_http_turn
    from tests.test_n2_multiturn_context import fixed_client
    loop,_=engine
    original='如何评估一个新渠道是否带来净收益提升？请给步骤、所需字段、粒度、窗口、方法前提与限制；我尚未给数据，请先交付方案。'
    if mixed:
        from tests.test_native_business_contracts import seed
        seed(loop)
        original += '另外，请实际计算当前orders表的记录数，不用该记录数推断渠道收益。'
    explanation='先约定净收益口径并核收入、退款、成本和税费，再对齐渠道进入前后的可比窗口，检查缺失与订单去重；描述差异只能用于定位，不能直接解释为渠道带来的因果收益。'
    guidance='下一步准备按订单和日期粒度的渠道、收入、退款、获客成本与税费，并保留渠道上线时间、可比对照组及重复历史窗口；先分组对账，再检验上线前走势。具备可信对照且前提成立时才考虑差中差；有随机分配时优先评估随机试验。当前待补数，尚未运行，不保证收益。'
    author=_NativeProductModel(explanation,'orders' if mixed else None,
        'describe_dataset' if mixed else None, {'name':'orders','record_count':True,'sum_columns':[]} if mixed else None,
        [],review_original=original,
        terminal_content=[{'purpose':'knowledge','text':explanation},{'purpose':'conditional_action','text':guidance}],
        product_filters=[{'kind':'claim','tool':'describe_dataset','statistic':'rows'}] if mixed else [],
        expected_result_available=True,authorization_permissions=('describe_dataset',) if mixed else 'none')
    sdk=[]
    result=native_http_turn(fixed_client(author,sdk),loop.session_id if mixed else loop.session_id+'_consultation',original)
    answer=result['answer'];active=result['loop']
    assert answer and explanation in answer['body'] and guidance in answer['body']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert len(author.authorization_requests)==int(mixed) and len(author.audit_requests)==1
    assert [call['purpose'] for call in sdk].count('execution_authorization')==int(mixed)
    assert [call['purpose'] for call in sdk].count('publication_review')==1
    assert not any(name in author.calls for name in ('start_analysis','propose_hypotheses','ask_user_question'))
    assert [receipt['tool_name'] for receipt in active.context.analysis_state.tool_receipts]==(['describe_dataset'] if mixed else [])
    if mixed:
        from tests.support.publication_runtime import published_refs
        rows=[claim for claim in answer['source_snapshot']['claims'] if claim['id'] in published_refs(answer,'claim')]
        assert len(rows)==1 and rows[0]['value']==12 and rows[0]['target']['statistic']=='rows'
    else:
        assert not author.calls and not answer['source_snapshot']['data_identities']
        assert [call['purpose'] for call in sdk]==['main','publication_review']
    _same_original(active,answer,[guidance])
