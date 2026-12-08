"""Small helpers for post content, which is written in Markdown.

The API stores and returns Markdown exactly as the author wrote it; turning
it into HTML is the frontend's job (with a sanitising renderer, so nobody can
sneak a <script> into a post). These helpers only produce PLAIN TEXT for
things like post cards, where Markdown symbols would look messy:

    "## Hello **world**"  ->  "Hello world"
"""

import math
import re

WORDS_PER_MINUTE = 200  # a common average reading speed
EXCERPT_LENGTH = 200

# Each pattern removes one kind of Markdown syntax, in this order.
_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"```.*?```", re.DOTALL), " "),  # fenced code blocks: drop entirely
    (re.compile(r"<[^>]+>"), " "),  # raw HTML tags
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),  # images -> alt text
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),  # links -> link text
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE), ""),  # "# Heading"
    (re.compile(r"^\s{0,3}>\s?", re.MULTILINE), ""),  # "> quote"
    (re.compile(r"^\s*(?:[-*+]|\d+\.)\s+", re.MULTILINE), ""),  # list markers
    (re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", re.MULTILINE), " "),  # --- rules
    (re.compile(r"[*_~`]+"), ""),  # **bold**, _italic_, ~~strike~~, `code`
    (re.compile(r"\s+"), " "),  # collapse all whitespace/newlines
]


def plain_text(markdown: str) -> str:
    text = markdown
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text.strip()


def excerpt(markdown: str, length: int = EXCERPT_LENGTH) -> str:
    """The start of the post as plain text, cut at a word boundary."""
    text = plain_text(markdown)
    if len(text) <= length:
        return text
    cut = text[:length].rsplit(" ", 1)[0]
    return cut.rstrip(".,;:!?-") + "…"


def reading_time_minutes(markdown: str) -> int:
    """Rough minutes to read, never less than 1."""
    words = len(plain_text(markdown).split())
    return max(1, math.ceil(words / WORDS_PER_MINUTE))
