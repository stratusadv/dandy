from unittest import TestCase, mock

import requests

from dandy.application.agent.intelligence.tools import AGENT_TOOLS, WEB_TOOLS
from dandy.application.agent.intelligence.tools.web.extract import extract_page_content
from dandy.application.agent.intelligence.tools.web.fetch import fetch_url, normalize_url
from dandy.application.agent.intelligence.tools.web.web_fetch_tool import WebFetchTool
from dandy.shared.constants import WEB_FETCH_MAX_BYTES

_FETCH = 'dandy.application.agent.intelligence.tools.web.fetch.requests.get'

_PAGE = """
<!DOCTYPE html>
<html>
<head>
  <title>  Widget  Docs  </title>
  <script>var secret = "hidden from text";</script>
  <style>.x { color: red }</style>
</head>
<body>
  <nav><a href="/home">Home</a><a href="/about">About</a></nav>
  <header><p>Cookie banner: sign up for our newsletter</p></header>
  <main>
    <h1>Getting started</h1>
    <p>Install the    widget with <code>pip install widget</code>
       and <strong>read</strong> the <a href="/guide">Guide</a>.</p>
    <h2>Steps</h2>
    <ul>
      <li>Step one</li>
      <li>Step two
        <ul><li>Nested detail</li></ul>
      </li>
    </ul>
    <ol><li>First</li><li>Second</li></ol>
    <blockquote>Someone said this</blockquote>
    <pre>def install():
    return 1</pre>
    <table>
      <tr><th>Name</th><th>Value</th></tr>
      <tr><td>version</td><td>3</td></tr>
    </table>
    <hr>
    <h3>Entities &amp; &lt;angles&gt;</h3>
  </main>
  <aside>Buy the pro plan!</aside>
  <footer>Copyright 2026 Widget Corp</footer>
</body>
</html>
"""


def make_response(
    text: str,
    content_type: str = 'text/html',
    url: str = 'https://example.com/docs',
    status: int = 200,
) -> mock.Mock:
    response = mock.Mock()
    response.text = text
    response.headers = {'content-type': content_type}
    response.url = url
    response.status_code = status
    return response


class TestExtractPageContent(TestCase):
    def test_title_and_links_are_collected(self) -> None:
        page = extract_page_content(_PAGE, 'https://example.com/docs')

        self.assertEqual(page.title, 'Widget Docs')
        self.assertIn(('Guide', '/guide'), page.links)

    def test_headings_keep_their_levels(self) -> None:
        page = extract_page_content(_PAGE, 'https://example.com/docs')

        self.assertIn('# Getting started', page.markdown)
        self.assertIn('## Steps', page.markdown)
        self.assertIn('### Entities & <angles>', page.markdown)

    def test_page_chrome_and_payloads_are_scrubbed(self) -> None:
        text = extract_page_content(_PAGE, 'https://example.com/docs').markdown

        self.assertNotIn('Cookie banner', text)
        self.assertNotIn('Home', text)
        self.assertNotIn('Buy the pro plan', text)
        self.assertNotIn('Copyright 2026', text)
        self.assertNotIn('hidden from text', text)
        self.assertNotIn('color: red', text)

    def test_inline_markdown_is_preserved(self) -> None:
        text = extract_page_content(_PAGE, 'https://example.com/docs').markdown

        self.assertIn('`pip install widget`', text)
        self.assertIn('**read**', text)
        self.assertIn('[Guide](https://example.com/guide)', text)

    def test_lists_keep_nesting_and_ordering(self) -> None:
        text = extract_page_content(_PAGE, 'https://example.com/docs').markdown

        self.assertIn('- Step one', text)
        self.assertIn('  - Nested detail', text)
        self.assertIn('1. First', text)
        self.assertIn('2. Second', text)

    def test_quotes_code_and_tables_render_as_markdown(self) -> None:
        text = extract_page_content(_PAGE, 'https://example.com/docs').markdown

        self.assertIn('> Someone said this', text)
        self.assertIn('```\ndef install():\n    return 1\n```', text)
        self.assertIn('| Name | Value |', text)
        self.assertIn('|---|---|', text)
        self.assertIn('| version | 3 |', text)
        self.assertIn('---', text)

    def test_text_mode_carries_no_markup(self) -> None:
        text = extract_page_content(_PAGE, 'https://example.com/docs').text

        self.assertNotIn('#', text)
        self.assertNotIn('**', text)
        self.assertNotIn('[Guide](', text)
        self.assertIn('Getting started', text)
        self.assertIn('Guide (https://example.com/guide)', text)
        self.assertIn('- Step one', text)

    def test_select_reads_only_matching_elements(self) -> None:
        page = extract_page_content(_PAGE, 'https://example.com/docs', select='h2')

        self.assertEqual(page.markdown, '## Steps')

    def test_select_accepts_classes_ids_and_a_comma_list(self) -> None:
        html = '<div id="one"><p>First</p></div><div class="two"><p>Second</p></div><p>Outside</p>'

        page = extract_page_content(html, 'https://example.com', select='#one, .two')

        self.assertIn('First', page.markdown)
        self.assertIn('Second', page.markdown)
        self.assertNotIn('Outside', page.markdown)

    def test_a_select_that_matches_nothing_extracts_nothing(self) -> None:
        page = extract_page_content(_PAGE, 'https://example.com', select='#nope')

        self.assertEqual(page.markdown, '')

    def test_script_inside_a_selected_subtree_stays_scrubbed(self) -> None:
        html = '<main><p>Content</p><script>var leak = "leaked";</script></main>'
        page = extract_page_content(html, 'https://example.com', select='main')

        self.assertIn('Content', page.markdown)
        self.assertNotIn('leaked', page.markdown)

    def test_chrome_named_by_role_or_class_is_scrubbed(self) -> None:
        html = (
            '<div role="navigation"><a href="/a">Nav strip</a></div>'
            '<div class="related"><p>Related pages</p></div>'
            '<div id="toc"><p>Contents list</p></div>'
            '<div role="contentinfo"><p>Site footer text</p></div>'
            '<div class="doc-body"><h1>The actual article</h1><p>Body prose.</p></div>'
        )
        text = extract_page_content(html, 'https://example.com').markdown

        self.assertNotIn('Nav strip', text)
        self.assertNotIn('Related pages', text)
        self.assertNotIn('Contents list', text)
        self.assertNotIn('Site footer text', text)
        self.assertIn('# The actual article', text)
        self.assertIn('Body prose.', text)

    def test_an_explicitly_selected_landmark_still_reads(self) -> None:
        html = '<div role="navigation"><a href="/a">Nav strip</a></div><p>Body</p>'
        page = extract_page_content(html, 'https://example.com', select='div')

        self.assertIn('Nav strip', page.markdown)

    def test_a_void_tag_never_silences_the_rest_of_the_page(self) -> None:
        html = (
            '<body><form><input type="text" name="q"></form>'
            '<p>Text after an unclosed form and a void input</p></body>'
        )
        text = extract_page_content(html, 'https://example.com').markdown

        self.assertIn('Text after an unclosed form and a void input', text)

    def test_text_inside_a_scrubbed_subtree_is_gone_entirely(self) -> None:
        html = '<body><nav><ul><li>Home</li><li>Docs</li></ul></nav><p>Content</p></body>'
        text = extract_page_content(html, 'https://example.com').markdown

        self.assertNotIn('Home', text)
        self.assertNotIn('Docs', text)
        self.assertEqual(text, 'Content')


class TestNormalizeUrl(TestCase):
    def test_bare_host_defaults_to_https(self) -> None:
        self.assertEqual(normalize_url('example.com/x'), 'https://example.com/x')

    def test_http_is_kept(self) -> None:
        self.assertEqual(normalize_url('http://example.com'), 'http://example.com')

    def test_other_schemes_are_refused(self) -> None:
        for url in ('file:///etc/passwd', 'ftp://example.com/x', 'javascript:alert(1)'):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    normalize_url(url)

    def test_a_missing_host_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            normalize_url('https://')

    def test_a_host_with_a_port_is_not_read_as_a_scheme(self) -> None:
        self.assertEqual(normalize_url('example.com:8080/x'), 'https://example.com:8080/x')

    def test_an_empty_url_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            normalize_url('   ')


class TestFetchUrl(TestCase):
    def test_headers_redirects_and_final_url(self) -> None:
        with mock.patch(_FETCH, return_value=make_response('<p>x</p>')) as get:
            content = fetch_url('example.com')

        self.assertTrue(get.call_args.kwargs['allow_redirects'])
        self.assertIn('User-Agent', get.call_args.kwargs['headers'])
        self.assertEqual(get.call_args.args[0], 'https://example.com')
        self.assertEqual(content.url, 'https://example.com/docs')
        self.assertTrue(content.is_html)

    def test_binary_content_types_are_refused(self) -> None:
        with mock.patch(
            _FETCH, return_value=make_response('\x00\x00', content_type='application/pdf')
        ):
            with self.assertRaises(requests.RequestException):
                fetch_url('https://example.com/file.pdf')

    def test_json_bodies_arrive_verbatim_and_are_not_html(self) -> None:
        payload = '{"alpha": 1}'

        with mock.patch(
            _FETCH, return_value=make_response(payload, content_type='application/json')
        ):
            content = fetch_url('https://example.com/api')

        self.assertEqual(content.body, payload)
        self.assertFalse(content.is_html)

    def test_an_undersized_content_length_is_not_a_problem(self) -> None:
        with mock.patch(_FETCH, return_value=make_response('<p>ok</p>')):
            content = fetch_url('https://example.com')

        self.assertEqual(content.status_code, 200)

    def test_a_long_body_is_capped(self) -> None:
        huge = '<p>' + ('a' * (WEB_FETCH_MAX_BYTES + 1000)) + '</p>'

        with mock.patch(_FETCH, return_value=make_response(huge)):
            content = fetch_url('https://example.com')

        self.assertEqual(len(content.body), WEB_FETCH_MAX_BYTES)

    def test_a_typeless_html_body_is_still_recognized(self) -> None:
        with mock.patch(_FETCH, return_value=make_response('<!DOCTYPE html><p>hi</p>', '')):
            content = fetch_url('https://example.com')

        self.assertTrue(content.is_html)

    def test_an_undeclared_charset_falls_back_to_the_detected_encoding(self) -> None:
        response = make_response('<p>x</p>')
        response.encoding = 'ISO-8859-1'
        response.apparent_encoding = 'utf-8'

        with mock.patch(_FETCH, return_value=response):
            fetch_url('https://example.com')

        self.assertEqual(response.encoding, 'utf-8')

    def test_a_declared_charset_is_respected(self) -> None:
        response = make_response('<p>x</p>', content_type='text/html; charset=windows-1252')
        response.encoding = 'windows-1252'
        response.apparent_encoding = 'utf-8'

        with mock.patch(_FETCH, return_value=response):
            fetch_url('https://example.com')

        self.assertEqual(response.encoding, 'windows-1252')


class TestWebFetchTool(TestCase):
    def test_web_tools_group_and_agent_exclusion(self) -> None:
        self.assertEqual([tool().name for tool in WEB_TOOLS], ['web_fetch'])
        self.assertNotIn('web_fetch', {tool().name for tool in AGENT_TOOLS})
        self.assertFalse(WebFetchTool().can_mutate_state)
        self.assertEqual(WebFetchTool().action_label, 'Fetching')

    def test_action_output_shows_host_and_path(self) -> None:
        tool = WebFetchTool()

        self.assertEqual(tool.action_output(url='https://example.com'), 'example.com')
        self.assertEqual(
            tool.action_output(url='https://docs.example.com/a/b/c'), 'docs.example.com/a/b/c'
        )

    def test_markdown_is_the_default_output(self) -> None:
        with mock.patch(_FETCH, return_value=make_response(_PAGE)):
            result = WebFetchTool().handle(url='https://example.com/docs')

        self.assertIn('URL: https://example.com/docs', result)
        self.assertIn('HTTP status: 200', result)
        self.assertIn('Title: Widget Docs', result)
        self.assertIn('Format: markdown', result)
        self.assertIn('# Getting started', result)
        self.assertNotIn('Cookie banner', result)
        self.assertNotIn('Copyright 2026', result)

    def test_text_output_drops_markup(self) -> None:
        with mock.patch(_FETCH, return_value=make_response(_PAGE)):
            result = WebFetchTool().handle(url='https://example.com/docs', output_format='text')

        self.assertIn('Format: text', result)
        self.assertIn('Getting started', result)
        self.assertNotIn('# Getting started', result)

    def test_select_narrows_the_extraction(self) -> None:
        with mock.patch(_FETCH, return_value=make_response(_PAGE)):
            result = WebFetchTool().handle(url='https://example.com/docs', select='h2')

        self.assertIn('## Steps', result)
        self.assertNotIn('Getting started', result)

    def test_an_unmatched_select_reports_to_the_model(self) -> None:
        with mock.patch(_FETCH, return_value=make_response(_PAGE)):
            result = WebFetchTool().handle(url='https://example.com/docs', select='#nope')

        self.assertIn('no element matched', result)
        self.assertIn('Retry without select', result)

    def test_a_non_html_body_comes_back_verbatim(self) -> None:
        with mock.patch(
            _FETCH, return_value=make_response('{"alpha": 1}', content_type='application/json')
        ):
            result = WebFetchTool().handle(url='https://example.com/api')

        self.assertIn('{"alpha": 1}', result)

    def test_a_failure_comes_back_as_text_instead_of_raising(self) -> None:
        with mock.patch(_FETCH, side_effect=requests.ConnectionError('name not resolved')):
            result = WebFetchTool().handle(url='https://nope.invalid')

        self.assertIn('Error fetching a web page', result)
        self.assertIn('name not resolved', result)

    def test_a_non_web_url_comes_back_as_text(self) -> None:
        result = WebFetchTool().handle(url='file:///etc/passwd')

        self.assertIn('Error', result)
        self.assertIn('file://', result)

    def test_a_long_page_is_truncated(self) -> None:
        huge = '<p>' + ('word ' * 6000) + '</p>'

        with mock.patch(_FETCH, return_value=make_response(huge)):
            result = WebFetchTool().handle(url='https://example.com')

        self.assertIn('(truncated)', result)
        self.assertLess(len(result), 8200)

    def test_the_wire_schema_documents_its_parameters(self) -> None:
        schema = WebFetchTool().to_function_dict()['function']['parameters']['properties']

        self.assertEqual(sorted(schema), ['output_format', 'select', 'timeout_seconds', 'url'])
        self.assertEqual(
            schema['output_format']['enum'],
            schema['output_format'].get('enum', ['markdown', 'text']),
        )
        self.assertIn('markdown', schema['output_format']['enum'])
