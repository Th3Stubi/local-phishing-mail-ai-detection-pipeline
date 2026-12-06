"""Check a rewritten mail text: real text, every placeholder exactly once, no new URLs.

Placeholders may change order. A failed check gives a reason (constants below)
and a detail with numbers only, so it is safe for logs.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from phishpipe.mail_text import has_text
from phishpipe.urls import PLACEHOLDER_RE, make_placeholder, mask_urls, unmask_urls

EMPTY_TEXT = "empty_text"
MALFORMED_PLACEHOLDER = "malformed_placeholder"
UNKNOWN_PLACEHOLDER = "unknown_placeholder"
DUPLICATE_PLACEHOLDER = "duplicate_placeholder"
MISSING_PLACEHOLDER = "missing_placeholder"
EXTRA_URL = "extra_url"
URL_MISMATCH = "url_mismatch"

# Anything that looks like a broken placeholder: {URL_1}, {{ URL_1 }}, [URL_1], url_1, ...
_PLACEHOLDER_LIKE_RE = re.compile(r"URL_\d+", re.IGNORECASE)


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    reason: str | None = None  # None if ok
    detail: str = ""  # numbers only, safe for logs
    text: str | None = None  # text with the original URLs put back, only if ok


def _fail(reason: str, detail: str = "") -> CheckResult:
    return CheckResult(ok=False, reason=reason, detail=detail)


def check_rewrite(rewritten: str, urls: list[str]) -> CheckResult:
    """Check a rewritten text that should use the placeholders for `urls`.

    `urls` is the list from masking the original: urls[0] belongs to {{URL_1}}.
    """
    if not has_text(rewritten):
        return _fail(EMPTY_TEXT)

    found = [m for m in PLACEHOLDER_RE.finditer(rewritten)]

    # Well formed: exactly "{{URL_<n>}}" with n written without leading zeros.
    bad = [m for m in found if m.group() != make_placeholder(int(m.group(1)))]
    rest = PLACEHOLDER_RE.sub(" ", rewritten)
    leftovers = _PLACEHOLDER_LIKE_RE.findall(rest)
    if bad or leftovers:
        return _fail(MALFORMED_PLACEHOLDER, f"count={len(bad) + len(leftovers)}")

    counts = Counter(int(m.group(1)) for m in found)
    expected = set(range(1, len(urls) + 1))

    unknown = sorted(n for n in counts if n not in expected)
    if unknown:
        return _fail(UNKNOWN_PLACEHOLDER, f"numbers={unknown} expected=1..{len(urls)}")

    duplicates = sorted(n for n, c in counts.items() if c > 1)
    if duplicates:
        return _fail(DUPLICATE_PLACEHOLDER, f"numbers={duplicates}")

    missing = sorted(expected - set(counts))
    if missing:
        return _fail(MISSING_PLACEHOLDER, f"numbers={missing} expected=1..{len(urls)}")

    _, new_urls = mask_urls(rest)
    if new_urls:
        return _fail(EXTRA_URL, f"count={len(new_urls)}")

    restored = unmask_urls(rewritten, urls)
    if PLACEHOLDER_RE.search(restored) or not _contains_all(restored, urls):
        return _fail(URL_MISMATCH)

    return CheckResult(ok=True, text=restored)


def _contains_all(text: str, urls: list[str]) -> bool:
    """Every URL occurs in the text at least as often as in the list."""
    return all(text.count(url) >= n for url, n in Counter(urls).items())
