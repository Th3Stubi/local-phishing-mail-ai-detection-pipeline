"""Check that a mail text is long enough and written in English.

Placeholders are not counted as words. English is detected offline with lingua; a text
is rejected as not English only if lingua's confidence for English is below the limit.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from phishpipe.urls import PLACEHOLDER_RE

TOO_SHORT = "too_short"
NOT_ENGLISH = "not_english"

_WORD_RE = re.compile(r"[^\W\d_]+")
# Very common English words; their share is logged as a second, simple opinion.
_ENGLISH_WORDS = frozenset(
    "the a an and or to of in on for with is are was be been your you we our us this that "
    "it by from at as have has will can not please if account click here".split()
)

_detector = None


def words(text: str) -> list[str]:
    return _WORD_RE.findall(PLACEHOLDER_RE.sub(" ", text))


def english_word_share(text: str) -> float:
    found = [w.lower() for w in words(text)]
    return sum(w in _ENGLISH_WORDS for w in found) / len(found) if found else 0.0


def lingua_english_confidence(text: str) -> float:
    global _detector
    try:
        from lingua import Language, LanguageDetectorBuilder
    except ImportError as e:
        raise ImportError("the Q0 language filter needs lingua: pip install -e .[lang]") from e
    if _detector is None:
        _detector = LanguageDetectorBuilder.from_all_languages().build()
    return _detector.compute_language_confidence(text, Language.ENGLISH)


def check_language(
    text: str,
    min_words: int,
    min_confidence: float,
    english_confidence: Callable[[str], float] = lingua_english_confidence,
) -> tuple[str | None, str]:
    """Return (reason, detail), or (None, "") if the text passes. Detail has numbers only."""
    count = len(words(text))
    if count < min_words:
        return TOO_SHORT, f"words={count}"
    confidence = english_confidence(PLACEHOLDER_RE.sub(" ", text))
    if confidence < min_confidence:
        share = english_word_share(text)
        return NOT_ENGLISH, f"confidence={confidence:.2f} share={share:.2f} words={count}"
    return None, ""
