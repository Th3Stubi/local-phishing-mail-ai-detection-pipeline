import pytest

from phishpipe.html_text import html_to_text
from phishpipe.urls import PlaceholderConflictError, unmask_urls


def test_simple_link_text_and_target():
    text, urls = html_to_text('<p>Click <a href="http://example.com/x">here</a>.</p>')
    assert text == "Click here ({{URL_1}})."
    assert urls == ["http://example.com/x"]


def test_link_text_same_as_target_appears_once():
    html = '<a href="https://secure.example.com/login">https://secure.example.com/login</a>'
    text, urls = html_to_text(html)
    assert text == "{{URL_1}}"
    assert urls == ["https://secure.example.com/login"]


def test_deceptive_link_keeps_both_urls_in_order():
    html = '<a href="http://evil.example.net/a">https://bank.example.com</a>'
    text, urls = html_to_text(html)
    assert text == "{{URL_1}} ({{URL_2}})"
    assert urls == ["https://bank.example.com", "http://evil.example.net/a"]


def test_image_link_without_text_gives_only_placeholder():
    html = 'Look: <a href="http://example.com/img"><img src="x.gif" alt="Logo"></a> end'
    text, urls = html_to_text(html)
    assert text == "Look: {{URL_1}} end"
    assert urls == ["http://example.com/img"]


def test_urls_in_visible_text_and_links_are_numbered_by_position():
    html = (
        "<p>First www.example.com/one</p>"
        '<p><a href="http://example.com/two">Second</a></p>'
        "<p>Third http://example.com/three</p>"
    )
    text, urls = html_to_text(html)
    assert text == "First {{URL_1}}\n\nSecond ({{URL_2}})\n\nThird {{URL_3}}"
    assert urls == [
        "www.example.com/one",
        "http://example.com/two",
        "http://example.com/three",
    ]


def test_url_text_right_before_image_link_stays_separate():
    html = 'see http://example.com/a<a href="http://example.com/b"><img src="i"></a>'
    text, urls = html_to_text(html)
    assert text == "see {{URL_1}} {{URL_2}}"
    assert urls == ["http://example.com/a", "http://example.com/b"]


def test_target_with_space_and_query_is_kept_exactly():
    href = "http://example.com/a b?x=1&amp;y=2"
    text, urls = html_to_text(f'<a href="{href}">go</a>')
    assert text == "go ({{URL_1}})"
    assert urls == ["http://example.com/a b?x=1&y=2"]


@pytest.mark.parametrize(
    "href", ["#top", "mailto:help@example.com", "javascript:void(0)", "tel:123", ""]
)
def test_non_url_targets_keep_only_link_text(href):
    text, urls = html_to_text(f'<a href="{href}">Contact</a>')
    assert text == "Contact"
    assert urls == []


def test_link_without_href_keeps_text():
    text, urls = html_to_text("<a name='x'>Anchor</a> text")
    assert text == "Anchor text"
    assert urls == []


def test_unclosed_link_is_closed_at_end():
    text, urls = html_to_text('<p>Open <a href="http://example.com/x">here')
    assert text == "Open here ({{URL_1}})"
    assert urls == ["http://example.com/x"]


def test_nested_link_closes_first_one():
    html = '<a href="http://example.com/1">one <a href="http://example.com/2">two</a>'
    text, urls = html_to_text(html)
    assert text == "one ({{URL_1}}) two ({{URL_2}})"
    assert urls == ["http://example.com/1", "http://example.com/2"]


def test_head_script_style_are_dropped():
    html = (
        "<html><head><title>Title</title><style>p {color: red}</style></head>"
        "<body><script>var a = 'http://example.com/js';</script>"
        "<p>Visible</p><noscript>No script</noscript></body></html>"
    )
    text, urls = html_to_text(html)
    assert text == "Visible"
    assert urls == []


def test_unclosed_head_ends_at_body():
    html = "<html><head><meta charset='utf-8'><title>T</title><body><p>Body text</p>"
    text, _ = html_to_text(html)
    assert text == "Body text"


def test_block_tags_and_br_make_lines():
    html = "<div>Line one<br>Line two</div><p>Para</p><ul><li>A</li><li>B</li></ul>"
    text, _ = html_to_text(html)
    assert text == "Line one\nLine two\n\nPara\n\nA\n\nB"


def test_table_cells_are_separated():
    text, _ = html_to_text("<table><tr><td>Name:</td><td>Value</td></tr></table>")
    assert text == "Name: Value"


def test_entities_and_white_space():
    html = "<p>Dear&nbsp;customer,\n\n   it&#39;s   &amp; &quot;urgent&quot; &euro;5</p>"
    text, _ = html_to_text(html)
    assert text == "Dear customer, it's & \"urgent\" €5"


def test_hidden_text_is_kept_for_now():
    text, _ = html_to_text('<p>Shown</p><div style="display:none">Hidden words</div>')
    assert "Hidden words" in text


def test_nul_in_source_does_not_break_markers():
    text, urls = html_to_text('a\x001\x00b <a href="http://example.com/x">x</a>')
    assert text == "a1b x ({{URL_1}})"
    assert urls == ["http://example.com/x"]


def test_existing_placeholder_raises():
    with pytest.raises(PlaceholderConflictError):
        html_to_text("<p>Already {{URL_1}} here</p>")


def test_roundtrip_with_unmask():
    html = '<p>Go to <a href="http://evil.example.net/?a=1">https://bank.example.com</a> now.</p>'
    text, urls = html_to_text(html)
    restored = unmask_urls(text, urls)
    assert restored == "Go to https://bank.example.com (http://evil.example.net/?a=1) now."


def test_empty_html():
    assert html_to_text("") == ("", [])
    assert html_to_text("<html><body><img src='x.gif'></body></html>") == ("", [])
