"""Conservative local negation handling for deterministic keyword rules.

This is not intent inference. Ambiguous wording still matches; only explicit
local prohibitions remove keywords from a deterministic rule.
"""
from __future__ import annotations

import re


_NEGATION = re.compile(
    r"不要|不得|不做|不作|不能(?!排除|否认)|不应|不支持|不输出|不解释|不把|"
    r"不需要|无需|无须|避免|禁止|并非|不是|"
    r"不读|不读取|别读|别读取|不算|不计算|不分析|不统计|不预测|不估算|"
    r"\b(?:do not|don't|must not|should not|cannot|without|avoid|no|not)\b",
    re.IGNORECASE,
)
_BOUNDARY = re.compile(r"[，,、。；;！？!?\n]|但是|然而|\b(?:but|however)\b", re.IGNORECASE)
HISTORICAL_DEMONSTRATIVE = r'那(?:一)?[项份个笔单组]'
QUOTED_HISTORY_NAME = (r'“([^”\r\n]{1,64})”|‘([^’\r\n]{1,64})’|「([^」\r\n]{1,64})」|'
                       r'『([^』\r\n]{1,64})』|"([^"\r\n]{1,64})"|\'([^\'\r\n]{1,64})\'')


def reference_terms(text):
    return {word[i:i + 4] for word in re.findall(r'\w{4,}', text.casefold())
            for i in range(len(word) - 3)}


def literal_business_title(text):
    match = re.match(r'\s*([^,，。.!！？?;；:：\r\n]+)', text)
    title = match[1].strip() if match else ''
    return match if len(title) >= 3 and title.isalnum() else None


def history_operand(label_pattern):
    return r'[“‘「『"\']?' + label_pattern + r'[”’」』"\']?'


def history_action(operand_pattern):
    """The operand supplies the historical subject of these actions."""
    return r'(?:继续|回到|沿用)\s*(?:' + operand_pattern + r')'

def affirmative_directive(clause: str) -> bool:
    """A complete literal directive must not shed an explicit prohibition."""
    return not (_NEGATION.search(clause) or re.match(r'(?:请\s*)?(?:先)?(?:别|不用|无须)', clause))


def affirmative_operation(prefix: str, operation: str) -> bool:
    """Keep an operation's negation on its own side of a contrast."""
    contrasts = [match.end() for match in _BOUNDARY.finditer(prefix) if match[0].isalnum()]
    if contrasts:
        prefix = prefix[contrasts[-1]:]
    if re.search(r'(?:但(?:是)?|然而|不过|并(?:且)?(?:允许|可以|可))\s*(?:(?:可以|可|允许|请|先|要|仅|只)\s*)*$', prefix):
        prefix = ''
    return not prefix.rstrip().endswith('不') and affirmative_directive(prefix + operation)



def operation_segments(clause: str, *, literal_operand: str, clause_boundaries: bool = False):
    """Locate later operations without cutting known or quoted identities.

    Offsets keep the complete preceding negation/contrast available to the
    existing operation predicate. They do not rewrite a request or its duties.
    """
    quoted=r'`[^`\r\n]*`|“[^”\r\n]*”|「[^」\r\n]*」|"[^"\r\n]*"'
    boundary = r'[，,。；;！？!?\r\n]+' if clause_boundaries else r'(?:但是|但|然而|不过|并且|并|而且|而|but|however)'
    pattern=re.compile(r'(?P<quoted>'+quoted+r')|(?P<literal>'+literal_operand+r')|(?P<next>'
        +boundary+r')',re.IGNORECASE)
    offsets=[0,*[m.start() for m in pattern.finditer(clause)
                  if m.lastgroup=='next' and m.start()>0],len(clause)]
    return list(zip(offsets,offsets[1:]))

def has_affirmative_keyword(text: str, keywords) -> bool:
    for keyword in keywords:
        pattern = re.escape(keyword)
        if keyword.isascii() and keyword[0].isalpha():
            pattern = r"\b" + pattern + r"\b"
        for match in re.finditer(pattern, text, re.IGNORECASE):
            prefix = _BOUNDARY.split(text[:match.start()])[-1][-60:]
            negations = list(_NEGATION.finditer(prefix))
            # 紧邻前缀的“不/没/无”在分句截断后仍构成否定（如“不预测”）。
            immediately_preceded = (
                match.start() > 0 and text[match.start() - 1] in "不没无"
            )
            if immediately_preceded and not negations:
                negations = ["immediate"]
            # Double negation is ambiguous, so retain the safety gate.
            if len(negations) != 1:
                return True
    return False


def keyword_negation_state(text: str, keyword: str) -> str:
    """Tri-state presence of one keyword: affirmative / negated / ambiguous / absent.

    Unlike ``has_affirmative_keyword`` (a boolean safety gate where ambiguity
    counts as present), this reports the actual state so intent routing can
    defer genuinely contradictory input to the semantic layer instead of
    forcing a confident label.
    """
    pattern = re.escape(keyword)
    if keyword.isascii() and keyword[0].isalpha():
        pattern = r"\b" + pattern + r"\b"
    for match in re.finditer(pattern, text, re.IGNORECASE):
        prefix = _BOUNDARY.split(text[:match.start()])[-1][-60:]
        negations = list(_NEGATION.finditer(prefix))
        if len(negations) == 1:
            return "negated"
        if len(negations) > 1:
            return "ambiguous"
        return "affirmative"
    return "absent"


def keyword_group_state(text: str, keywords) -> str:
    """Aggregate tri-state over a keyword group.

    Precedence: affirmative > ambiguous > negated > absent. A single
    affirmative occurrence is enough to treat the request as present; any
    ambiguous occurrence without an affirmative one defers rather than
    guessing.
    """
    states = [keyword_negation_state(text, keyword) for keyword in keywords]
    if "affirmative" in states:
        return "affirmative"
    if "ambiguous" in states:
        return "ambiguous"
    if "negated" in states:
        return "negated"
    return "absent"
