"""Read captured JSON envelopes as data, without reviewing or publishing them.

No live admission, verdict execution, source selection or coverage settlement is
available here. Current requests always use audit/live_review.
"""
from .contracts import ContractError, encode, strict_loads


def read_review_document(response):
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
