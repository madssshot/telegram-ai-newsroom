from newsroom.formatting import build_post, card_text, format_body, inline, visible_length


def test_inline_escapes_then_bolds():
    assert inline("a < b **c & d**") == "a &lt; b <b>c &amp; d</b>"


def test_bullets_grouped_into_quote():
    html = format_body("Lead paragraph.\n• one\n- two\n3. three\n\nTail.")
    assert html == "Lead paragraph.\n\n<blockquote>• one\n• two\n3. three</blockquote>\n\nTail."


def test_bold_line_is_not_a_bullet():
    assert format_body("**Bold** start") == "<b>Bold</b> start"


def test_build_post_and_length():
    html = build_post("Title", "Body **1**", emoji="📰", source="BBC", link="https://bbc.co.uk/a?b=1&c=2",
                      signature="<a href='https://t.me/x'>X</a>")
    assert html.startswith("📰 <b>Title</b>")
    assert 'href="https://bbc.co.uk/a?b=1&amp;c=2"' in html
    assert visible_length("<b>a&amp;b</b>") == 3


def test_card_text():
    text = card_text(7, "Src", "Title <x>", "gist", 2, "tech", breaking=True)
    assert "BREAKING" in text and "★★☆" in text and "&lt;x&gt;" in text and "#7" in text
