"""Shared session authorization, comparison products, and accepted-answer checks."""
from tests.support.rendered_text import span_text

import json
from copy import deepcopy

from tests.support.execution_authorization import authorization_response, is_authorization_request


def m04_original_source_choice(http,manager,session_id,target):
    """The independent original M04 response through the real resume API."""
    import json
    from data_agent.agent.confirmation import runtime
    loop=manager.get(session_id)
    card=runtime.confirmation_service(loop).checkpoint(session_id)
    from data_agent.session.uploads import UPLOAD_OBJECT_BINDING_SOURCE
    assert card is not None and card.source==UPLOAD_OBJECT_BINDING_SOURCE
    values=[option.value for option in card.options
            if [row['dataset'] for row in json.loads(option.value)]==[target]]
    value,=values
    response=http.post('/api/chat/resume',json={'session_id':session_id,
        'confirmation_id':card.confirmation_id,'expected_version':card.version,
        'idempotency_key':'original_m04_source_choice','user_response':value})
    assert response.status_code==200
    return [(block.split('\n',1)[0][7:],json.loads(block.split('\ndata: ',1)[1]))
        for block in response.get_data(as_text=True).split('\n\n') if block.startswith('event:')]


def _s3_original_authorization(model,messages,tools,*,permitted):
    """A named original-input oracle on the real independent typed call."""
    assert is_authorization_request(tools)
    value=json.loads(messages[-1]['content'])
    assert value['schema']=='request_execution_authorization.v5'
    names={row['name'] for row in value['tool_catalog'].values()}
    assert all(item['name'] in names for item in value['proposed_actions'].values())
    model.authorization_requests.append(deepcopy(value))
    return authorization_response(value,permitted=permitted)


def _comparison_products(dataset):
 return [{'kind':'claim','tool':'compare_periods','dataset':dataset,'product_kind':'table',
          'parameters':{'comparison_output':'comparison'}}]


def _s3_assert_workbench_uses_original_accepted_parts(view, answer, prior_answers=()):
    original = {t["ref"]: span_text(accepted, t) for accepted in (*prior_answers, answer) for t in accepted["render_trace"]
                if t["kind"] == "claim" and t["disposition"] == "accepted"}
    assert {c["id"]: c["summary"] for c in view["workbench"]["verified_conclusions"]} == original
