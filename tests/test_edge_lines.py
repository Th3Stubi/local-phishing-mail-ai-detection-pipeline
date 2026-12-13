import pytest

from phishpipe.edge_lines import join_edges, split_edges


def test_no_edge_lines():
    assert split_edges("Hello {{URL_1}}\nBye") == ("", "Hello {{URL_1}}\nBye", "")


def test_leading_placeholder_line_is_held_back():
    head, body, tail = split_edges("{{URL_1}}\n\nDear user,\nclick {{URL_2}}")
    assert head == "{{URL_1}}\n\n"
    assert body == "Dear user,\nclick {{URL_2}}"
    assert tail == ""


def test_trailing_and_several_lines():
    text = "{{URL_1}}\n {{URL_2}} \n\nHello\n\n{{URL_3}}"
    head, body, tail = split_edges(text)
    assert (head, body, tail) == ("{{URL_1}}\n {{URL_2}} \n\n", "Hello", "\n\n{{URL_3}}")


def test_line_with_words_is_not_an_edge():
    assert split_edges("PayPal {{URL_1}}\nHello")[0] == ""


def test_only_placeholders_is_kept_as_it_is():
    assert split_edges("{{URL_1}}\n{{URL_2}}") == ("", "{{URL_1}}\n{{URL_2}}", "")


@pytest.mark.parametrize(
    "text",
    ["{{URL_1}}\n\nHi\n{{URL_2}}", "Hi", "{{URL_1}}\nHi", "Hi\n\n\n{{URL_4}}", "a\n\nb"],
)
def test_split_and_join_give_the_same_text(text):
    assert join_edges(*split_edges(text)) == text
