"""Shared setup and persisted-state snapshots for publication record tests."""

import json

from data_agent.tools.registry import registry

from tests.support.publication_runtime import _NativeProductModel


def _current_record_author(actions, choose, *, permissions=None, available=True):
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_shared_contract_normal_chains import _app

    author = ReceiptAuthor(actions, choose)
    author.coalesce_tools = {name for name, _ in actions}
    reviewer = _NativeProductModel('', None, None, {}, [], expected_result_available=available,
        authorization_permissions=('tool_search', 'load_data', *author.coalesce_tools)
        if permissions is None else permissions)
    sdk = []
    app, manager = _app(fixed_client(author, sdk), fixed_client(reviewer, sdk))
    return author, reviewer, app, manager, sdk


def _record_row(row):
    target = row.get('target', {})
    return row['kind'] == 'claim' and target.get('tool') == 'describe_dataset' and target.get('statistic') == 'rows'


_planning_actions=['record_data_requirement','record_analysis_spec']


def _planning_payload(action,identity):
 if action=='record_data_requirement':return {'id':identity,'goal':'精确需求 '+identity,'must_have_data':['amount'],'recommended_data':['date'],'optional_data':['channel'],'missing_limitations':['不能作因果推断'],'minimum_viable_analysis':'描述原观察'}
 return {'id':identity,'goal':'精确方案 '+identity,'question_type':'description','metrics':['amount'],'dimensions':['channel'],'required_data':['orders'],'method_plan':[{'step':'描述原观察'}],'limitations':['仅为草案']}


def _planning_args(action,p):return {'requirement_json' if action=='record_data_requirement' else 'spec_json':json.dumps(p,ensure_ascii=False)}


def _planning_invoke(action,p,route):
 from data_agent.tools import analysis_flow
 a=_planning_args(action,p)
 if route=='direct':return json.loads(getattr(analysis_flow,action)(**a))
 r=registry.execute(action,a);return r.data or json.loads(r.summary)


def _evidence_record_payload(form,new=False,dataset='orders'):
 return {'id':('same_record' if form=='upsert' else 'new_record' if new else 'old_record'),'claim':'仅研究备注，不授予事实','dataset':dataset,'method':'description','tool_calls':['describe_dataset'],'result_summary':'updated_annotation' if new else 'original_annotation','limitations':['不是数据结论依据'],'confidence':'medium',**({'measurements':[]} if form=='upsert' else {})}


def _evidence_record_invoke(p,route):
 from data_agent.tools.analysis_flow import record_evidence_record
 if route=='direct':return json.loads(record_evidence_record(p))
 r=registry.execute('record_evidence_record',{'record_json':p});return r.data or json.loads(r.summary)


def _analysis_summary_invoke(route):
 from data_agent.tools.analysis_flow import get_analysis_summary
 if route=='direct':return json.loads(get_analysis_summary())
 r=registry.execute('get_analysis_summary',{});return r.data or json.loads(r.summary)


def _answer_targets_invoke(loop,p,route):
 from tests.support.publication_runtime import record_execution_targets
 from data_agent.session.history import load_canonical_history
 assert route in {'owner','direct','registry'}  # Original producer routes remain distinct.
 assert registry.get('record_answer_targets') is None
 return record_execution_targets(loop.context.analysis_state,load_canonical_history(loop.session_id),loop.context.workspace,p)


def record_disk_snapshot(root):
    return {
        str(path.relative_to(root)): path.read_bytes().hex()
        for path in root.rglob('*')
        if path.is_file()
        and (path.name in {'analysis_state.json', 'artifacts.json'} or path.parent.name == 'analysis_flow')
    }
