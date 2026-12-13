"""Hold back lines that are only a placeholder at the start and end of a mail text.

The model often drops such lines (for example a logo link), and they have no words
to rewrite. `split_edges` gives (head, body, tail); only the body goes to the model,
and `join_edges` puts head and tail back unchanged.
"""

from __future__ import annotations

import re

_PLACEHOLDER_LINE = re.compile(r"[ \t]*\{\{URL_\d+\}\}[ \t]*")


def _is_edge(line: str) -> bool:
    return not line.strip() or bool(_PLACEHOLDER_LINE.fullmatch(line))


def split_edges(text: str) -> tuple[str, str, str]:
    """Split into head, body and tail. Without such lines head and tail are empty."""
    lines = text.split("\n")
    start, end = 0, len(lines)
    while start < end and _is_edge(lines[start]):
        start += 1
    while end > start and _is_edge(lines[end - 1]):
        end -= 1
    if start == end:  # nothing but placeholders: keep the text as it is
        return "", text, ""
    head = "\n".join(lines[:start]) + "\n" if start else ""
    tail = "\n" + "\n".join(lines[end:]) if end < len(lines) else ""
    return head, "\n".join(lines[start:end]), tail


def join_edges(head: str, body: str, tail: str) -> str:
    return head + body + tail
