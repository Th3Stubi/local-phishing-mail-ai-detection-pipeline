from email import message_from_bytes, message_from_string
from pathlib import Path

from phishpipe.mail_text import SOURCE_HTML, SOURCE_PLAIN, extract_mail_text, has_text

FIXTURES = Path(__file__).parent / "fixtures"

HEAD = (
    "From: Sender <sender@example.com>\n"
    "To: Recipient <recipient@example.com>\n"
    "Subject: Test\n"
    "Date: Tue, 03 Mar 2015 10:00:00 +0000\n"
    "MIME-Version: 1.0\n"
)


def load(name: str):
    return message_from_bytes((FIXTURES / name).read_bytes())


def alternative(plain: str, html: str):
    raw = (
        HEAD + 'Content-Type: multipart/alternative; boundary="B"\n\n'
        "--B\nContent-Type: text/plain; charset=us-ascii\n\n" + plain + "\n"
        "--B\nContent-Type: text/html; charset=us-ascii\n\n" + html + "\n"
        "--B--\n"
    )
    return message_from_string(raw)


def test_html_is_preferred_over_plain():
    result = extract_mail_text(load("multipart_alternative.eml"))
    assert result is not None
    assert result.source == SOURCE_HTML
    assert result.text == "Html version link ({{URL_1}})"
    assert result.urls == ["http://example.com/html"]


def test_html_only():
    result = extract_mail_text(load("html_only.eml"))
    assert result is not None
    assert result.source == SOURCE_HTML
    assert result.text == "Click here ({{URL_1}})."


def test_plain_only():
    result = extract_mail_text(load("plain_urls.eml"))
    assert result is not None
    assert result.source == SOURCE_PLAIN
    assert result.text.startswith("Dear customer,")
    assert "{{URL_1}}" in result.text
    assert "https://secure.example.com/login" in result.urls


def test_image_only_html_falls_back_to_plain():
    msg = alternative(
        "Please check your account at http://example.com/check",
        '<html><body><a href="http://example.com/check"><img src="b.png"></a></body></html>',
    )
    result = extract_mail_text(msg)
    assert result is not None
    assert result.source == SOURCE_PLAIN
    assert result.text == "Please check your account at {{URL_1}}"


def test_no_text_anywhere_gives_none():
    msg = alternative("   ", "<html><body><img src='b.png'></body></html>")
    assert extract_mail_text(msg) is None


def test_html_attachment_is_not_used():
    raw = (
        HEAD + 'Content-Type: multipart/mixed; boundary="B"\n\n'
        "--B\nContent-Type: text/plain; charset=us-ascii\n\nPlain body text\n"
        "--B\nContent-Type: text/html\n"
        'Content-Disposition: attachment; filename="page.html"\n\n'
        "<p>Attached page</p>\n"
        "--B--\n"
    )
    result = extract_mail_text(message_from_string(raw))
    assert result is not None
    assert result.source == SOURCE_PLAIN
    assert result.text == "Plain body text"


def test_plain_line_endings_are_normalized():
    raw = HEAD + "Content-Type: text/plain; charset=us-ascii\n\nLine one\r\nLine two\r\n"
    result = extract_mail_text(message_from_string(raw))
    assert result is not None
    assert result.text == "Line one\nLine two"


def test_has_text():
    assert has_text("Hello {{URL_1}}")
    assert not has_text("{{URL_1}} {{URL_2}}")
    assert not has_text("  ... ")
