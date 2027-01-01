import pytest

from dandy_ide.domain.highlight import (
    DEFAULT_LANGUAGE,
    TOKEN_KINDS,
    Token,
    language_for_fence,
    language_for_path,
    pattern_for_language,
    tokenize,
)


def kinds(line, language):
    return [token.kind for token in tokenize(line, language)]


def test_language_for_path_maps_extensions():
    assert language_for_path('/project/app.py') == 'python'
    assert language_for_path('components/Button.tsx') == 'javascript'
    assert language_for_path('notes.MD') == 'markdown'
    assert language_for_path('/etc/app.toml') == 'config'
    assert language_for_path('queries.sql') == 'sql'
    assert language_for_path('main.rs') == 'clike'
    assert language_for_path('notes') == DEFAULT_LANGUAGE
    assert language_for_path('.gitignore') == DEFAULT_LANGUAGE
    assert language_for_path('archive.tar.gz') == DEFAULT_LANGUAGE


def test_plain_language_returns_the_whole_line():
    assert tokenize('anything at all', DEFAULT_LANGUAGE) == [Token('anything at all', 'plain')]
    assert tokenize('def f():', 'unknown_language') == [Token('def f():', 'plain')]


def test_blank_lines_are_plain_tokens():
    assert tokenize('', 'python') == [Token('', 'plain')]
    assert tokenize('    ', 'python') == [Token('    ', 'plain')]


def test_definition_and_keyword_and_number_tokens_in_python():
    assert kinds('def build_theme(mode):', 'python') == ['definition', 'plain']
    assert kinds('@dataclass', 'python') == ['definition']
    assert kinds('if value is not None:', 'python') == [
        'keyword',
        'plain',
        'keyword',
        'plain',
        'keyword',
        'plain',
        'keyword',
        'plain',
    ]
    assert kinds('x = 1  # note', 'python') == ['plain', 'number', 'plain', 'comment']


def test_strings_win_over_apostrophes_in_code():
    assert kinds('name = "abc"  # note', 'python') == ['plain', 'string', 'plain', 'comment']
    assert kinds("print('hi')", 'python') == ['keyword', 'plain', 'string', 'plain']


def test_markdown_is_not_read_as_quoted_text():
    assert tokenize("don't # heading 42", 'markdown') == [
        Token("don't # heading ", 'plain'),
        Token('42', 'number'),
    ]


def test_json_and_sql_tokens():
    json_kinds = kinds('{"ok": true, "n": 3}', 'json')
    assert 'string' in json_kinds
    assert 'keyword' in json_kinds
    assert 'number' in json_kinds
    assert kinds('SELECT name FROM users WHERE id = 3', 'sql') == [
        'keyword',
        'plain',
        'keyword',
        'plain',
        'keyword',
        'plain',
        'number',
    ]
    assert kinds('myNone = value_is_int', 'python') == ['plain']


def test_comment_styles_per_language():
    assert kinds('# just a note', 'config') == ['comment']
    assert kinds('// go', 'javascript') == ['comment']
    assert kinds('/* styled */', 'css') == ['comment']
    assert kinds('<html> <!-- hi -->', 'html') == ['plain', 'comment']
    assert kinds('-- drop', 'sql') == ['comment']


def test_tokens_always_rebuild_the_original_line():
    samples = [
        ('def f(x):  # comment', 'python'),
        ('name = "abc"', 'python'),
        ('@dataclass', 'python'),
        ('', 'python'),
        ('{}', 'json'),
        ('SELECT * FROM t WHERE x = 1.5', 'sql'),
        ("don't # quote 99", 'markdown'),
        ('# comment', 'shell'),
        ('no idea', 'plain'),
        ('x = /* mid */ 2', 'clike'),
    ]
    for line, language in samples:
        tokens = tokenize(line, language)
        assert ''.join(token.text for token in tokens) == line
        assert all(token.kind in TOKEN_KINDS for token in tokens)


def test_language_patterns_are_cached():
    assert pattern_for_language('python') is pattern_for_language('python')
    assert pattern_for_language(DEFAULT_LANGUAGE) is None
    assert pattern_for_language('made_up_language') is None


def test_unterminated_string_still_tokenises():
    tokens = tokenize('text = "never closed', 'python')
    assert ''.join(token.text for token in tokens) == 'text = "never closed'
    assert tokens[-1].kind == 'string'


@pytest.mark.parametrize(
    'language',
    ['python', 'javascript', 'clike', 'json', 'shell', 'sql', 'config', 'docker', 'just'],
)
def test_every_supported_language_compiles(language):
    assert pattern_for_language(language) is not None
    assert tokenize('value = 1', language)


def test_language_for_fence_resolves_aliases_and_info_strings():
    assert language_for_fence('python') == 'python'
    assert language_for_fence('py') == 'python'
    assert language_for_fence('Python3 title=demo.py') == 'python'
    assert language_for_fence('ts') == 'javascript'
    assert language_for_fence('typescript') == 'javascript'
    assert language_for_fence('bash') == 'shell'
    assert language_for_fence('rust') == 'clike'
    assert language_for_fence('c++') == 'clike'
    assert language_for_fence('yml') == 'config'
    assert language_for_fence('postgresql') == 'sql'
    assert language_for_fence('docker') == 'docker'
    assert language_for_fence('dockerfile') == 'docker'
    assert language_for_fence('containerfile') == 'docker'
    assert language_for_fence('just') == 'just'
    assert language_for_fence('justfile') == 'just'
    assert language_for_fence('') == DEFAULT_LANGUAGE
    assert language_for_fence('unknown_lang') == DEFAULT_LANGUAGE


def test_language_for_path_detects_docker_and_just_files():
    assert language_for_path('Dockerfile') == 'docker'
    assert language_for_path('/repo/Dockerfile.prod') == 'docker'
    assert language_for_path('/repo/app.dockerfile') == 'docker'
    assert language_for_path('/repo/Containerfile') == 'docker'
    assert language_for_path('/repo/Containerfile.ci') == 'docker'
    assert language_for_path('justfile') == 'just'
    assert language_for_path('/repo/Justfile') == 'just'
    assert language_for_path('/repo/.justfile') == 'just'
    assert language_for_path('/repo/tasks.just') == 'just'


def test_docker_and_just_tokenization_preserves_text_and_highlights_constructs():
    docker_lines = [
        '# Build stage',
        'FROM python:3.13-slim AS builder',
        'ARG APP_ENV="prod"',
        'COPY --from=builder /app /srv/app',
        'EXPOSE 8080',
    ]
    for line in docker_lines:
        tokens = tokenize(line, 'docker')
        assert ''.join(token.text for token in tokens) == line
    assert tokenize('# Build stage', 'docker') == [Token('# Build stage', 'comment')]
    from_tokens = tokenize('FROM python:3.13-slim AS builder', 'docker')
    assert Token('FROM', 'keyword') in from_tokens
    assert Token('AS', 'keyword') in from_tokens
    assert Token('builder', 'definition') in from_tokens
    copy_tokens = tokenize('COPY --from=builder /app /srv/app', 'docker')
    assert Token('COPY', 'keyword') in copy_tokens
    assert Token('--from', 'definition') in copy_tokens

    just_lines = [
        '# Run tests',
        'set dotenv-load := true',
        '[private]',
        'version := "3.0.0"',
        'test target="all": lint',
        '    @uv run pytest {{target}}',
    ]
    for line in just_lines:
        tokens = tokenize(line, 'just')
        assert ''.join(token.text for token in tokens) == line
    assert tokenize('# Run tests', 'just') == [Token('# Run tests', 'comment')]
    recipe_tokens = tokenize('test target="all": lint', 'just')
    assert Token('test', 'definition') in recipe_tokens
    assert Token('"all"', 'string') in recipe_tokens
    body_tokens = tokenize('    @uv run pytest {{target}}', 'just')
    assert Token('@', 'keyword') in body_tokens
    assert Token('{{target}}', 'definition') in body_tokens
