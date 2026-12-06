"""Pick the mail text of an email and hide its URLs behind placeholders.

Rule: the HTML part is preferred, because it is the part a
mail program shows (RFC 2046: the last alternative is the preferred one).
- The email has an HTML part with text: use the HTML, turned into text.
- Otherwise: use the text/plain part, if it has text.
- Otherwise: no mail text. The caller logs the reason NO_TEXT and skips the mail.

"Has text" means: at least one letter or digit outside the URL placeholders.
So an HTML mail that is only an image with a link counts as empty.

The result says which part was used (source "html" or "plain"). Q0, Q1 and Q2 of
one mail use the same text, so they always share the source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from email.message import Message

from phishpipe.html_text import html_to_text
from phishpipe.message_text import get_html, get_plain_text
from phishpipe.urls import PLACEHOLDER_RE, mask_urls

NO_TEXT = "no_text"
SOURCE_HTML = "html"
SOURCE_PLAIN = "plain"


@dataclass(frozen=True)
class MailText:
    text: str  # mail text with {{URL_n}} placeholders
    urls: list[str]  # original URLs, urls[0] belongs to {{URL_1}}
    source: str  # SOURCE_HTML or SOURCE_PLAIN


def has_text(text: str) -> bool:
    """True if the text has a letter or digit outside the URL placeholders."""
    return re.search(r"\w", PLACEHOLDER_RE.sub("", text)) is not None


def extract_mail_text(msg: Message) -> MailText | None:
    """Return the masked mail text, or None if the email has no usable text.

    Raises urls.PlaceholderConflictError if the text already contains a placeholder.
    """
    html = get_html(msg)
    if html is not None:
        text, urls = html_to_text(html)
        if has_text(text):
            return MailText(text, urls, SOURCE_HTML)

    plain = get_plain_text(msg)
    if plain is not None:
        text, urls = mask_urls(plain.replace("\r\n", "\n").strip())
        if has_text(text):
            return MailText(text, urls, SOURCE_PLAIN)

    return None
