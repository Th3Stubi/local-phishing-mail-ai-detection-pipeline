import pytest

from phishpipe.language import (
    NOT_ENGLISH,
    TOO_SHORT,
    check_language,
    english_word_share,
    words,
)

ENGLISH = "Dear customer, your account was locked. Please log in at {{URL_1}} to unlock it."
GERMAN = "Sehr geehrter Kunde, Ihr Konto wurde gesperrt. Bitte melden Sie sich unter {{URL_1}}."


def test_placeholders_and_numbers_are_not_words():
    assert words("Pay 100 at {{URL_1}} now") == ["Pay", "at", "now"]


def test_english_word_share():
    assert english_word_share(ENGLISH) > 0.2
    assert english_word_share(GERMAN) == 0.0
    assert english_word_share("{{URL_1}}") == 0.0


def test_too_short():
    assert check_language("Click {{URL_1}} now", 10, 0.5, lambda t: 1.0) == (TOO_SHORT, "words=2")


def test_english_passes_and_model_sees_no_placeholders():
    seen = []

    def confidence(text):
        seen.append(text)
        return 0.9

    assert check_language(ENGLISH, 5, 0.5, confidence) == (None, "")
    assert "{{URL_1}}" not in seen[0]


def test_not_english():
    reason, detail = check_language(GERMAN, 5, 0.5, lambda t: 0.02)
    assert reason == NOT_ENGLISH
    assert detail == "confidence=0.02 share=0.00 words=12"


def test_real_lingua_if_installed():
    pytest.importorskip("lingua")
    from phishpipe.language import lingua_english_confidence

    assert lingua_english_confidence(ENGLISH) > 0.5
    assert lingua_english_confidence(GERMAN) < 0.5
