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
    reviewer.authorization_sql_connections=tuple(dict.fromkeys(
        args['connection_string'] for name,args in actions if name=='load_sql'))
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


def _planning_invoke(loop,action,p,route,*,before_execute=None):
 from tests.support.publication_runtime import native_tool_receipt
 _,result=native_tool_receipt(loop,route,action,_planning_args(action,p),before_execute=before_execute)
 return result


def _evidence_record_payload(form,new=False,dataset='orders'):
 return {'id':('same_record' if form=='upsert' else 'new_record' if new else 'old_record'),'claim':'仅研究备注，不授予事实','dataset':dataset,'method':'description','tool_calls':['describe_dataset'],'result_summary':'updated_annotation' if new else 'original_annotation','limitations':['不是数据结论依据'],'confidence':'medium',**({'measurements':[]} if form=='upsert' else {})}


def _evidence_record_invoke(loop,p,route,*,before_execute=None):
 from tests.support.publication_runtime import native_tool_receipt
 _,result=native_tool_receipt(loop,route,'record_evidence_record',{'record_json':p},before_execute=before_execute)
 return result


def _analysis_summary_invoke(loop,route):
 from tests.support.publication_runtime import native_tool_receipt
 _,result=native_tool_receipt(loop,route,'get_analysis_summary',{})
 return result


def record_disk_snapshot(root):
    return {
        str(path.relative_to(root)): path.read_bytes().hex()
        for path in root.rglob('*')
        if path.is_file()
        and (path.name in {'analysis_state.json', 'artifacts.json'} or path.parent.name == 'analysis_flow')
    }
