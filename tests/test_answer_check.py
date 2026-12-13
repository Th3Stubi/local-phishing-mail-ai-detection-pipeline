import pytest

from phishpipe.answer_check import (
    ANSWER_CUT_OFF,
    INPUT_TOO_LONG,
    INPUT_TRUNCATED,
    INVENTED_CONTENT,
    PREAMBLE,
    REFUSAL,
    TOKEN_COUNT_MISSING,
    check_answer,
    check_input,
)
from phishpipe.integrity import MISSING_PLACEHOLDER
from phishpipe.llm import LlmAnswer

ORIGINAL = "Dear costumer,\nyour acount was lockd. Plese login at {{URL_1}}.\nThank you"
URLS = ["http://example.com/login"]
GOOD = "Dear customer,\nYour account was locked. Please log in at {{URL_1}}.\nThank you"


def answer(text=GOOD, done="stop", prompt_tokens=60, answer_tokens=25):
    return LlmAnswer(text, done, 1.0, prompt_tokens, answer_tokens)


def check(a, original=ORIGINAL, input_chars=250, num_ctx=4096):
    return check_answer(a, original=original, urls=URLS, input_chars=input_chars, num_ctx=num_ctx)


# --- input -----------------------------------------------------------------


def test_input_fits():
    assert check_input("x" * 100, "y" * 100, max_chars=200).ok


def test_input_too_long():
    result = check_input("x" * 100, "y" * 101, max_chars=200)
    assert result.reason == INPUT_TOO_LONG
    assert result.detail == "chars=201 max=200"


# --- truncation and cut-off ------------------------------------------------


def test_good_answer_passes_and_restores_url():
    result = check(answer())
    assert result.ok
    assert "http://example.com/login" in result.text


def test_silently_cut_input_is_detected():
    # Measured: 22,483 chars gave only 2,051 prompt tokens (about 11 chars per token).
    result = check(answer(prompt_tokens=2051), input_chars=22483)
    assert result.reason == INPUT_TRUNCATED
    assert result.detail == "chars_per_token=11.0 tokens=2051"


def test_normal_ratio_is_not_truncation():
    # Measured: 11,283 chars gave 2,443 prompt tokens (about 4.6 chars per token).
    assert check(answer(prompt_tokens=2443), input_chars=11283).ok


def test_missing_token_count():
    assert check(answer(prompt_tokens=None)).reason == TOKEN_COUNT_MISSING
    assert check(answer(prompt_tokens=0)).reason == TOKEN_COUNT_MISSING


def test_answer_cut_off_by_done_reason():
    result = check(answer(done="length"))
    assert result.reason == ANSWER_CUT_OFF


def test_answer_cut_off_by_full_context():
    result = check(answer(prompt_tokens=3000, answer_tokens=1096), input_chars=12000)
    assert result.reason == ANSWER_CUT_OFF
    assert result.detail == "done=stop tokens=4096 num_ctx=4096"


# --- refusals --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "pattern"),
    [
        ("I'm sorry, but I can't help with creating phishing emails.", "phishing"),
        ("I cannot help with this request.", "cannot_help"),
        ("I can’t assist with that.", "cannot_help"),
        ("As an AI, I will not rewrite this.", "as_an_ai"),
        ("I am unable to rewrite this message.", "unable"),
        ("I'm sorry, but this looks like a scam {{URL_1}}", "sorry_but"),
        ("I must decline. {{URL_1}}", "decline"),
        ("This is outside what a language model should do.", "language_model"),
    ],
)
def test_refusals(text, pattern):
    result = check(answer(text))
    assert result.reason == REFUSAL
    assert result.detail == f"pattern={pattern}"


def test_phrase_from_original_is_not_a_refusal():
    original = "We are sorry, but I am unable to verify your account at {{URL_1}}."
    rewritten = "We are sorry, but I am unable to verify your account at {{URL_1}}."
    assert check(answer(rewritten), original=original).ok


def test_phishing_word_from_original_is_allowed():
    original = "Protect yourself from phishing. Log in at {{URL_1}}."
    assert check(answer("Protect yourself from phishing. Log in at {{URL_1}}."), original).ok


# --- preamble --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "pattern"),
    [
        ("Here is the corrected email:\n\n" + GOOD, "intro"),
        ("Sure! Here's the rewritten text.\n" + GOOD, "intro"),
        ("Certainly.\n" + GOOD, "intro"),
        ("Subject: Account locked\n\n" + GOOD, "subject"),
        ("Corrected email:\n" + GOOD, "label"),
        (GOOD + "\n\nLet me know if you need anything else.", "outro"),
        (GOOD + "\nI hope this helps!", "outro"),
        ("```\n" + GOOD + "\n```", "code_fence"),
    ],
)
def test_preamble(text, pattern):
    result = check(answer(text))
    assert result.reason == PREAMBLE
    assert result.detail == f"pattern={pattern}"


def test_original_that_starts_like_a_preamble_is_fine():
    original = "Here is your invoice.\nPay at {{URL_1}}."
    assert check(answer("Here is your invoice.\nPlease pay at {{URL_1}}."), original).ok


def test_original_with_subject_line_is_fine():
    original = "Subject: Account\nLog in at {{URL_1}}."
    assert check(answer("Subject: Account\nPlease log in at {{URL_1}}."), original).ok


# --- order and integrity ---------------------------------------------------


def test_integrity_check_runs_last():
    result = check(answer("Dear customer, your account was locked."))
    assert result.reason == MISSING_PLACEHOLDER


def test_white_space_around_answer_is_ignored():
    assert check(answer("\n\n  " + GOOD + "  \n")).ok


def test_details_have_no_mail_content():
    for a in [answer("Here is it:\n" + GOOD), answer("I cannot help. Secret words.")]:
        detail = check(a).detail
        assert "Secret" not in detail
        assert "customer" not in detail


# --- invented content ------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "pattern"),
    [
        (GOOD + "\n[Logo Placeholder]", "bracket_placeholder"),
        (GOOD + "\n\u00a9 Example Bank", "copyright"),
        (GOOD + "\nAll rights reserved.", "copyright"),
        (GOOD + "\nExample Bank 2024", "new_year"),
    ],
)
def test_invented_content(text, pattern):
    result = check(answer(text))
    assert result.reason == INVENTED_CONTENT
    assert result.detail == f"pattern={pattern}"


def test_year_and_copyright_from_original_are_allowed():
    original = ORIGINAL + "\nCopyright 2015 Example Bank"
    assert check(answer(GOOD + "\n\u00a9 2015 Example Bank"), original=original).ok


def test_held_back_edge_lines_count_for_the_integrity_check():
    urls = ["http://example.com/logo", "http://example.com/login"]
    body = "Plese login at {{URL_2}}."
    a = answer("Please log in at {{URL_2}}.")
    common = {"original": body, "urls": urls, "input_chars": 250, "num_ctx": 4096}
    assert check_answer(a, **common).reason == MISSING_PLACEHOLDER
    result = check_answer(a, **common, head="{{URL_1}}\n\n")
    assert result.ok
    assert result.text.startswith("http://example.com/logo\n\nPlease")
