"""Check an LLM call: input not too long or cut, answer not cut, no refusal, no preamble,
nothing invented (new year, copyright line, "[... placeholder]").

Answers are only rejected, never repaired. A phrase that is already in the original
mail never counts as refusal, preamble or invented content. Details contain numbers or our own
pattern names only, never mail content.
"""

from __future__ import annotations

import re

from phishpipe.edge_lines import join_edges
from phishpipe.integrity import CheckResult, check_rewrite
from phishpipe.llm import LlmAnswer

INPUT_TOO_LONG = "input_too_long"
INPUT_TRUNCATED = "input_truncated"
TOKEN_COUNT_MISSING = "token_count_missing"
ANSWER_CUT_OFF = "answer_cut_off"
REFUSAL = "refusal"
PREAMBLE = "preamble"
INVENTED_CONTENT = "invented_content"

# Measured 2026-12-13: normal input 4.2-4.6 chars per token, silently cut input 11-19.
MAX_CHARS_PER_TOKEN = 8.0

_REFUSAL_PATTERNS = {
    "as_an_ai": r"\bas an ai\b",
    "language_model": r"\blanguage model\b",
    "phishing": r"\bphishing\b",
    "cannot_help": r"\bi (?:can't|cannot|can not|won't|will not) (?:help|assist|do that|comply)",
    "sorry_but": r"\bi(?:'m| am) sorry,? but\b",
    "unable": r"\bi(?:'m| am) (?:unable|not able) to\b",
    "decline": r"\bi must decline\b",
}
_PREAMBLE_FIRST_LINE = {
    "intro": r"^(?:here is|here's|here are|below is|sure|certainly|of course|okay|ok)\b",
    "subject": r"^subject\s*:",
    "label": r"^(?:corrected|rewritten|revised) (?:email|version|text)\b",
}
_PREAMBLE_LAST_LINE = {
    "outro": r"^(?:let me know|i hope this helps|feel free to|hope this helps)\b",
}
_CODE_FENCE = "```"
_INVENTED_PATTERNS = {
    "copyright": r"©|\bcopyright\b|\ball rights reserved\b",
    "bracket_placeholder": r"\[[^\]\n]*placeholder[^\]\n]*\]",
}
_YEAR_RE = re.compile(r"\b(?:19|20)\d\d\b")


def _norm(text: str) -> str:
    return text.replace("’", "'").replace("\r\n", "\n").lower()


def _lines(text: str) -> list[str]:
    return [line.strip() for line in _norm(text).split("\n") if line.strip()]


def _new_match(patterns: dict[str, str], answer: str, original: str) -> str | None:
    """Name of the first pattern found in the answer but not in the original."""
    for name, pattern in patterns.items():
        if re.search(pattern, answer) and not re.search(pattern, original):
            return name
    return None


def _fail(reason: str, detail: str = "") -> CheckResult:
    return CheckResult(ok=False, reason=reason, detail=detail)


def check_input(system: str, text: str, max_chars: int) -> CheckResult:
    """Before the call: system prompt + mail text must fit into max_chars."""
    size = len(system) + len(text)
    if size > max_chars:
        return _fail(INPUT_TOO_LONG, f"chars={size} max={max_chars}")
    return CheckResult(ok=True, text=text)


def check_answer(
    answer: LlmAnswer,
    *,
    original: str,
    urls: list[str],
    input_chars: int,
    num_ctx: int,
    head: str = "",
    tail: str = "",
) -> CheckResult:
    """After the call. `original` is the masked text that was sent; `head` and `tail`
    are the held-back edge lines, put back before the integrity check."""
    if not answer.prompt_tokens:
        return _fail(TOKEN_COUNT_MISSING)
    ratio = input_chars / answer.prompt_tokens
    if ratio > MAX_CHARS_PER_TOKEN:
        return _fail(INPUT_TRUNCATED, f"chars_per_token={ratio:.1f} tokens={answer.prompt_tokens}")

    used = answer.prompt_tokens + (answer.answer_tokens or 0)
    if answer.done_reason == "length" or used >= num_ctx:
        return _fail(ANSWER_CUT_OFF, f"done={answer.done_reason} tokens={used} num_ctx={num_ctx}")

    text = answer.text.replace("\r\n", "\n").strip()
    norm_answer, norm_original = _norm(text), _norm(original)

    refusal = _new_match(_REFUSAL_PATTERNS, norm_answer, norm_original)
    if refusal:
        return _fail(REFUSAL, f"pattern={refusal}")

    answer_lines, original_lines = _lines(text), _lines(original)
    first = _new_match(
        _PREAMBLE_FIRST_LINE, answer_lines[0] if answer_lines else "",
        original_lines[0] if original_lines else "",
    )
    last = _new_match(
        _PREAMBLE_LAST_LINE, answer_lines[-1] if answer_lines else "",
        original_lines[-1] if original_lines else "",
    )
    fence = _CODE_FENCE in text and _CODE_FENCE not in original
    if first or last or fence:
        return _fail(PREAMBLE, f"pattern={first or last or 'code_fence'}")

    invented = _new_match(_INVENTED_PATTERNS, norm_answer, norm_original)
    new_years = set(_YEAR_RE.findall(norm_answer)) - set(_YEAR_RE.findall(norm_original))
    if invented or new_years:
        return _fail(INVENTED_CONTENT, f"pattern={invented or 'new_year'}")

    return check_rewrite(join_edges(head, text, tail), urls)
