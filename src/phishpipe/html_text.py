"""Turn the HTML of an email into plain text with URL placeholders.

Only the Python standard library is used (html.parser).

Rules:
- Text inside <head>, <script>, <style>, <noscript> and <template> is dropped.
- Block tags (p, div, br, tr, li, h1-h6, ...) start a new line.
- Entities (&amp;, &nbsp;, &#39;, ...) are decoded. Runs of white space become one space.
- Images are dropped (also their alt text).
- Hidden text (for example display:none) is kept for now.
- A link <a href="TARGET">TEXT</a> becomes "TEXT (TARGET)". If TEXT is empty or the
  same as TARGET, it becomes just "TARGET". So a link text that shows one URL while
  the target is another keeps both URLs.
- Targets that start with "#", "mailto:", "javascript:" or "tel:" are not URLs:
  only the link text is kept.

All URLs (link targets and URLs in the visible text) are replaced by {{URL_1}},
{{URL_2}}, ... in the order they appear in the text.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

from phishpipe.urls import PLACEHOLDER_RE, PlaceholderConflictError, make_placeholder, mask_urls

_SKIP_TAGS = {"head", "script", "style", "noscript", "template", "title"}
_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "center", "dd", "div", "dl", "dt",
    "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "ol", "p",
    "pre", "section", "table", "tbody", "thead", "tfoot", "tr", "ul",
}
_CELL_TAGS = {"td", "th"}
_NOT_URL_PREFIXES = ("#", "mailto:", "javascript:", "tel:")

# Marker for a link target while parsing. NUL never stays in the text (see handle_data).
_MARK = "\x00"
_MARK_RE = re.compile(r"\x00(\d+)\x00")
_TOKEN_RE = re.compile(PLACEHOLDER_RE.pattern + r"|" + _MARK_RE.pattern)


def _is_url_target(href: str) -> bool:
    return bool(href) and not href.lower().startswith(_NOT_URL_PREFIXES)


class _TextBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.targets: list[str] = []
        self._skip_depth = 0
        self._link_start: int | None = None
        self._link_href = ""

    # --- tags -------------------------------------------------------------
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self._skip_depth = 0  # a <head> or <title> that is never closed ends here
            return
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "a":
            self._close_link()  # an <a> inside an open <a> ends the first one
            self._link_start = len(self.out)
            self._link_href = (dict(attrs).get("href") or "").strip()
        elif tag in _BLOCK_TAGS:
            self.out.append("\n")
        elif tag in _CELL_TAGS:
            self.out.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # <br/>, <hr/>, <a .../>: same as a start tag, plus the end for <a/>.
        self.handle_starttag(tag, attrs)
        if tag == "a":
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "a":
            self._close_link()
        elif tag in _BLOCK_TAGS:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        self.out.append(re.sub(r"\s+", " ", data.replace(_MARK, "")))

    def close(self) -> None:
        super().close()
        self._close_link()  # <a> that is never closed

    # --- links ------------------------------------------------------------
    def _close_link(self) -> None:
        if self._link_start is None:
            return
        start, href = self._link_start, self._link_href
        self._link_start, self._link_href = None, ""
        if not _is_url_target(href):
            return  # keep only the link text, which is already in self.out
        link_text = "".join(self.out[start:])
        self.targets.append(href)
        marker = f"{_MARK}{len(self.targets)}{_MARK}"
        inner = link_text.strip()
        lead = link_text[: len(link_text) - len(link_text.lstrip())]
        trail = link_text[len(link_text.rstrip()) :]
        if not inner or inner == href:
            # The space keeps the marker apart from a URL right before it.
            middle = f" {marker}"
        else:
            middle = f"{inner} ({marker})"
        # White space at the edges of the link text stays outside the link.
        self.out[start:] = [lead, middle, trail]


def _tidy(text: str) -> str:
    lines = [re.sub(r"[^\S\n]+", " ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_text(html: str) -> tuple[str, list[str]]:
    """Return the text with URL placeholders and the list of URLs (in text order).

    Raises PlaceholderConflictError if the text already contains a URL placeholder.
    """
    builder = _TextBuilder()
    builder.feed(html)
    builder.close()
    text = _tidy("".join(builder.out))

    if PLACEHOLDER_RE.search(text):
        raise PlaceholderConflictError("text already contains a URL placeholder")

    # URLs in the visible text get placeholders first; the markers are not touched.
    text, text_urls = mask_urls(text)

    # Number all URLs again in the order they appear.
    urls: list[str] = []

    def renumber(match: re.Match) -> str:
        if match.group(1) is not None:
            urls.append(text_urls[int(match.group(1)) - 1])
        else:
            urls.append(builder.targets[int(match.group(2)) - 1])
        return make_placeholder(len(urls))

    return _TOKEN_RE.sub(renumber, text), urls
