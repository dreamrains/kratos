"""Literal history navigation only; no phrase grants permission or selects a task."""
from __future__ import annotations

import re


QUOTED_HISTORY_NAME = (r'“([^”\r\n]{1,64})”|‘([^’\r\n]{1,64})’|「([^」\r\n]{1,64})」|'
                       r'『([^』\r\n]{1,64})』|"([^"\r\n]{1,64})"|\'([^\'\r\n]{1,64})\'')


def reference_terms(text):
    return {word[i:i + 4] for word in re.findall(r'\w{4,}', text.casefold())
            for i in range(len(word) - 3)}


def literal_business_title(text):
    match = re.match(r'\s*([^,，。.!！？?;；:：\r\n]+)', text)
    title = match[1].strip() if match else ''
    return match if title else None
