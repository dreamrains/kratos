"""P4-11: a complete read of an old answer carries its published products into its Markdown rewrite.

The author names no source answer. It reads the offered old answer through read_file, then binds
the products the host lists for that read (read_source); the host identifies the rewritten answer
from those products alone and republishes them without recomputation (design 2026-11-08 §8.3–8.4,
core delivery design §旧答改写).
"""
import json
from copy import deepcopy

from tests.test_trusted_publication_semantics import engine  # noqa: F401
from tests.support.publication_runtime import (
    AppClient, _NativeProductModel, declare_review_original, is_publication_review, published_refs,
)
from tests.support.review_observation import observed_turn
from tests.test_n2_multiturn_context import fixed_client

ORIGINAL = '报告orders记录数和amount合计。'
REQUEST = '换成给业务同事看的说明'
TEXT = '给业务同事：以下只说明已加载记录的情况。'


class ReadThenRewrite(_NativeProductModel):
    """Read the offered old answer completely, then bind its read-carried products in plain Markdown."""

    def __init__(self, first, *, text=TEXT, bind=True):
        super().__init__(text, None, None, None, [])
        self.review_execution_data.update(first.native.review_execution_data)
        self.bind, self.read_done, self.views = bind, False, []

    def chat(self, messages, system='', tools=None, **kwargs):
        if is_publication_review(system):
            return super().chat(messages, system=system, tools=tools, **kwargs)
        from data_agent.llm.client import Response, ToolCall
        from tests.support.markdown_emitter import markdown_from_typed
        view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
        self.views.append(view)
        carried = [slot for slot, row in view['product_slots'].items() if row.get('read_source')]
        if not self.read_done and not carried:
            slot, = view['answer_slots']
            detail = view['answer_details'][slot]
            self.read_done = True
            return Response(tool_calls=[ToolCall('read_old_answer', 'read_file', {
                'path': detail['path'], 'expected_sha256': detail['expected_sha256'],
                'view': 'accepted_answer', 'source_answer': slot, 'scope': 'turn',
                'offset': 0, 'max_chars': 2000})])
        content = [{'purpose': 'knowledge', 'text': self.content}]
        if self.bind:
            content += [{'product': slot} for slot in carried]
        return Response(text=markdown_from_typed({'content': content, 'products': []}))


def completed_count(engine):
    loop, cfg = engine
    first = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})
    loop.client = loop.auxiliary_llm_client = first
    observed_turn(loop, ORIGINAL)
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    old_ref = load_session(loop.session_id)['messages'][-1]['answer_ref']
    return first, old_ref, read_answer(loop.session_id, old_ref)


def test_complete_read_carries_the_old_answer_products_into_its_rewrite(engine):
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    first, old_ref, old = completed_count(engine)
    old_path = cfg.sessions_resolved / loop.session_id / old_ref['path']
    old_bytes = old_path.read_bytes()
    computed = [r for r in deepcopy(loop.context.analysis_state.tool_receipts) if r['tool_name'] != 'read_file']
    published = published_refs(old, 'claim')
    assert len(published) == 2

    author = ReadThenRewrite(first)
    # The rewrite answer covers its own request and the original request of the old answer.
    declare_review_original(author, original=REQUEST)
    declare_review_original(author, original=ORIGINAL)
    sdk = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author, sdk)
    result = observed_turn(loop, REQUEST)

    # Nothing is bindable before the read; after it exactly the old answer's published products are.
    assert len(author.views) == 2 and author.views[0]['product_slots'] == {}
    carried = author.views[1]['product_slots']
    assert {row['ref'] for row in carried.values()} == set(published)
    assert all(row['accepted_answer_ids'] == [old['answer_id']] and row['read_source'] is True
               for row in carried.values())
    assert [row['kind'] for row in carried.values()] == ['claim', 'claim']

    latest_ref = load_session(loop.session_id)['messages'][-1]['answer_ref']
    latest = read_answer(loop.session_id, latest_ref)
    assert latest_ref != old_ref and TEXT in latest['body']
    assert sorted(published_refs(latest, 'claim')) == sorted(published)
    assert {c['id']: c['basis_refs'] for c in latest['source_snapshot']['claims'] if c['id'] in published} == {
        c['id']: c['basis_refs'] for c in old['source_snapshot']['claims'] if c['id'] in published}
    assert all(o['status'] == 'answered' for o in latest['requirement_outcomes']), result
    styles = [r['answer_style'] for r in latest['source_snapshot']['requirements'] if r.get('answer_style')]
    style, = styles
    assert style['source_answer_id'] == old['answer_id'] and style['scope'] == 'turn'
    assert style.get('style') is None
    # Only the read was executed: no product was computed again and the old answer is byte-identical.
    receipts = loop.context.analysis_state.tool_receipts
    assert [r for r in receipts if r['tool_name'] != 'read_file'] == computed
    reads = [r for r in receipts if r['tool_name'] == 'read_file']
    assert len(reads) == 1 and reads[0]['method_parameters']['view'] == 'accepted_answer'
    assert old_path.read_bytes() == old_bytes and read_answer(loop.session_id, old_ref) == old


def test_text_only_terminal_after_a_read_is_an_answer_of_this_turn(engine):
    """A read alone is no rewrite: scalar context stays readable and nothing old is republished."""
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    first, old_ref, old = completed_count(engine)
    author = ReadThenRewrite(first, bind=False)
    # The rewrite answer covers its own request and the original request of the old answer.
    declare_review_original(author, original=REQUEST)
    declare_review_original(author, original=ORIGINAL)
    loop.client = loop.auxiliary_llm_client = fixed_client(author, [])
    observed_turn(loop, REQUEST)
    latest = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert published_refs(latest, 'claim') == [] and TEXT in latest['body']
    assert not any(r.get('answer_style') for r in latest['source_snapshot']['requirements'])
    # The read answer's quantities were offered as scalar context of the re-expressed text.
    assert {row['claim_id'] for row in author.views[1]['answer_references'].values() if row['kind'] == 'quantity'} == set(
        published_refs(old, 'claim'))


class ReadThenCompute(AppClient):
    """Read the old answer, then run this request's own measurement and also mark the read-carried product."""

    def __init__(self, loop, tool, args):
        super().__init__(loop, tool, args)
        self.read_done, self.carried = False, []
        native, outer = self.native, self
        original_chat = native.chat

        def chat(messages, system='', tools=None, **kwargs):
            from data_agent.llm.client import Response, ToolCall
            if '</accepted_answer_contract>\n' not in system:
                return original_chat(messages, system=system, tools=tools, **kwargs)
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            carried = sorted(slot for slot, row in view['product_slots'].items() if row.get('read_source'))
            if not outer.read_done and not carried:
                slot, = view['answer_slots']
                detail = view['answer_details'][slot]
                outer.read_done = True
                return Response(tool_calls=[ToolCall('read_old_answer', 'read_file', {
                    'path': detail['path'], 'expected_sha256': detail['expected_sha256'],
                    'view': 'accepted_answer', 'source_answer': slot, 'scope': 'turn',
                    'offset': 0, 'max_chars': 2000})])
            response = original_chat(messages, system=system, tools=tools, **kwargs)
            if carried and response.text and not response.tool_calls:
                outer.carried = carried
                response.text += ''.join('\n\n[[product:%s]]' % slot for slot in carried)
            return response
        native.chat = chat


def test_new_evidence_turn_holds_a_bound_read_answer_product(engine):
    """A turn that produced its own evidence is not a rewrite: the old answer's marked product is held as a block."""
    import pandas as pd
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    first, old_ref, old = completed_count(engine)
    old_published = set(published_refs(old, 'claim'))
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from tests.support.source_units import external_source_write
    loop._AgentLoop__context_operation('bind_dispatch', WorkspaceScopeSnapshot(
        phase='execution', session_id=loop.session_id, allowed_datasets=frozenset({'orders', 'lines'})))
    external_source_write(loop, 'lines', pd.DataFrame({'amount': [5, 5, 5, 5]}))
    assert loop.context.workspace._restore_persisted_snapshot('lines')
    assert loop.context.workspace._restore_persisted_namespace_metadata()
    request = '另外报告lines记录数和amount合计。'
    author = ReadThenCompute(loop, 'describe_dataset', {'name': 'lines', 'record_count': True, 'sum_columns': ['amount']})
    declare_review_original(author.native, original=request)
    loop.client = loop.auxiliary_llm_client = author
    result = observed_turn(loop, request)
    assert author.read_done and author.carried, result

    latest = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    new = set(published_refs(latest, 'claim'))
    assert len(new) == 2 and not new & old_published
    assert all(c['target']['dataset'] == 'lines' for c in latest['source_snapshot']['claims'] if c['id'] in new)
    assert not any(r.get('answer_style') for r in latest['source_snapshot']['requirements'])
    assert all(o['status'] == 'answered' for o in latest['requirement_outcomes']), result
    # Each held block keeps its own diagnostic in the answer record; the rest of the draft is delivered.
    assert [(issue['code'], issue['submitted_part']) for issue in latest['issues']] == [
        ('request_product_owner', {'product': slot}) for slot in author.carried]
