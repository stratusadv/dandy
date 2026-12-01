import io
from unittest import TestCase

from blessed import Terminal

from dandy.interfaces.cli.tui.highlight import highlight_code
from dandy.interfaces.cli.tui.markdown import MarkdownRenderer


class TestHighlightCode(TestCase):
    def setUp(self) -> None:
        self.term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())

    def _assert_verbatim(self, raw_lines: list[str], language: str) -> list[str]:
        highlighted = highlight_code(raw_lines, language, self.term)
        self.assertEqual(len(highlighted), len(raw_lines))

        for raw, styled in zip(raw_lines, highlighted, strict=True):
            self.assertEqual(self.term.strip_seqs(styled), raw)

        return highlighted

    def test_empty_code_lines_returns_empty_list(self) -> None:
        self.assertEqual(highlight_code([], 'python', self.term), [])

    def test_python_tokens_and_multiline_string(self) -> None:
        lines = [
            '@dataclass',
            'def greet(self, count: int = 3) -> None:  # note',
            '    """first line',
            '',
            '    second line"""',
            "    return 'ok' if count else False",
        ]
        styled = self._assert_verbatim(lines, 'python')

        self.assertIn(self.term.blue('@dataclass'), styled[0])
        self.assertIn(self.term.purple('def'), styled[1])
        self.assertIn(self.term.cyan('self'), styled[1])
        self.assertIn(self.term.yellow('3'), styled[1])
        self.assertIn(self.term.cyan('None'), styled[1])
        self.assertIn(self.term.grey('# note'), styled[1])
        # Multi-line docstring re-applies green per line and keeps blank lines empty.
        self.assertIn(self.term.green('"""first line'), styled[2])
        self.assertEqual(styled[3], '')
        self.assertIn(self.term.green('    second line"""'), styled[4])
        self.assertIn(self.term.green("'ok'"), styled[5])
        self.assertIn(self.term.cyan('False'), styled[5])

    def test_javascript_and_typescript_tokens(self) -> None:
        lines = [
            '/* block',
            'comment */',
            'export const answer = `val=${42}`; // inline',
            'return null;',
        ]
        styled = self._assert_verbatim(lines, 'ts')

        self.assertIn(self.term.grey('/* block'), styled[0])
        self.assertIn(self.term.grey('comment */'), styled[1])
        self.assertIn(self.term.purple('export'), styled[2])
        self.assertIn(self.term.purple('const'), styled[2])
        self.assertIn(self.term.green('`val=${42}`'), styled[2])
        self.assertIn(self.term.grey('// inline'), styled[2])
        self.assertIn(self.term.cyan('null'), styled[3])

    def test_shell_variables_flags_and_keywords(self) -> None:
        lines = ['# run tests', 'if [ -n "$HOME" ]; then pytest --quiet -k "${FILTER}"; fi']
        styled = self._assert_verbatim(lines, 'bash')

        self.assertEqual(styled[0], self.term.grey('# run tests'))
        self.assertIn(self.term.purple('if'), styled[1])
        self.assertIn(self.term.cyan('--quiet'), styled[1])
        self.assertIn(self.term.cyan('-k'), styled[1])
        self.assertIn(self.term.green('"$HOME"'), styled[1])
        self.assertIn(self.term.purple('fi'), styled[1])

    def test_json_keys_values_and_constants(self) -> None:
        lines = ['{', '  "model": "gpt-6",', '  "enabled": true,', '  "retries": 3', '}']
        styled = self._assert_verbatim(lines, 'json')

        self.assertIn(self.term.cyan('"model"'), styled[1])
        self.assertIn(self.term.green('"gpt-6"'), styled[1])
        self.assertIn(self.term.cyan('"enabled"'), styled[2])
        self.assertIn(self.term.cyan('true'), styled[2])
        self.assertIn(self.term.yellow('3'), styled[3])

    def test_yaml_and_toml_headers_and_keys(self) -> None:
        yaml_styled = self._assert_verbatim(['name: dandy  # pkg', 'active: true'], 'yaml')
        self.assertIn(self.term.cyan('name'), yaml_styled[0])
        self.assertIn(self.term.grey('# pkg'), yaml_styled[0])
        self.assertIn(self.term.cyan('true'), yaml_styled[1])

        toml_styled = self._assert_verbatim(['[tool.ruff]', 'line_length = 100'], 'toml')
        self.assertIn(self.term.blue('[tool.ruff]'), toml_styled[0])
        self.assertIn(self.term.cyan('line_length'), toml_styled[1])
        self.assertIn(self.term.yellow('100'), toml_styled[1])

    def test_sql_case_insensitive_keywords(self) -> None:
        lines = ['-- query', "select id from users where name = 'ada' limit 5;"]
        styled = self._assert_verbatim(lines, 'sql')

        self.assertEqual(styled[0], self.term.grey('-- query'))
        self.assertIn(self.term.purple('select'), styled[1])
        self.assertIn(self.term.purple('from'), styled[1])
        self.assertIn(self.term.green("'ada'"), styled[1])
        self.assertIn(self.term.yellow('5'), styled[1])

    def test_rust_go_and_c_family_languages(self) -> None:
        rust = self._assert_verbatim(
            ['#[derive(Debug)]', 'pub fn run() -> Option<i32> { None }'], 'rust'
        )
        self.assertIn(self.term.blue('#[derive(Debug)]'), rust[0])
        self.assertIn(self.term.purple('fn'), rust[1])
        self.assertIn(self.term.cyan('None'), rust[1])

        go = self._assert_verbatim(['func main() { return nil }'], 'go')
        self.assertIn(self.term.purple('func'), go[0])
        self.assertIn(self.term.cyan('nil'), go[0])

        cpp = self._assert_verbatim(['#include <vector>', 'int main() { return 0; }'], 'c++')
        self.assertIn(self.term.blue('#include'), cpp[0])
        self.assertIn(self.term.purple('int'), cpp[1])
        self.assertIn(self.term.yellow('0'), cpp[1])

    def test_html_and_css(self) -> None:
        html = self._assert_verbatim(['<!-- hi -->', '<div class="box">ok</div>'], 'html')
        self.assertEqual(html[0], self.term.grey('<!-- hi -->'))
        self.assertIn(self.term.purple('<div'), html[1])
        self.assertIn(self.term.cyan('class'), html[1])
        self.assertIn(self.term.green('"box"'), html[1])

        css = self._assert_verbatim(
            ['@media screen {', '  color: #ff00aa;', '  margin: 12px;', '}'], 'css'
        )
        self.assertIn(self.term.blue('@media'), css[0])
        self.assertIn(self.term.cyan('color'), css[1])
        self.assertIn(self.term.yellow('#ff00aa'), css[1])
        self.assertIn(self.term.yellow('12px'), css[2])

    def test_diff_colors_headers_hunks_additions_and_deletions(self) -> None:
        lines = [
            '--- a/foo.py',
            '+++ b/foo.py',
            '@@ -1,2 +1,2 @@',
            ' context',
            '-old_line()',
            '+new_line()',
        ]
        styled = self._assert_verbatim(lines, 'diff')

        self.assertEqual(styled[0], self.term.bold('--- a/foo.py'))
        self.assertEqual(styled[1], self.term.bold('+++ b/foo.py'))
        self.assertEqual(styled[2], self.term.cyan('@@ -1,2 +1,2 @@'))
        self.assertEqual(styled[3], ' context')
        self.assertEqual(styled[4], self.term.red('-old_line()'))
        self.assertEqual(styled[5], self.term.green('+new_line()'))

    def test_unknown_and_unlabeled_languages_fall_back_to_yellow(self) -> None:
        styled = self._assert_verbatim(['hello', '', 'world'], '')

        self.assertEqual(styled, [self.term.yellow('hello'), '', self.term.yellow('world')])

    def test_markdown_renderer_highlights_c_plus_plus_fence(self) -> None:
        renderer = MarkdownRenderer(self.term, width=40)
        rendered = renderer.render('```c++\nreturn 42;\n```')
        lines = rendered.splitlines()

        self.assertIn('c++', self.term.strip_seqs(lines[0]))
        self.assertEqual(self.term.strip_seqs(lines[1]), 'return 42;')
        self.assertIn(self.term.purple('return'), lines[1])
        self.assertIn(self.term.yellow('42'), lines[1])

    def test_mojo_keywords_decorators_and_types(self) -> None:
        lines = [
            '@fieldwise_init',
            'struct Vec(Copyable):  # mojo struct',
            '    var x: Float64',
            '    fn scale(mut self, factor: Float64) raises -> Self:',
            '        alias half = 0.5',
            '        return Self(self.x * factor * half)',
        ]
        styled = self._assert_verbatim(lines, 'mojo')

        self.assertIn(self.term.blue('@fieldwise_init'), styled[0])
        self.assertIn(self.term.purple('struct'), styled[1])
        self.assertIn(self.term.grey('# mojo struct'), styled[1])
        self.assertIn(self.term.purple('var'), styled[2])
        self.assertIn(self.term.cyan('Float64'), styled[2])
        self.assertIn(self.term.purple('fn'), styled[3])
        self.assertIn(self.term.purple('mut'), styled[3])
        self.assertIn(self.term.purple('raises'), styled[3])
        self.assertIn(self.term.cyan('Self'), styled[3])
        self.assertIn(self.term.purple('alias'), styled[4])
        self.assertIn(self.term.yellow('0.5'), styled[4])

    def test_dockerfile_instructions_flags_and_vars(self) -> None:
        lines = [
            '# base image',
            'FROM python:3.13-slim AS builder',
            'WORKDIR /app',
            'COPY --from=builder --chown=app:app . "${APP_DIR}"',
            'EXPOSE 8080',
            'CMD ["python", "-m", "dandy"]',
        ]
        styled = self._assert_verbatim(lines, 'dockerfile')

        self.assertEqual(styled[0], self.term.grey('# base image'))
        self.assertIn(self.term.purple('FROM'), styled[1])
        self.assertIn(self.term.purple('AS'), styled[1])
        self.assertIn(self.term.purple('WORKDIR'), styled[2])
        self.assertIn(self.term.purple('COPY'), styled[3])
        self.assertIn(self.term.cyan('--from'), styled[3])
        self.assertIn(self.term.cyan('--chown'), styled[3])
        self.assertIn(self.term.green('"${APP_DIR}"'), styled[3])
        self.assertIn(self.term.purple('EXPOSE'), styled[4])
        self.assertIn(self.term.yellow('8080'), styled[4])
        self.assertIn(self.term.purple('CMD'), styled[5])
        self.assertIn(self.term.green('"python"'), styled[5])

    def test_env_keys_values_exports_and_comments(self) -> None:
        lines = [
            '# local config',
            'export AI_API_HOST="https://api.openai.com"',
            'AI_API_PORT=443',
            'DEBUG=true',
            'DATA_DIR=${HOME}/dandy',
        ]
        styled = self._assert_verbatim(lines, 'env')

        self.assertEqual(styled[0], self.term.grey('# local config'))
        self.assertIn(self.term.purple('export'), styled[1])
        self.assertIn(self.term.cyan('AI_API_HOST'), styled[1])
        self.assertIn(self.term.green('"https://api.openai.com"'), styled[1])
        self.assertIn(self.term.cyan('AI_API_PORT'), styled[2])
        self.assertIn(self.term.yellow('443'), styled[2])
        self.assertIn(self.term.cyan('DEBUG'), styled[3])
        self.assertIn(self.term.cyan('true'), styled[3])
        self.assertIn(self.term.blue('${HOME}'), styled[4])

    def test_markdown_makefile_and_ini_patterns(self) -> None:
        md = self._assert_verbatim(
            ['# Title', '> quote', '- **bold** `code` [link](https://dandy.dev)'], 'markdown'
        )
        self.assertEqual(md[0], self.term.purple('# Title'))
        self.assertEqual(md[1], self.term.grey('> quote'))
        self.assertIn(self.term.cyan('**bold**'), md[2])
        self.assertIn(self.term.green('`code`'), md[2])
        self.assertIn(self.term.blue('[link](https://dandy.dev)'), md[2])

        just = self._assert_verbatim(
            ['# tasks', 'set dotenv-load', 'test:  # run', '    pytest {{args}}'], 'justfile'
        )
        self.assertEqual(just[0], self.term.grey('# tasks'))
        self.assertIn(self.term.purple('set'), just[1])
        self.assertIn(self.term.cyan('test'), just[2])
        self.assertIn(self.term.blue('{{args}}'), just[3])

        ini = self._assert_verbatim(['; cfg', '[section]', 'enabled = true'], 'ini')
        self.assertEqual(ini[0], self.term.grey('; cfg'))
        self.assertIn(self.term.blue('[section]'), ini[1])
        self.assertIn(self.term.cyan('enabled'), ini[2])
        self.assertIn(self.term.cyan('true'), ini[2])

    def test_hcl_and_graphql_patterns(self) -> None:
        tf = self._assert_verbatim(
            ['# infra', 'resource "aws_s3_bucket" "logs" {', '  acl = "private"', '}'], 'terraform'
        )
        self.assertEqual(tf[0], self.term.grey('# infra'))
        self.assertIn(self.term.purple('resource'), tf[1])
        self.assertIn(self.term.green('"aws_s3_bucket"'), tf[1])
        self.assertIn(self.term.cyan('acl'), tf[2])

        gql = self._assert_verbatim(
            ['query GetUser($id: ID!) {', '  user(id: $id) @include(if: true) { name }', '}'],
            'graphql',
        )
        self.assertIn(self.term.purple('query'), gql[0])
        self.assertIn(self.term.cyan('$id'), gql[0])
        self.assertIn(self.term.cyan('ID'), gql[0])
        self.assertIn(self.term.blue('@include'), gql[1])
        self.assertIn(self.term.cyan('true'), gql[1])

    def test_powershell_ruby_php_lua_and_zig_patterns(self) -> None:
        ps = self._assert_verbatim(
            ['# script', 'if ($ok -eq $true) { Write-Host "hi" }'], 'powershell'
        )
        self.assertEqual(ps[0], self.term.grey('# script'))
        self.assertIn(self.term.purple('if'), ps[1])
        self.assertIn(self.term.blue('$ok'), ps[1])
        self.assertIn(self.term.cyan('-eq'), ps[1])
        self.assertIn(self.term.cyan('$true'), ps[1])
        self.assertIn(self.term.green('"hi"'), ps[1])

        rb = self._assert_verbatim(['def greet', '  @name = :world', 'end'], 'ruby')
        self.assertIn(self.term.purple('def'), rb[0])
        self.assertIn(self.term.blue('@name'), rb[1])
        self.assertIn(self.term.cyan(':world'), rb[1])
        self.assertIn(self.term.purple('end'), rb[2])

        php = self._assert_verbatim(['<?php', '$count = 2;', 'return null;'], 'php')
        self.assertIn(self.term.purple('<?php'), php[0])
        self.assertIn(self.term.blue('$count'), php[1])
        self.assertIn(self.term.yellow('2'), php[1])
        self.assertIn(self.term.cyan('null'), php[2])

        lua = self._assert_verbatim(['-- hi', 'local function run() return nil end'], 'lua')
        self.assertEqual(lua[0], self.term.grey('-- hi'))
        self.assertIn(self.term.purple('local'), lua[1])
        self.assertIn(self.term.purple('function'), lua[1])
        self.assertIn(self.term.cyan('nil'), lua[1])

        zig = self._assert_verbatim(['const std = @import("std");', 'pub fn main() void {}'], 'zig')
        self.assertIn(self.term.purple('const'), zig[0])
        self.assertIn(self.term.blue('@import'), zig[0])
        self.assertIn(self.term.green('"std"'), zig[0])
        self.assertIn(self.term.purple('pub'), zig[1])
        self.assertIn(self.term.cyan('void'), zig[1])
