"""Explicit fixed verdict authoring, without evidence or coverage authority."""
from copy import deepcopy


def live_verdict(request):
    from data_agent.agent.publication.review_contract import PROTOCOL
    return (request.get('wire_protocol')==PROTOCOL
            or request.get('protocol')==PROTOCOL)


def segment_verdict(row):
    keep=('disposition','reason','relation','limitations')
    verdict={key:deepcopy(row[key]) for key in keep if key in row}
    if verdict.get('disposition')=='correct':
        verdict.update(disposition='fix',fixed_text=row['text'])
    elif verdict.get('disposition') in {'reject','unassessed'}:
        verdict['disposition']='gap'
    return verdict
