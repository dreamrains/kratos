"""Gate-1 evidence helpers (plan §3.4.4): measured on the actual dispatch view.

`claims` ≤20 条且占比 <20%，按与冻结门槛相同的 UTF-8 字节口径计算：
分子为 claims 数组的序列化字节，分母为审核用户消息正文的序列化字节。
"""


def gate1_numbers(view):
    from data_agent.agent.publication.contracts import encode
    message = encode(view).encode('utf-8')
    claims = encode({'claims': view.get('claims', [])}).encode('utf-8')
    return len(view.get('claims', [])), len(claims), len(message)


def assert_gate1(view, *, label=''):
    count, claims_bytes, message_bytes = gate1_numbers(view)
    assert count <= 20, (label, 'claims over bound', count)
    assert message_bytes and claims_bytes / message_bytes < 0.2, (
        label, 'claims share over fifth', claims_bytes, message_bytes)
    return count, claims_bytes, message_bytes
