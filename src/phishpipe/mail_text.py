"""Pick the mail text of an email and hide its URLs behind placeholders.

The HTML part (as text) is preferred, text/plain is the fallback.
No usable text gives None (reason NO_TEXT).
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
