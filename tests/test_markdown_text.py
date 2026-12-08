from app.markdown_text import excerpt, plain_text, reading_time_minutes


def test_plain_text_strips_markdown():
    md = """# Title

Some **bold**, _italic_ and `code`, a [link](https://x.com) and ![a cat](cat.png).

> quoted
- item one
1. item two

```python
print("hidden")
```
<b>html</b>"""
    assert plain_text(md) == (
        "Title Some bold, italic and code, a link and a cat. quoted item one item two html"
    )


def test_excerpt_short_text_unchanged():
    assert excerpt("Hello **world**") == "Hello world"


def test_excerpt_cuts_at_word_boundary():
    text = "word " * 100
    result = excerpt(text, length=22)
    assert result == "word word word word…"


def test_reading_time():
    assert reading_time_minutes("short") == 1
    assert reading_time_minutes("word " * 401) == 3
