"""Which subtrees count as page chrome, and the selection vocabulary.

The scrub policy: markup payloads never render, and chrome (navigation,
footers, cookie banners, related-links strips) is dropped by tag, ARIA role,
or name — unless the reader explicitly selected that subtree.
"""

import re

_PAYLOAD_TAGS = frozenset({'iframe', 'noscript', 'script', 'style', 'svg', 'template'})

_CHROME_TAGS = frozenset({'aside', 'button', 'footer', 'form', 'header', 'input', 'nav'})

_CHROME_ROLES = frozenset({'banner', 'complementary', 'contentinfo', 'navigation', 'search'})

# Class or id words that name page chrome. Deliberately narrow: `nav`, `menu`,
# `sidebar` and friends are almost never the content a reader asked for, while
# an ambiguous word like `header` is left to the tag and role rules so a
# section named "header" keeps its text.
_CHROME_NAME_WORDS = frozenset(
    {
        'advert',
        'advertisement',
        'ads',
        'banner',
        'breadcrumb',
        'breadcrumbs',
        'cookie',
        'cookies',
        'footer',
        'masthead',
        'menu',
        'menubar',
        'nav',
        'navigation',
        'navbar',
        'newsletter',
        'pagination',
        'related',
        'share',
        'sharing',
        'sidebar',
        'social',
        'subscribe',
        'toc',
    }
)

_NAME_WORD_SPLIT = re.compile(r'[^a-z0-9]+')


class Selector:
    """A `tag`, `.class`, or `#id` matcher — deliberately not a CSS grammar."""

    def __init__(self, text: str) -> None:
        text = text.strip()
        self.tag: str = text.lower()
        self.css_class: str = ''
        self.identifier: str = ''

        if text.startswith('#'):
            self.tag, self.identifier = '', text[1:]
        elif text.startswith('.'):
            self.tag, self.css_class = '', text[1:]

    def matches(self, tag: str, attributes: dict[str, str | None]) -> bool:
        if self.tag and tag != self.tag:
            return False

        if self.identifier:
            return (attributes.get('id') or '') == self.identifier

        if self.css_class:
            return self.css_class in (attributes.get('class') or '').split()

        return True


def parse_selectors(expression: str) -> list[Selector]:
    """Parse a comma-separated `tag`, `.class`, `#id` filter into matchers."""
    return [Selector(part) for part in expression.split(',') if part.strip()]


def matches_any(selectors: list[Selector], tag: str, attributes: dict[str, str | None]) -> bool:
    return any(selector.matches(tag, attributes) for selector in selectors)


_HIDDEN_STYLE_PATTERN = re.compile(
    r'(?:display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\s*;|\s*$)|font-size\s*:\s*0(?:px|em|rem|%)?(?:\s*;|\s*$))',
    re.IGNORECASE,
)


def is_chrome(tag: str, attributes: dict[str, str | None]) -> bool:
    """Say whether an element is page chrome by its tag, ARIA role, or name.

    A site's navigation, related-links strip, table of contents, cookie
    warning, and footer usually live in a `role` or a `nav`/`menu`/`sidebar`
    class rather than a semantic element, so the tag rule alone leaves them
    behind on real documentation sites.
    """
    if tag in _CHROME_TAGS:
        return True

    if 'hidden' in attributes or (attributes.get('aria-hidden') or '').lower().strip() == 'true':
        return True

    style = attributes.get('style') or ''
    if style and _HIDDEN_STYLE_PATTERN.search(style):
        return True

    if (attributes.get('role') or '').lower().strip() in _CHROME_ROLES:
        return True

    names = f'{attributes.get("class") or ""} {attributes.get("id") or ""}'.lower()

    return any(word in _CHROME_NAME_WORDS for word in _NAME_WORD_SPLIT.split(names) if word)


def is_payload(tag: str) -> bool:
    return tag in _PAYLOAD_TAGS
