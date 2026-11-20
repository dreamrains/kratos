"""Original Markdown structure survives accepted review/author partitions."""
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import ContractError, digest
from data_agent.agent.publication.deliveries import claim_is_result_product
from data_agent.agent.publication.renderer import Renderer
from data_agent.agent.publication.service import _assembly_origin


@pytest.mark.parametrize('original, cuts', [
    ('**已核结果**：收入保持原值。\n\n- 来源甲：已完成。\n- 来源乙：已完成。', [7, 17, 29]),
    ('| 来源 | 结果 |\n| --- | --- |\n| 甲 | 保留 |\n| 乙 | 保留 |', [6, 14, 28, 36]),
    ('同一句内重复重复结尾。', [4, 6, 8]),
])
def test_contiguous_review_ranges_preserve_exact_markdown_and_trace(original, cuts):
    renderer = Renderer()
    spans = list(zip([0, *cuts], [*cuts, len(original)]))
    for i, (start, end) in enumerate(spans):
        text = original[start:end]
        renderer.add(text, part_id=f'p:unit:{i}', kind='text', requirement_ids=['r'],
            semantic_reviewed=True, source_turns=['request'], text_origin={
                'parent_part_id':'p', 'parent_sha256':digest(original),
                'start':start, 'end':end, 'unit_sha256':digest(text)})
    assert renderer.body == original
    for row, (start, end) in zip(renderer.trace, spans):
        assert (row['start'],row['end']) == (start,end)
        assert renderer.body[start:end] == row['rendered_text']


def test_author_then_review_partition_has_one_original_coordinate():
    original = '**甲**。\n\n**乙**。'
    start = original.index('**乙')
    node = {'part_id':'s0p1','text':original[start:], 'text_origin':{
        'parent_part_id':'s0p0','text':original,'sha256':digest(original),
        'source':{'start':start,'end':len(original)},'substring_sha256':digest(original[start:])}}
    unit = {'part_id':'s0p1:unit:0','text':node['text'][:5], 'text_origin':{
        'parent_part_id':'s0p1','parent_sha256':digest(node['text']),
        'start':0,'end':5,'unit_sha256':digest(node['text'][:5])}}
    origin = _assembly_origin(node, unit)
    assert origin == {'parent_part_id':'s0p0','parent_sha256':digest(original),
        'start':start,'end':start+5,'unit_sha256':digest(original[start:start+5]),'text':original}
    foreign = deepcopy(unit); foreign['text_origin']['parent_sha256'] = digest('foreign')
    with pytest.raises(ContractError, match='父原文'):
        _assembly_origin(node, foreign)


def test_rejected_gap_is_not_joined_into_a_new_sentence():
    original = '许可A，禁止B，许可C。'
    renderer = Renderer()
    for i, (start,end,accepted) in enumerate(((0,4,True),(4,8,False),(8,len(original),True))):
        value = original[start:end]
        renderer.add(value if accepted else None, part_id=str(i), kind='text',
            disposition='accepted' if accepted else 'reject', source_turns=['r'],
            text_origin={'parent_part_id':'p','parent_sha256':digest(original),'start':start,'end':end,
                'unit_sha256':digest(value)})
    assert renderer.body == original[:4]+'\n\n'+original[8:]
    assert renderer.trace[1]['start'] is None


def test_service_author_ranges_keep_original_indentation_whitespace_and_table():
    from tests.test_trusted_publication_pipeline import requirement, snapshot, draft, text_part, accept_all, publish
    original = '  **原说明**。\n\n| 来源 | 状态 |\n| --- | --- |\n| 甲 | 保留 |\n'
    header = original.index('| 来源')
    divider = original.index('| ---')
    spans = [{'start':2,'end':header-2},{'start':header,'end':divider},
             {'start':divider,'end':len(original)-1}]
    part = dict(text_part(original,'knowledge'),text_units=spans)
    snap = snapshot(mode='consultation',requirements=[requirement(purposes=['knowledge'])])
    answer = publish(snap,draft(snap,[part]),accept_all)
    assert answer['body'] == original and answer['audit_status'] == 'reviewed'
    retained = [t for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted']
    assert len(retained)==len(spans)
    for row,span in zip(retained,spans):
        assert (row['start'],row['end'])==(span['start'],span['end'])
        assert answer['body'][row['start']:row['end']]==original[span['start']:span['end']]


@pytest.mark.parametrize('target, allowed', [
    ({'deliverable':False,'business_product':{'kind':'measurement'}},False),
    ({'business_product':{'kind':None}},False),
    ({'business_product':{'kind':'measurement'}},True),
    ({},True),  # original verified legacy scalar capability
])
def test_inline_source_cannot_promote_preview_or_foreign_requirement(target, allowed):
    claim = {'id':'c','value':12,'target':target}
    owner = {'id':'r','claim_ids':[],'product_claim_ids':['c'],'withdrawn':False}
    assert claim_is_result_product(claim,owner) is allowed
    assert not claim_is_result_product(claim,dict(owner,product_claim_ids=[]))
