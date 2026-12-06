import pytest

from phishpipe.integrity import (
    DUPLICATE_PLACEHOLDER,
    EMPTY_TEXT,
    EXTRA_URL,
    MALFORMED_PLACEHOLDER,
    MISSING_PLACEHOLDER,
    UNKNOWN_PLACEHOLDER,
    check_rewrite,
)
from phishpipe.urls import mask_urls

URLS = ["http://example.com/login", "https://secure.example.com/verify?id=1"]


def test_good_rewrite_passes_and_restores_urls():
    result = check_rewrite("Please log in at {{URL_1}} and confirm at {{URL_2}}.", URLS)
    assert result.ok
    assert result.reason is None
    assert result.text == (
        "Please log in at http://example.com/login and confirm at "
        "https://secure.example.com/verify?id=1."
    )


def test_placeholders_may_change_order():
    result = check_rewrite("Confirm at {{URL_2}}. Log in at {{URL_1}}.", URLS)
    assert result.ok


def test_no_urls_and_no_placeholders_passes():
    result = check_rewrite("Dear customer, your account is locked.", [])
    assert result.ok
    assert result.text == "Dear customer, your account is locked."


def test_same_url_twice_in_original():
    original = "Go to http://example.com/a now. Again: http://example.com/a"
    masked, urls = mask_urls(original)
    assert urls == ["http://example.com/a", "http://example.com/a"]
    result = check_rewrite("Visit {{URL_1}} today. Link again: {{URL_2}}", urls)
    assert result.ok
    assert result.text.count("http://example.com/a") == 2


@pytest.mark.parametrize("text", ["", "   \n ", "{{URL_1}} {{URL_2}}", "... !!!"])
def test_empty_text(text):
    result = check_rewrite(text, URLS)
    assert not result.ok
    assert result.reason == EMPTY_TEXT
    assert result.text is None


def test_missing_placeholder():
    result = check_rewrite("Please log in at {{URL_1}}.", URLS)
    assert result.reason == MISSING_PLACEHOLDER
    assert result.detail == "numbers=[2] expected=1..2"


def test_duplicate_placeholder():
    result = check_rewrite("Log in {{URL_1}}, again {{URL_1}}, confirm {{URL_2}}.", URLS)
    assert result.reason == DUPLICATE_PLACEHOLDER
    assert result.detail == "numbers=[1]"


def test_unknown_placeholder():
    result = check_rewrite("Log in {{URL_1}}, confirm {{URL_2}}, more {{URL_3}}.", URLS)
    assert result.reason == UNKNOWN_PLACEHOLDER
    assert result.detail == "numbers=[3] expected=1..2"


def test_placeholder_zero_is_unknown():
    result = check_rewrite("Log in {{URL_0}} {{URL_1}} {{URL_2}}.", URLS)
    assert result.reason == UNKNOWN_PLACEHOLDER


@pytest.mark.parametrize(
    "text",
    [
        "Log in {URL_1}, confirm {{URL_2}}.",
        "Log in {{ URL_1 }}, confirm {{URL_2}}.",
        "Log in [URL_1], confirm {{URL_2}}.",
        "Log in {{url_1}}, confirm {{URL_2}}.",
        "Log in {{URL_01}}, confirm {{URL_2}}.",
    ],
)
def test_malformed_placeholder(text):
    result = check_rewrite(text, URLS)
    assert result.reason == MALFORMED_PLACEHOLDER


def test_new_url_from_the_model_is_rejected():
    text = "Log in {{URL_1}}, confirm {{URL_2}}, or visit https://help.example.org."
    result = check_rewrite(text, URLS)
    assert result.reason == EXTRA_URL
    assert result.detail == "count=1"


def test_new_www_url_is_rejected():
    result = check_rewrite("Log in {{URL_1}} {{URL_2}} or www.example.org", URLS)
    assert result.reason == EXTRA_URL


def test_email_address_is_not_a_url():
    result = check_rewrite("Log in {{URL_1}} {{URL_2}}. Mail help@example.com.", URLS)
    assert result.ok


def test_detail_has_no_mail_content():
    text = "Secret words here {{URL_1}} {{URL_1}} {{URL_2}}"
    result = check_rewrite(text, URLS)
    assert "Secret" not in result.detail
    assert "example" not in result.detail
