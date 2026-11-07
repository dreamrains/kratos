"""Explicit primary-author spans; never choose a source by a matching value."""


def replace_spans(text, replacements):
    """Interleave exact authored ranges and typed runs in the original prose."""
    cursor, runs = 0, []
    for start, end, run in sorted(replacements, key=lambda item: item[0]):
        assert type(start) is int and type(end) is int and cursor <= start < end <= len(text)
        if cursor < start:
            runs.append({'text': text[cursor:start]})
        runs.append(run)
        cursor = end
    if cursor < len(text):
        runs.append({'text': text[cursor:]})
    return runs


def exact_ref(catalog, claim_id, path):
    refs = [key for key, item in catalog.items()
            if item['kind'] == 'quantity' and item.get('claim_id') == claim_id and item['path'] == path]
    assert len(refs) == 1, (claim_id, path)
    return refs[0]
