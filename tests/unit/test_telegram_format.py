from utils.telegram_format import (
    escape_html,
    markdown_to_telegram_html,
    split_message,
)


# --- Escaping ---


def test_escapes_html_characters():
    result = markdown_to_telegram_html("5 < 6 & 7 > 2")
    assert result == "5 &lt; 6 &amp; 7 &gt; 2"


def test_escape_html_orders_ampersand_first():
    assert escape_html("&<>") == "&amp;&lt;&gt;"


def test_raw_html_is_neutralised():
    result = markdown_to_telegram_html("<script>alert(1)</script>")
    assert "<script>" not in result
    assert result == "&lt;script&gt;alert(1)&lt;/script&gt;"


# --- Bold and italic ---


def test_bold_with_asterisks():
    assert markdown_to_telegram_html("**hello**") == "<b>hello</b>"


def test_bold_with_underscores():
    assert markdown_to_telegram_html("__hello__") == "<b>hello</b>"


def test_italic_with_asterisk():
    assert markdown_to_telegram_html("*hello*") == "<i>hello</i>"


def test_italic_with_underscore():
    assert markdown_to_telegram_html("say _hello_ now") == "say <i>hello</i> now"


def test_bold_containing_italic():
    result = markdown_to_telegram_html("**bold with *italic* inside**")
    assert result == "<b>bold with <i>italic</i> inside</b>"


def test_italic_inside_bold_with_underscores():
    result = markdown_to_telegram_html("**bold and _em_ here**")
    assert result == "<b>bold and <i>em</i> here</b>"


def test_snake_case_is_not_italic():
    result = markdown_to_telegram_html("call parse_telegram_webhook now")
    assert result == "call parse_telegram_webhook now"


def test_unbalanced_bold_is_literal():
    assert markdown_to_telegram_html("**not closed") == "**not closed"


def test_unbalanced_italic_is_literal():
    result = markdown_to_telegram_html("a * lone asterisk")
    assert result == "a * lone asterisk"


def test_unbalanced_markers_produce_no_tags():
    result = markdown_to_telegram_html("_start only and **half bold")
    assert "<" not in result


# --- Code ---


def test_inline_code():
    assert markdown_to_telegram_html("run `ls -la`") == "run <code>ls -la</code>"


def test_inline_code_content_is_escaped():
    result = markdown_to_telegram_html("use `a < b & c`")
    assert result == "use <code>a &lt; b &amp; c</code>"


def test_markdown_inside_inline_code_is_not_converted():
    result = markdown_to_telegram_html("`**not bold**`")
    assert result == "<code>**not bold**</code>"


def test_fenced_code_block():
    text = "```python\nprint('hi')\n```"
    assert markdown_to_telegram_html(text) == "<pre>print('hi')</pre>"


def test_fenced_code_block_without_language():
    text = "```\nx = 1\n```"
    assert markdown_to_telegram_html(text) == "<pre>x = 1</pre>"


def test_markdown_inside_code_block_is_not_converted():
    text = "```\n- *keep* me\n```"
    result = markdown_to_telegram_html(text)
    assert result == "<pre>- *keep* me</pre>"


def test_text_around_code_block_is_still_converted():
    text = "**title**\n\n```\ncode\n```\n\ndone"
    result = markdown_to_telegram_html(text)
    assert result.startswith("<b>title</b>")
    assert "<pre>code</pre>" in result
    assert result.endswith("done")


# --- Links, headings, bullets ---


def test_link():
    result = markdown_to_telegram_html("[docs](https://example.com)")
    assert result == '<a href="https://example.com">docs</a>'


def test_link_text_can_be_bold():
    result = markdown_to_telegram_html("[**docs**](https://example.com)")
    assert result == '<a href="https://example.com"><b>docs</b></a>'


def test_heading_becomes_bold_line():
    assert markdown_to_telegram_html("# Title") == "<b>Title</b>"


def test_deeper_heading_becomes_bold_line():
    assert markdown_to_telegram_html("### Subsection") == "<b>Subsection</b>"


def test_dash_bullets():
    result = markdown_to_telegram_html("- one\n- two")
    assert result == "• one\n• two"


def test_star_bullets():
    result = markdown_to_telegram_html("* one\n* two")
    assert result == "• one\n• two"


def test_bullet_with_bold_content():
    result = markdown_to_telegram_html("- **one** thing")
    assert result == "• <b>one</b> thing"


def test_empty_text_returns_empty():
    assert markdown_to_telegram_html("") == ""


# --- Splitting ---


def test_short_text_is_one_chunk():
    assert split_message("hello") == ["hello"]


def test_empty_text_splits_to_nothing():
    assert split_message("") == []
    assert split_message("   \n  ") == []


def test_split_prefers_paragraph_break():
    first = "a" * 3000
    second = "b" * 1000
    chunks = split_message(first + "\n\n" + second)
    assert chunks == [first, second]


def test_split_falls_back_to_line_break():
    first = "a" * 3000
    second = "b" * 1000
    chunks = split_message(first + "\n" + second)
    assert chunks == [first, second]


def test_split_hard_cuts_when_no_break():
    text = "a" * 8000
    chunks = split_message(text)
    assert len(chunks) == 3
    assert all(len(chunk) <= 3500 for chunk in chunks)
    assert "".join(chunks) == text


def test_split_respects_limit_and_order():
    paragraphs = ["p{} {}".format(i, "x" * 1200) for i in range(10)]
    chunks = split_message("\n\n".join(paragraphs))
    assert all(len(chunk) <= 3500 for chunk in chunks)
    joined = " ".join(chunks)
    positions = [joined.index("p{} ".format(i)) for i in range(10)]
    assert positions == sorted(positions)


def test_split_drops_empty_chunks():
    text = "a" * 3400 + "\n\n\n\n" + "b" * 100
    chunks = split_message(text)
    assert all(chunk.strip() for chunk in chunks)


def test_split_honours_custom_limit():
    chunks = split_message("a" * 25, limit=10)
    assert [len(chunk) for chunk in chunks] == [10, 10, 5]
