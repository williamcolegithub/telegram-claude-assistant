import re
import logging

logger = logging.getLogger(__name__)

# Telegram rejects messages over 4096 characters; leave room for HTML tags.
MAX_CHUNK_CHARS = 3500

# Placeholder markers for code spans. Control characters, so they cannot
# collide with anything Claude writes.
_PLACEHOLDER = "\x00{}\x01"
_PLACEHOLDER_RE = re.compile("\x00(\\d+)\x01")

_FENCED_CODE_RE = re.compile(r"```[ \t]*([\w+-]*)[ \t]*\n(.*?)```", re.DOTALL)
_FENCED_CODE_INLINE_RE = re.compile(r"```(.+?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+?)`")

_HEADING_RE = re.compile(r"^[ \t]*(#{1,6})[ \t]+(.+?)[ \t]*$")
_BULLET_RE = re.compile(r"^([ \t]*)[-*][ \t]+(?=\S)")

_LINK_RE = re.compile(r"\[([^\]\n]*)\]\(([^)\s]+)\)")
_BOLD_STAR_RE = re.compile(r"\*\*(?=\S)([^\n]+?)(?<=\S)\*\*")
_BOLD_UNDERSCORE_RE = re.compile(r"(?<![\w\\])__(?=\S)([^\n]+?)(?<=\S)__(?!\w)")
_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*(?=\S)([^*\n]+?)(?<=\S)\*(?!\*)")
_ITALIC_UNDERSCORE_RE = re.compile(r"(?<![\w\\_])_(?=\S)([^_\n]+?)(?<=\S)_(?!\w)")


def escape_html(text):
    """Escape the three characters Telegram's HTML parser cares about."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def markdown_to_telegram_html(text):
    """Convert the Markdown Claude typically writes to Telegram's HTML subset.

    Supported: bold, italic, inline code, fenced code blocks, links, headings
    (rendered as bold lines) and bullets (rendered as "• ").

    Unbalanced markers are left as literal text, and nothing inside a code span
    or code block is converted.

    Args:
        text: Markdown-ish text from Claude.

    Returns:
        A string safe to send with parse_mode="HTML".
    """
    if not text:
        return ""

    # Pull code out first so nothing inside it gets converted.
    code_spans = []
    text = _extract_code(text, code_spans)

    text = escape_html(text)
    text = _convert_blocks(text)
    text = _convert_inline(text)

    return _restore_code(text, code_spans)


def split_message(text, limit=MAX_CHUNK_CHARS):
    """Split text into chunks Telegram will accept, preferring natural breaks.

    Prefers a paragraph break, then a line break, then a hard cut. Empty chunks
    are dropped, and the original order is preserved.

    Args:
        text: Text to split.
        limit: Maximum characters per chunk.

    Returns:
        List of non-empty chunks.
    """
    if not text or not text.strip():
        return []

    chunks = []
    remaining = text.strip()

    while len(remaining) > limit:
        window = remaining[:limit]
        cut = window.rfind("\n\n")
        if cut <= 0:
            cut = window.rfind("\n")
        if cut <= 0:
            cut = limit

        chunk = remaining[:cut].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:].strip()

    if remaining:
        chunks.append(remaining)

    return chunks


def _extract_code(text, code_spans):
    """Replace code blocks and code spans with placeholders."""

    def take_fenced(match):
        return _store(code_spans, "pre", match.group(2))

    def take_fenced_inline(match):
        return _store(code_spans, "pre", match.group(1))

    def take_inline(match):
        return _store(code_spans, "code", match.group(1))

    text = _FENCED_CODE_RE.sub(take_fenced, text)
    text = _FENCED_CODE_INLINE_RE.sub(take_fenced_inline, text)
    return _INLINE_CODE_RE.sub(take_inline, text)


def _store(code_spans, kind, content):
    """Record one code span and return its placeholder."""
    code_spans.append((kind, content))
    return _PLACEHOLDER.format(len(code_spans) - 1)


def _restore_code(text, code_spans):
    """Put the escaped code spans back in place of their placeholders."""

    def put_back(match):
        kind, content = code_spans[int(match.group(1))]
        if kind == "pre":
            return "<pre>{}</pre>".format(escape_html(content.strip("\n")))
        return "<code>{}</code>".format(escape_html(content))

    return _PLACEHOLDER_RE.sub(put_back, text)


def _convert_blocks(text):
    """Convert line-level constructs: headings and bullets."""
    lines = []
    for line in text.split("\n"):
        heading = _HEADING_RE.match(line)
        if heading:
            lines.append("<b>{}</b>".format(heading.group(2)))
            continue
        lines.append(_BULLET_RE.sub(r"\1• ", line))
    return "\n".join(lines)


def _convert_inline(text):
    """Convert inline constructs: links, then bold, then italic."""
    text = _LINK_RE.sub(r'<a href="\2">\1</a>', text)
    text = _BOLD_STAR_RE.sub(r"<b>\1</b>", text)
    text = _BOLD_UNDERSCORE_RE.sub(r"<b>\1</b>", text)
    text = _ITALIC_STAR_RE.sub(r"<i>\1</i>", text)
    return _ITALIC_UNDERSCORE_RE.sub(r"<i>\1</i>", text)
