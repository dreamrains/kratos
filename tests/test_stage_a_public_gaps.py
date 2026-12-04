"""Stage A public gaps: a review reason or a withheld sentence never becomes public text."""
import json
import re
from hashlib import sha256
from pathlib import Path

import pytest

from data_agent.session.public_messages import read_accepted_reply
from tests.test_shared_contract_normal_chains import engine  # noqa: F401
from tests.support import turn_script as ts

WITHHELD = '渠道导致下降'
MISSING = '渠道归因仍缺可对照的分渠道数据。'
INDEPENDENT = '还需要额外记录才能完成比较。'
DIAGNOSTIC = '内部记录 CI-410'


@pytest.mark.parametrize('echo,sid', [
    ('渠道导致下降', 'stage_a_public_gap_verbatim'), ('渠道，导致下降', 'stage_a_public_gap_punctuation'),
    ('下降是渠道造成的', 'stage_a_public_gap_paraphrase')], ids=['verbatim', 'punctuation', 'paraphrase'])
def test_a_withheld_sentence_cannot_return_through_a_review_reason(engine, monkeypatch, tmp_path, echo, sid):
    source = tmp_path / 'sales.csv'
    source.write_text('amount\n10\n20\n', encoding='utf-8')

    def decide(part, view):
        if part['kind'] == 'request':
            # A reviewer reason quoting the withheld sentence, its punctuation variant or its paraphrase.
            return {'disposition': 'gap', 'reason': DIAGNOSTIC + '。' + MISSING + echo + '。'}
        if WITHHELD in part.get('text', ''):
            return {'disposition': 'gap', 'reason': '缺少因果证据。'}
        return {'disposition': 'accept'}

    script = ts.Script([ts.Draft('\n\n'.join((INDEPENDENT, MISSING, WITHHELD))), ts.Review(decide)])
    turn = ts.run(script, sid, '下降是由什么造成的？', source, monkeypatch=monkeypatch)
    assert len(script.reviews) == 1 and turn.status == 'completed' and turn.end['answer_id']
    body = turn.body
    saved, = turn.saved
    assert saved['content'] == body and saved['reply_id'] == turn.end['reply_id']
    # The reviewer's own acceptable gap text is public; the withheld sentence is not, in any form.
    assert MISSING.rstrip('。') in body and INDEPENDENT in body
    visible = turn.public_text()
    assert all(text not in visible for text in (WITHHELD, echo, DIAGNOSTIC))
    formal = read_accepted_reply(saved, turn.sid)
    reason, = [row['reason'] for row in formal['render_trace'] if row['kind'] == 'request']
    assert DIAGNOSTIC in reason and echo in reason


CARD = 'sessions/e0175d7bba5c'
CARD_FILE = Path('reference/test_doc/省钱卡订单.xlsx')


def card_rebind(script, request, call_id, arguments):
    if str(arguments.get('source', '')).startswith('upload:'):
        return {**arguments, 'source': script.ticket}
    if str(arguments.get('path', '')).startswith('tool_outputs/'):
        describe, = [message for message in request['messages'] if message.get('role') == 'tool'
                     and message.get('tool_call_id') == 'call_24e858f536be4cd7aebcd835']
        path, = re.findall(r'tool_outputs/result-[\w-]+_detail\.json', describe['content'])
        return {**arguments, 'path': path}
    return None


@pytest.mark.parametrize('echo_rejected,full_candidate', [(False, False), (True, False), (False, True)])
def test_savings_card_bad_references_keep_their_context_and_private_ids_stay_internal(
        engine, monkeypatch, echo_rejected, full_candidate):
    """Originals of session e0175d7bba5c exist only in the workspace that recorded them."""
    if not CARD_FILE.is_file() or not Path(CARD).is_dir():
        pytest.skip('local-workspace originals of the savings-card session are not in this checkout')
    from tests.support.stage_a_replays import archived_author
    conversation = json.loads(ts.local_original(CARD + '/conversation.json'))
    archive = json.loads(ts.local_original(CARD + '/analyses/answer_f3a34ab84955f996a5d3fa4a.json'))
    rejected = json.loads(ts.local_original(CARD + '/publication_rejected/candidate_19207847b4553df40e5db778.json'))
    dropped = {row['part_id']: row['submitted_part']['text'] for row in rejected['reasons']
               if row.get('code') == 'value_reference_unknown'}
    assert set(dropped) == {'content:5', 'content:11', 'content:14'}
    limit = '这只是描述性算术对比，不能证明任何活动或渠道的因果效果。'
    assert limit in dropped['content:11'] and limit not in archive['body']
    original_user, prefix = conversation[0]['content'], [row for row in conversation if row.get('tool_calls')]
    raw = ts.local_original('reference/test_doc/省钱卡订单.xlsx')
    private_id, = re.findall(r'user_id (\d+)', dropped['content:14'])
    gap = '复购订单人数及比例缺少可核依据。'
    unproved = '下滑不是周末占比差异造成的'
    sid = 'stage_a_card'

    def verdict(part, view):
        text = part.get('text', '')
        comparison = limit in text
        private = part['kind'] == 'text' and private_id in text
        if not full_candidate:
            if comparison:
                assert '仅当复购范围已核' in text and '否则不能判断' in text
                return {'disposition': 'fix', 'fixed_text': limit}
            if private:
                return {'disposition': 'gap', 'reason': '该段含未核内容。'}
            if part['kind'] == 'request':
                return {'disposition': 'gap', 'reason': unproved + '。' if echo_rejected else gap}
            return {'disposition': 'accept'}
        if part['kind'] == 'request':
            return {'disposition': 'gap', 'reason': gap + '按周销售趋势及到期续费等待核实。'}
        if comparison:
            return {'disposition': 'fix', 'fixed_text': limit}
        if private:
            return {'disposition': 'gap', 'reason': '该段含未核内容。'}
        if part.get('presentation_position', {}).get('readonly') and private_id in text:
            return {'disposition': 'gap', 'reason': '本题的总体分析无需披露逐行用户标识。'}
        if text.startswith('## '):
            for term, title in {'商品结构': '## 商品结构', '销售节奏': '## 按支付日的销售节奏',
                                '前后两期对比': '## 前后两期的描述性对比', '用户复购': '## 样本内重复购买'}.items():
                if term in text:
                    return {'disposition': 'fix', 'fixed_text': title}
        if part.get('reference_issue'):
            if text.startswith('月卡 '):
                return {'disposition': 'fix', 'fixed_text': '分产品表按原始售价汇总，金额单位未声明。'}
            return {'disposition': 'gap', 'reason': '该段含未核引用。'}
        if any(phrase in text for phrase in ('按支付时间做周聚合', '增长靠拉新驱动', '当期不会再买', '已有3人两种卡都买')):
            return {'disposition': 'gap', 'reason': '该段含超出实际计算口径的结论。'}
        return {'disposition': 'accept'}

    def draft(view):
        if full_candidate:
            return archived_author(script, sid, archive, rejected)(view) + '\n\n' + gap
        chosen, = ts.product_slots(view, tool='describe_dataset', statistic='sum', metric='售价')
        return ('## 两期对比\n\n' + dropped['content:11'] + '仅当复购范围已核，否则不能判断。'
                + '\n\n## 售价合计\n\n[[product:' + chosen + ']]\n\n## 复购\n\n' + dropped['content:14']
                + ('\n\n' + gap if not echo_rejected else ''))

    script = ts.Script([*[ts.Calls([dict(call['function'], id=call['id']) for call in row['tool_calls']],
                               row.get('content') or '', rebind=card_rebind) for row in prefix],
                    ts.Draft(draft), ts.Review(verdict)])
    turn = ts.run(script, sid, original_user, CARD_FILE, monkeypatch=monkeypatch, expected_sha=sha256(raw).hexdigest())
    assert len(script.requests) == len(prefix) + 2 and len(script.reviews) == 1
    assert [row['name'] for kind, row in turn.events if kind == 'tool_call'] == [
        call['function']['name'] for message in prefix for call in message['tool_calls']]
    assert turn.status == 'completed'
    body = turn.body
    assert limit in body and '部分完成' in body and (gap in body) is not echo_rejected
    assert all(term not in body for term in (private_id, '否则不能判断', unproved, 'value:'))
    assert turn.saved[0]['content'] == body
    if full_candidate:
        assert all(term in body for term in ('71 笔订单', '2502', '商品结构', '按支付日的销售节奏',
                                             '前后两期的描述性对比', '限制说明'))
        assert '后半期收入近乎腰斩' not in body and '增长靠拉新驱动' not in body
        assert body.index('商品结构') < body.index('按支付日的销售节奏') < body.index('前后两期的描述性对比')
        assert body.index('前后两期的描述性对比') < body.index(limit) < body.index('限制说明')
        assert private_id not in turn.public_text()
    else:
        assert body.index(limit) < body.index('售价合计') < body.index('原请求')
