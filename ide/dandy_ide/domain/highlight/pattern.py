import re
from functools import lru_cache

from dandy_ide.domain.highlight.languages import (
    COMMENT_PATTERNS,
    DEFAULT_LANGUAGE,
    KEYWORDS_BY_LANGUAGE,
)

DEFINITION_PATTERN = (
    r'@[A-Za-z_][\w.]*'
    r'|\b(?:def|class|fn|func|struct|interface|enum|typedef)\s+[A-Za-z_]\w*'
)
STRING_PATTERN = r'"""[\s\S]*|\'\'\'[\s\S]*|"[^"\n]*"?|\'[^\'\n]*\'?|`[^`\n]*`?'
NUMBER_PATTERN = r'\b\d[\d_]*(?:\.\d[\d_]*)?\b|\.\d[\d_]*'
CASE_INSENSITIVE_LANGUAGES = frozenset({'sql', 'docker'})
QUOTED_TEXT_LANGUAGES = frozenset(
    {
        'python',
        'javascript',
        'clike',
        'json',
        'shell',
        'sql',
        'config',
        'html',
        'css',
        'docker',
        'just',
    }
)
PATTERN_CACHE_LIMIT = 32


@lru_cache(maxsize=PATTERN_CACHE_LIMIT)
def pattern_for_language(language: str) -> re.Pattern[str] | None:
    if language not in KEYWORDS_BY_LANGUAGE or language == DEFAULT_LANGUAGE:
        return None
    alternatives: list[str] = []
    comment = COMMENT_PATTERNS.get(language)
    if comment is not None:
        alternatives.append(f'(?P<comment>{comment})')
    if language in QUOTED_TEXT_LANGUAGES:
        alternatives.append(f'(?P<string>{STRING_PATTERN})')
    alternatives.append(f'(?P<definition>{DEFINITION_PATTERN})')
    keywords = KEYWORDS_BY_LANGUAGE[language]
    if keywords:
        longest_first = sorted(keywords, key=lambda word: (-len(word), word))
        alternatives.append(
            r'(?P<keyword>\b(?:' + '|'.join(re.escape(word) for word in longest_first) + r')\b)'
        )
    alternatives.append(f'(?P<number>{NUMBER_PATTERN})')
    flags = re.IGNORECASE if language in CASE_INSENSITIVE_LANGUAGES else 0
    return re.compile('|'.join(alternatives), flags)
