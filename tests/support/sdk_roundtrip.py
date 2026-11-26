"""Observe actual offline SDK bytes and decoded responses without replacing decoding."""
from copy import deepcopy
import json


def validate_review_wire(view, raw):
    """Independent offer-based structural oracle, not the production validator."""
    def unique(pairs):
        result={}
        for key,value in pairs:
            assert key not in result, 'Duplicate review key'
            result[key]=value
        return result
    verdict=json.loads(raw,object_pairs_hook=unique)
    contract=view['response_contract']
    assert type(verdict) is dict and set(verdict)==set(contract['keys'])
    assert verdict['command']==contract['command']
    assert type(verdict['decisions']) is dict and set(verdict['decisions'])==set(contract['decision_slots'])
    for slot,row in verdict['decisions'].items():
        assert type(row) is dict
        allowed=view['parts'][slot]['return_contract']
        assert row.get('disposition') in allowed
        fields=allowed[row['disposition']]
        assert set(fields['required'])<=set(row)<=set(fields['required'])|set(fields['optional'])
        for key in ('reason','fixed_text'):
            if key in row:assert type(row[key]) is str and row[key].strip()
        if 'segment_sources_only' in row:assert row['segment_sources_only'] is True
        if 'relation' in row:assert row['relation'] in {'supported','refuted','contested','unresolved'}
        if 'limitations' in row:assert type(row['limitations']) is list and all(type(v) is str and v.strip() for v in row['limitations'])
    return verdict


def observe_roundtrips(monkeypatch, transport):
    from data_agent.llm.client import LLMClient
    from jsonschema import Draft7Validator
    rows = []
    observe = LLMClient._observe_response

    def parsed(client, response):
        row = rows[-1]
        assert not row.get('decoded'), 'One physical response must be observed once'
        expected = [row['wire_calls'][i] for i in sorted(row['wire_calls'])]
        assert len(response.tool_calls) == len(expected)
        offered = {t['function']['name']: t['function']['parameters'] for t in row['request'].get('tools', [])}
        errors = []
        for call, wire in zip(response.tool_calls, expected):
            assert (call.id, call.name, call.raw_arguments) == (wire['id'], wire['name'], wire['arguments'])
            assert call.arguments == json.loads(wire['arguments'])
            assert call.name in offered
            errors.extend(str(e) for e in Draft7Validator(offered[call.name]).iter_errors(call.arguments))
        assert response.text == row['wire_text']
        if row['request'].get('response_format') == {'type':'json_object'}:
            assert not row['request'].get('tools') and not response.tool_calls
            view = json.loads(row['request']['messages'][-1]['content'])
            try:validate_review_wire(view,response.text)
            except (AssertionError,ValueError,TypeError,KeyError) as exc:
                # Observation never intercepts an intentional invalid verdict;
                # the production review owner must see and reject its bytes.
                errors.append('review_return_contract:'+type(exc).__name__+':'+str(exc))
        row.update(decoded=True, schema_errors=errors)
        return observe(client, response)

    monkeypatch.setattr(LLMClient, '_observe_response', parsed)

    def wrapped(**kwargs):
        assert kwargs['num_retries'] == 0
        row = {'request':deepcopy({k:v for k,v in kwargs.items() if k not in {'api_key','api_base'}}),
               'wire_calls':{}, 'wire_text':'', 'fragments':0, 'decoded':False}
        rows.append(row)
        raw = transport(**kwargs)
        if not kwargs.get('stream'):
            message = raw.choices[0].message
            row['wire_text'] = message.content or ''
            row['wire_calls'] = {i:{'id':c.id,'name':c.function.name,'arguments':c.function.arguments}
                                 for i,c in enumerate(message.tool_calls or [])}
            return raw
        def stream():
            for chunk in raw:
                for choice in chunk.choices:
                    delta = choice.delta
                    row['wire_text'] += delta.content or ''
                    for item in delta.tool_calls or []:
                        wire = row['wire_calls'].setdefault(item.index or 0, {'id':'','name':'','arguments':''})
                        if item.id: wire['id'] = item.id
                        if item.function:
                            if item.function.name: wire['name'] = item.function.name
                            wire['arguments'] += item.function.arguments or ''
                            row['fragments'] += 1
                yield chunk
        return stream()
    return wrapped, rows


def assert_valid_roundtrips(rows):
    assert rows and all(row['decoded'] and not row['schema_errors'] for row in rows)
    assert any(row['request'].get('stream') and row['fragments'] > 1 for row in rows)
    assert any(len(row['wire_calls']) > 1 for row in rows)
    assert any(row['request'].get('response_format') == {'type':'json_object'} for row in rows)
    assert any(any(ord(c)>127 for c in row['wire_text'] + ''.join(w['arguments'] for w in row['wire_calls'].values())) for row in rows)


def read_review_document(response):
    from data_agent.agent.publication.contracts import ContractError, encode, strict_loads
    limit = 64000
    if not isinstance(response, str):
        return strict_loads(encode(response), max_bytes=limit)
    if len(response.encode('utf-8')) > limit:
        raise ContractError('protocol_size', '历史审核原件超过读取大小上限。')
    raw = response.strip()
    opener = '```json\r\n' if raw.startswith('```json\r\n') else '```json\n'
    if raw.startswith(opener) and raw.endswith('\n```'):
        raw = raw[len(opener):-len('\n```')]
    return strict_loads(raw, max_bytes=limit)
