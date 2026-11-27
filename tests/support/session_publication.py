"""Shared session authorization, comparison products, and accepted-answer checks."""
from tests.support.rendered_text import span_text

import json
from copy import deepcopy

from tests.support.execution_authorization import authorization_response, is_authorization_request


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


def _s3_assert_exact_evidence(view, answer):
    original={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert {c['id'] for c in view['claims']}==original
    assert view['answer_id']==answer['answer_id'] and view['body']==answer['body']
