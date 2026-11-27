"""M03 six-source chart duties follow the structured proposal, not wording.

The comparison part is the sealed M03 original prompt.  Only the final chart
sentence varies between the two original witnesses: the curve wording was
saved ``answered`` with zero charts, while the "配一张" wording was ``partial``
with one aggregate chart gap.  Both now carry the same structured proposal and
must retain the complete original and the same independently judged gap.
A model omission or null cannot cancel the original request.
"""
import io
import json

import pytest

from data_agent.agent.publication.accepted_answers import read_answer
from data_agent.session.history import load_session
from tests.support.publication_runtime import published_refs
from tests.test_n2_publication_simplification import ReceiptAuthor, comparison, comparison_registration
from tests.test_n2_request_delivery import RemainingReview
from tests.test_shared_contract_normal_chains import _app, _answer, _events


COMPARISON = ('请分别比较当前六个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。'
              '正文逐来源给出两日金额、绝对变化、相对变化和记录数；如内容需要折叠，'
              '请明确列出未展开项并保证导出可访问完整事实。')
COMPARISON_TEXT = '请分别比较当前六个来源在 2026-09-01 与 2026-09-02 的金额变化，并保留全部来源。'
CHART_WORDINGS = {
    'curve': '请为每份附件各画一幅表示变化的曲线，保留原单位与来源身份。',
    'figure': '请给每份附件配一张反映变化的图，保留原单位与来源身份。',
}
SOURCES = [f'M03-source-{i}' for i in (1, 4, 3, 2, 5, 6)]


def prompt(wording):
    files = ''.join(f'\n分析文件: {name}.csv' for name in SOURCES)
    return COMPARISON + files + '\n' + CHART_WORDINGS[wording]


def source_bytes(name):
    number = int(name.rsplit('-', 1)[1])
    return f'date,amount\r\n2026-09-01,{10 * number}\r\n2026-09-02,{11 * number}\r\n'.encode()


def registration(proposal,wording='curve'):
    return comparison_registration(SOURCES,prompt(wording)) if proposal=='object' else ('start_analysis',{'datasets':SOURCES})


def comparisons():
    return [('compare_periods', {
        'name': name, 'date_col': 'date', 'metrics': ['amount'],
        'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02',
    }) for name in SOURCES]


def charts():
    return [('create_chart', {
        'data': name, 'chart_type':'line','x_col':'period','y_col':'amount','result_ref':'$comparison_result:'+name,
        'purpose': 'evidence', 'scale_mode': 'raw', 'title': name,
    }) for name in SOURCES]


def run_m03(tmp_path, proposal, wording='curve', with_charts=False, *, actions=None, request=None, expected_missing_charts=None,
            audit_unavailable=False, source_limits=None, authorization_permissions='none'):
    actions = actions if actions is not None else [registration(proposal, wording), *comparisons()]
    if with_charts:
        actions += charts()
    chooser = (lambda row: comparison(row) or row['kind'] == 'artifact') if with_charts else comparison
    author = ReceiptAuthor(actions, chooser,
                           [{'purpose': 'limitation', 'text': '两日样本仅作描述性比较；单位未声明。'}], authorization_permissions=authorization_permissions)
    if with_charts:
        author.coalesce_tools = {'compare_periods'}
    expected_missing_charts = (tuple(SOURCES) if not with_charts and proposal in {'object','null','missing'}
                               else ()) if expected_missing_charts is None else tuple(expected_missing_charts)
    class OriginalChartReview(RemainingReview):
        def chat(self, messages, system='', **kwargs):
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            from data_agent.llm.client import Response
            response = super().chat(messages, system=system, **kwargs)
            if system==INSTRUCTIONS:
                if audit_unavailable:raise RuntimeError('Fixed unavailable once review')
                decisions=json.loads(response.text)
                for slot,part in self.wire[-1]['parts'].items():
                    proposed=part.get('scope',{}).get('business_obligation')
                    if (proposed is not None and proposed['kind']=='chart' and
                            request==COMPARISON+''.join('\n分析文件: '+name+'.csv' for name in SOURCES)):
                        assert part['purpose']=='business_obligation' and part['text']==COMPARISON_TEXT
                        decisions['decisions'][slot]={'disposition':'gap','reason':'原问只要六源金额比较，没有请求额外图；制图提议不能扩大分母。'}
                response=Response(text=json.dumps(decisions,ensure_ascii=False))
            if not expected_missing_charts or system != INSTRUCTIONS:
                return response
            # Independent original oracle: these six requested figures have
            # no executed chart. A model null never changes that original.
            body = json.loads(response.text)
            pending = [slot for slot, part in self.wire[-1]['parts'].items() if part['kind'] == 'request']
            assert pending and any((request or prompt(wording)) in self.wire[-1]['parts'][slot]['text'] for slot in pending)
            for slot in pending:
                body['decisions'][slot] = {'disposition': 'gap',
                    'reason': '原问逐源图尚未交付：' + '、'.join(expected_missing_charts)}
            return Response(text=json.dumps(body, ensure_ascii=False))

    reviewer = OriginalChartReview(proposals=[proposal for _, arguments in actions
        for proposal in arguments.get('obligations', ()) if 'kind' in proposal], authorization_permissions=authorization_permissions)
    reviewer.authorization_permissions = authorization_permissions
    if source_limits is not None:reviewer.authorization_source_limits=source_limits
    reviewer.review_titles.update(SOURCES)
    app, manager = _app(author, reviewer)
    sid = 'm03_charts_' + wording + '_' + str(proposal) + '_' + tmp_path.name.replace('.', '_')
    with app.test_client() as http:
        tickets = []
        for name in SOURCES:
            upload = http.post('/api/upload',
                               data={'file': (io.BytesIO(source_bytes(name)), name + '.csv')},
                               content_type='multipart/form-data')
            assert upload.status_code == 200
            tickets.append(upload.get_json())
        author.tickets = {name: ticket for name, ticket in zip(SOURCES, tickets)}
        reviewer.review_originals.add(request or prompt(wording))
        reviewer.review_texts.update(['两日样本仅作描述性比较；单位未声明。'])
        events = _events(http.post('/api/chat', json={
            'session_id': sid, 'message': request or prompt(wording), 'uploads': tickets}))
        loop = manager.get(sid)
        saved = [m for m in load_session(sid)['messages'] if m.get('answer_ref')]
        answer = read_answer(sid, saved[-1]['answer_ref']) if saved else None
    (tmp_path / 'events.json').write_text(json.dumps(events, ensure_ascii=False, indent=2), 'utf-8')
    return author, reviewer, events, loop, answer


def _issues(events):
    return {value['tool_call_id']: value['code'] for kind, value in events if kind == 'tool_issue'}


def test_sealed_m03_original_protocol_is_strict_and_current_sequence_preserves_the_76_character_origin(tmp_path):
    from hashlib import sha256
    from pathlib import Path
    from zipfile import ZipFile

    sealed = Path(__file__).resolve().parents[1] / 'artifacts/n2c-closure-20261119/r10-real-m03-20261120'
    manifest = json.loads((sealed / 'manifest.json').read_bytes())
    raw = (sealed / 'closed-run-originals.zip').read_bytes()
    assert sha256(raw).hexdigest() == manifest['archive_sha256']
    with ZipFile(sealed / 'closed-run-originals.zip') as archive:
        original = archive.read('sessions/9cbeb2983db3/conversation.json')
    assert sha256(original).hexdigest() == manifest['members']['sessions/9cbeb2983db3/conversation.json']
    messages = json.loads(original)
    request, = [m['content'] for m in messages if m['role'] == 'user']
    calls, = [m['tool_calls'] for m in messages if m.get('tool_calls')]
    actions = [(row['function']['name'], json.loads(row['function']['arguments'])) for row in calls]
    quote = actions[0][1]['comparison_charts']['comparison_text']
    assert len(quote) == 76 and request.count(quote) == 1
    legacy_dir = tmp_path / 'original-protocol'
    legacy_dir.mkdir()
    _, _, legacy_events, legacy_loop, _ = run_m03(legacy_dir, 'original-protocol', actions=actions, request=request, authorization_permissions='all')
    assert not any(r['tool_name']=='start_analysis' for r in legacy_loop.context.analysis_state.tool_receipts)
    assert len([r for r in legacy_loop.context.analysis_state.tool_receipts if r['tool_name']=='load_data'])==6
    assert any(code in {'invalid_tool_arguments', 'operation_arguments'} for code in _issues(legacy_events).values())
    # Adapt the archived author's proposal to the current typed contract.
    # This does not claim the archived model proposed the current protocol.
    current = json.loads(json.dumps(actions))
    current[0] = comparison_registration(current[0][1]['datasets'],request)
    offset=request.index(quote)
    for obligation in current[0][1]['obligations']:
        obligation['source_ref']={'message_ref':'$original_message','start':offset,'end':offset+len(quote)}
    _, _, events, loop, answer = run_m03(tmp_path, 'current', actions=current, request=request, authorization_permissions='all')
    starts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'start_analysis']
    assert len(starts)==1 and starts[0]['arguments']['datasets']==current[0][1]['datasets']
    for supplied,expected in zip(starts[0]['arguments']['obligations'],current[0][1]['obligations']):
        assert supplied['kind']==expected['kind'] and supplied['scope']==expected['scope']
        assert supplied['source_ref']['start']==offset and supplied['source_ref']['end']==offset+76
        assert supplied['source_ref']['message_ref']!='$original_message'
    assert 'business_obligation_origin' not in _issues(events).values()
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='preview_data'])==6
    assert not [r for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] in {'compare_periods', 'create_chart'}]
    assert answer is None or any(o['status'] != 'answered' for o in answer['requirement_outcomes'])


def test_failed_optional_registration_keeps_six_independent_comparisons_and_chart_gaps(tmp_path):
    action = registration('object')
    action[1]['obligations'][0]['source_ref']='src_forged'
    _, reviewer, events, loop, answer = run_m03(tmp_path, 'invalid', actions=[action, *comparisons()],
        expected_missing_charts=SOURCES, authorization_permissions='all')
    issues = list(_issues(events).values())
    assert issues.count('business_obligation_origin') == 1
    assert len(issues)==1
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods'])==6
    assert not any(r['tool_name'] in {'start_analysis','create_chart'} for r in loop.context.analysis_state.tool_receipts)
    assert len(reviewer.authorization_requests)==len(reviewer.wire)==1
    assert answer and all(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert all(name in answer['body'] for name in SOURCES)
    assert not any(kind == 'error' and value.get('code') == 'consecutive_tool_errors'
                   for kind, value in events)


def test_six_evidence_charts_proposed_with_their_comparisons_use_the_one_c14(tmp_path, monkeypatch):
    from plotly.graph_objects import Figure
    def png_unavailable(*args, **kwargs):
        raise OSError('Fixed unavailable optional PNG renderer; actual HTML and metadata are required.')
    monkeypatch.setattr(Figure, 'to_image', png_unavailable)
    author, reviewer, events, loop, answer = run_m03(tmp_path, 'object', with_charts=True, authorization_permissions='all')

    # The first real load consumes the sole C14. Its scope, rather than a
    # predicted all-parameters list, permits the later comparisons and charts.
    request, = reviewer.authorization_requests
    names = [row['name'] for row in request['proposed_actions'].values()]
    assert names==['load_data']

    assert not _issues(events)
    receipts = [r['tool_name'] for r in loop.context.analysis_state.tool_receipts]
    assert receipts.count('create_chart') == 6
    assert receipts.index('compare_periods') < receipts.index('create_chart')
    assert len(answer['artifact_refs']) == 6
    assert all(o['status'] == 'answered' for o in answer['requirement_outcomes']), answer['requirement_outcomes']
    from data_agent.config import get_config
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    from tests.support.chart_publication import _chart_aggregation_values
    from tests.test_shared_contract_normal_chains import _cold_refresh_answer
    cfg=get_config();originals={};download_bytes={}
    with use_agent_context(loop.context):
        current=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] in {'compare_periods','create_chart'}]
        assert len(current)==12 and len({json.dumps(r['execution_authorization_ref'],sort_keys=True) for r in current})==1
        for receipt in current:
            _,_,result,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
            name=receipt['method_parameters'].get('name') or receipt['method_parameters']['data']
            number=int(name.rsplit('-',1)[1])
            if receipt['tool_name']=='compare_periods':
                assert receipt['arguments']=={'name':name,'date_col':'date','metrics':['amount'],
                    'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}
                assert result['period_a']['rows']==result['period_b']['rows']==1
                values=result['metrics']['amount']
                assert [values[k] for k in ('period_a','period_b','diff','change_pct')]==[10*number,11*number,number,10]
            else:
                for key,value in {'data':name,'chart_type':'line','x_col':'period','y_col':'amount',
                                  'purpose':'evidence','scale_mode':'raw','title':name}.items():
                    assert receipt['arguments'][key]==value
                producer,=[r for r in current if r['tool_name']=='compare_periods' and r['arguments']['name']==name]
                assert receipt['arguments']['result_ref']==producer['detail_ref']['path']
                metadata_path=cfg.sessions_resolved/loop.session_id/result['chart_metadata_ref']
                metadata=json.loads(metadata_path.read_bytes())
                assert metadata['purpose']=='evidence' and metadata['data_identity']['dataset']==name
                assert metadata['data_identity']['version_id']==receipt['data_identities'][name]['version_id']
                assert _chart_aggregation_values(metadata['figure']['data'][0]['y'])==[10*number,11*number]
                assert metadata['static_image']['status']=='failed' and metadata['static_image']['attempts']==1
                assert not metadata_path.with_suffix('.png').exists()
                html=cfg.sessions_resolved.parent/result['artifact_path']
                assert html.is_file() and b'Plotly.newPlot' in html.read_bytes()
                originals.update({p:p.read_bytes() for p in (metadata_path,html)})
                download_bytes[result['artifact_path']]=html.read_bytes()
    saved,=[m for m in load_session(loop.session_id)['messages'] if m.get('answer_ref',{}).get('answer_id')==answer['answer_id']]
    _cold_refresh_answer(cfg,loop.session_id,saved,answer,artifact_bytes=download_bytes)
    assert all(path.read_bytes()==raw for path,raw in originals.items())


@pytest.mark.parametrize('wording', sorted(CHART_WORDINGS))
def test_same_proposal_settles_both_chart_wordings_as_partial_with_six_gaps(tmp_path, wording):
    author, reviewer, events, loop, answer = run_m03(tmp_path, 'object', wording, authorization_permissions='all')

    # The registration carries all independent per-source result scopes.
    start, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'start_analysis']
    duties=start['arguments']['obligations']
    assert len(duties)==12 and {d['kind'] for d in duties}=={'table','chart'}
    tables=[d for d in duties if d['kind']=='table']
    assert len(tables)==6 and {d['scope']['datasets'][0] for d in tables}==set(SOURCES)
    assert all(d['scope']['metrics']==['amount'] and d['scope']['parameters']=={
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02',
        'comparison_date_col':'date','comparison_output':'comparison'} for d in tables)
    assert {d['scope']['datasets'][0] for d in duties if d['kind']=='chart'}==set(SOURCES)
    assert len([r for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == 'compare_periods']) == 6
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'create_chart']

    # Six comparisons survive; the missing charts are named, never ignored.
    assert not _issues(events)
    assert answer is not None
    failures = [o for o in answer['requirement_outcomes'] if o['status'] != 'answered']
    assert failures, answer['requirement_outcomes']
    assert any('图' in (o.get('reason') or '') for o in failures), failures
    assert {c['target']['dataset'] for c in answer['source_snapshot']['claims']
            if c['id'] in published_refs(answer, 'claim')} == set(SOURCES)
    from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
    for source in SOURCES:
        claim,=[c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')
                and c['target']['dataset']==source]
        metric=complete_comparison_metrics(claim,answer['source_snapshot']['claims'])['amount']
        number=int(source.rsplit('-',1)[1])
        assert [metric[key] for key in ('period_a','period_b','diff','change_pct')]==[10*number,11*number,number,10]
        assert [metric['observation'][key]['source_rows'] for key in ('period_a','period_b')]==[1,1]


def test_model_null_retains_original_chart_gap_and_delivers_six_comparisons(tmp_path):
    author, reviewer, events, loop, answer = run_m03(tmp_path, 'null', authorization_permissions='all')

    assert not _issues(events)
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'create_chart']
    assert any(o['status'] != 'answered' for o in answer['requirement_outcomes']), answer['requirement_outcomes']
    assert all(name in answer['body'] for name in SOURCES)
    assert {c['target']['dataset'] for c in answer['source_snapshot']['claims']
            if c['id'] in published_refs(answer, 'claim')} == set(SOURCES)


def test_omitted_chart_field_cannot_withdraw_the_original_duty_or_block_comparisons(tmp_path):
    author, reviewer, events, loop, answer = run_m03(tmp_path, 'missing', authorization_permissions='all')

    assert not _issues(events)
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'compare_periods']) == 6
    assert answer is not None and any(o['status'] != 'answered' for o in answer['requirement_outcomes'])
    assert all(name in answer['body'] for name in SOURCES)


def test_erroneous_chart_proposal_cannot_enlarge_a_comparison_only_original(tmp_path):
    # A real continuous comparison quote has no chart intent. The proposal may
    # bind inputs, but it cannot turn six optional figures into mandatory work.
    original = COMPARISON + ''.join('\n分析文件: ' + name + '.csv' for name in SOURCES)
    start = registration('object')
    for obligation in start[1]['obligations']:
        obligation['source_ref']={'message_ref':'$original_message','start':0,'end':len(COMPARISON_TEXT)}
    author, reviewer, events, loop, answer = run_m03(tmp_path, 'object',
        actions=[start, *comparisons()], request=original, expected_missing_charts=(), authorization_permissions='all')
    assert not _issues(events)
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods']) == 6
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart']
    assert all(row['status']=='answered' for row in answer['requirement_outcomes'])
    assert not answer['source_snapshot']['requirements'][0].get('pending_deliveries')
    reviewed = [part for wire in reviewer.wire for part in wire['parts'].values() if part['kind']=='request']
    assert reviewed and any(original in part['text'] for part in reviewed)
    assert len(reviewer.authorization_requests)==len(reviewer.wire)==1


@pytest.mark.parametrize('unavailable',[False,True])
def test_unconfirmed_chart_obligation_cannot_expand_original_or_failure_delivery(tmp_path,unavailable):
    original=COMPARISON+''.join('\n分析文件: '+name+'.csv' for name in SOURCES)
    start=registration('missing')
    start[1]['obligations']=[{'source_ref':{'message_ref':'$original_message','start':0,'end':len(COMPARISON_TEXT)},'kind':'chart',
        'scope':{'datasets':[SOURCES[0]],'metrics':['amount'],'quantity':'value','parameters':{'chart_type':'line'}}}]
    _,reviewer,events,loop,answer=run_m03(tmp_path,'typed-extra',actions=[start,*comparisons()],
        request=original,expected_missing_charts=(),audit_unavailable=unavailable, authorization_permissions='all')
    assert not _issues(events)
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods'])==6
    assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart']
    roots=[r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')]
    assert all(not r.get('confirmed_necessary_scope') and not r.get('necessary_deliveries') for r in roots)
    assert all(not r.get('pending_deliveries') for r in answer['source_snapshot']['requirements'])
    assert all(name in answer['body'] for name in SOURCES)
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']) is (not unavailable)
    assert len(reviewer.authorization_requests)==len(reviewer.wire)==1
    assert any(p.get('purpose')=='business_obligation' for p in reviewer.wire[0]['parts'].values())


def test_result_charts_use_actual_producer_fields_and_windows_under_the_same_c14(tmp_path,monkeypatch):
    from plotly.graph_objects import Figure
    monkeypatch.setattr(Figure,'to_image',lambda *a,**k: (_ for _ in ()).throw(OSError('Optional PNG unavailable')))
    limits={name:{'fields':['date','amount'],'row_scope':{
        'start_date':'2026-09-01','end_date':'2026-09-02','filters':{'date_column':'date'}}} for name in SOURCES}
    _,reviewer,events,loop,answer=run_m03(tmp_path,'object',with_charts=True,source_limits=limits, authorization_permissions='all')
    assert not _issues(events),events
    assert len(reviewer.authorization_requests)==1
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods'])==6
    charts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart']
    assert len(charts)==len(answer['artifact_refs'])==6
    assert all(r['arguments']['x_col']=='period' and r['arguments']['result_ref'].startswith('tool_outputs/') for r in charts)
    assert all(outcome['status']=='answered' for outcome in answer['requirement_outcomes'])
