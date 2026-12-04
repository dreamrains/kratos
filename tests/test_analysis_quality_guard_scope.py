from __future__ import annotations

from data_agent.session.history import committed_answer_refs

import json

import pytest

from tests.support.publication_runtime import declare_review_original
from tests.support.publication_runtime import is_publication_review

from tests.test_trusted_publication_semantics import engine


def test_current_hypothesis_view_excludes_prior_business_ids(engine):
    import pandas as pd
    from tests.support.hypothesis_cases import amount_candidates,publish_original_candidate
    loop,_=engine
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[100.,105.,110.]})
    previous=publish_original_candidate(loop,frame,original='旧业务：检验旧版本解释。',
        candidates=amount_candidates(statement='旧版本解释'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'})
    original_source=loop.context.workspace._publication_data_identity('sales')
    current=publish_original_candidate(loop,None,original='独立新业务：检验销售额发生变化，不承接旧版本解释。',
        candidates=amount_candidates(statement='销售额发生变化'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'})
    assert loop.context.workspace._publication_data_identity('sales')==original_source
    pd.testing.assert_frame_equal(loop.context.workspace.get('sales'),frame)
    old={h['id'] for h in previous['hypothesis_set']['hypotheses']}
    now={h['id'] for h in current['hypothesis_set']['hypotheses']}
    supplied={h['hypothesis_id'] for h in current['snapshot'].as_dict()['hypotheses']}
    assert now<=supplied and not old.intersection(supplied)
    assert '销售额发生变化' in current['answer']['body']
    assert previous['answer']['body']!=current['answer']['body']


def test_current_measurement_identity_and_proposed_mismatch_remain_separate(engine):
    import pandas as pd
    from tests.support.hypothesis_cases import amount_candidates,publish_original_candidate
    loop,_=engine
    note={'measurements':[{'metric':'trend_slope','delta':0}],
        'competing_hypotheses':[{'candidate_index':0,'metric':'amount','observed':'flat','relation':'refutes'}]}
    actual=publish_original_candidate(loop,pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[100.,105.,110.]}),
        original='核销售额发生变化；趋势斜率注解不能替代amount的实际测量身份。',
        candidates=amount_candidates(statement='销售额发生变化'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'},note=note)
    assert actual['result']['trend']['slope']==5
    assert actual['annotation']['measurements']==[{'metric':'trend_slope','delta':0}]
    candidate=actual['snapshot'].as_dict()['hypotheses'][0]
    assert candidate['text']=='销售额发生变化' and candidate['decision_rule']['metrics']==['amount']
    assert any(r['measurements']==note['measurements'] for r in candidate['evidence_records'])
    assert candidate['claim_refs']
    trace=next(t for t in actual['answer']['render_trace'] if t['kind']=='hypothesis' and t['ref']==candidate['hypothesis_id'])
    assert trace['relation']=='unresolved' and trace['semantic_reviewed']

@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('case', ['repeat', 'recover', 'empty'])
def test_unexecuted_tool_markup_is_withheld_and_the_next_original_can_recover(engine, streaming, case):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    from tests.support.publication_runtime import _NativeProductModel

    loop, _ = engine
    recover = case == 'recover'
    original = '说明分析方法' if recover else '解释分析方法，不执行新计算。'
    good = '先明确分析目标和可观察变量。'
    marker = '<｜｜DSML｜｜tool_calls><｜｜DSML｜｜invoke name="run_python">' if recover else '<｜｜DSML｜｜tool_calls>'

    class Author(_NativeProductModel):
        def chat(self, messages, system='', **kwargs):
            if is_publication_review(system):
                request = json.loads(messages[-1]['content'])
                self.audit_requests.append(request)
                valid = good in request['rendered_candidate'] and marker not in request['rendered_candidate']
                decisions = {key: {'disposition': 'accept' if valid else 'gap',
                    'reason': '已给出分析方法。' if valid else '只有未执行的工具调用标记，缺少方法说明。'}
                    for key in request['parts']}
                return Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
            assert '</accepted_answer_contract>\n' in system
            self.attempts += 1
            return Response(text=self.output)

    author = Author('', None, None, None, [])
    author.attempts = 0
    loop.client = loop.auxiliary_llm_client = author
    receipts = list(loop.context.analysis_state.tool_receipts)
    previous = []
    outputs = [''] if case == 'empty' else [marker, good if recover else marker]
    for number, output in enumerate(outputs, 1):
        author.output = output
        declare_review_original(loop, original=original)
        if streaming:
            events = list(loop.stream_turn(original))
            body = ''.join(e['text'] for e in events if e['type'] == 'text_delta')
            assert not any(e['type'] == 'tool_result' for e in events)
        else:
            body = loop.run_turn_structured(original).content
        assert author.attempts == number and len(author.audit_requests) == number
        review = author.audit_requests[-1]
        if case == 'empty':
            assert review['current_candidate'] == {'products': [], 'segments': []}
        else:
            assert output in review['rendered_candidate']
        assert original in [p['text'] for p in review['parts'].values() if p['kind'] == 'request']
        assert 'DSML' not in body
        assert loop.context.analysis_state.tool_receipts == receipts
        refs = committed_answer_refs(loop.session_id)
        assert len(refs) == number
        answer = read_answer(loop.session_id, refs[-1])
        assert answer['body'] == body and not answer['source_snapshot']['claims']
        outcomes = [row['status'] for row in answer['requirement_outcomes']]
        if output == good:
            assert good in body and 'answered' in outcomes
        else:
            assert good not in body and 'answered' not in outcomes
        assert [read_answer(loop.session_id, ref) for ref in refs[:-1]] == previous
        previous.append(answer)
