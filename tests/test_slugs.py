import pytest

from app.slugs import MAX_SLUG_LENGTH, slugify


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Hello, World!", "hello-world"),
        ("  Lots   of   spaces  ", "lots-of-spaces"),
        ("Café & Crème", "cafe-creme"),
        ("Python 3.13 is out", "python-3-13-is-out"),
        ("---Already-Hyphenated---", "already-hyphenated"),
        ("!!!", "post"),  # nothing usable left -> fallback
        ("日本語", "post"),
    ],
)
def test_slugify(title, expected):
    assert slugify(title) == expected


def test_slugify_limits_length_without_trailing_hyphen():
    slug = slugify("word " * 50)
    assert len(slug) <= MAX_SLUG_LENGTH
    assert not slug.endswith("-")
