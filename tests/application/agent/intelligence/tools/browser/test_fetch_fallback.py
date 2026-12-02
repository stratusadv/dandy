from unittest import TestCase, mock

import requests

from dandy.application.agent.intelligence.tools.browser.fetch_fallback import (
    extract_page_text,
    fetch_page,
    render_page,
)

_HTML = """
<!DOCTYPE html>
<html>
<head>
  <title>  Widget  Docs  </title>
  <script>var secret = "hidden from text";</script>
  <style>.x { color: red }</style>
</head>
<body>
  <h1>Getting started</h1>
  <p>Install the    widget with the installer.</p>
  <ul>
    <li>Step one</li>
    <li>Step two</li>
  </ul>
  <a href="/guide">Guide</a>
  <a href="https://other.example/x">External</a>
  <a href="#">(empty)</a>
</body>
</html>
"""


class TestExtraction(TestCase):
    def test_title_is_collapsed(self) -> None:
        page = extract_page_text(_HTML, 'https://example.com/docs')

        self.assertEqual(page.title, 'Widget Docs')

    def test_visible_text_keeps_structure_and_drops_script_and_style(self) -> None:
        page = extract_page_text(_HTML, 'https://example.com/docs')
        text = page.text

        self.assertIn('# Getting started', text)
        self.assertIn('Install the widget with the installer.', text)
        self.assertIn('Step one', text)
        self.assertNotIn('hidden from text', text)
        self.assertNotIn('color: red', text)

    def test_links_keep_labels_and_raw_hrefs(self) -> None:
        page = extract_page_text(_HTML, 'https://example.com/docs')

        self.assertIn(('Guide', '/guide'), page.links)
        self.assertIn(('External', 'https://other.example/x'), page.links)


class TestRendering(TestCase):
    def test_render_includes_url_status_title_text_and_links(self) -> None:
        page = extract_page_text(_HTML, 'https://example.com/docs', status_code=200)
        rendered = render_page(page)

        self.assertIn('URL: https://example.com/docs', rendered)
        self.assertIn('HTTP status: 200', rendered)
        self.assertIn('Title: Widget Docs', rendered)
        self.assertIn('--- page text ---', rendered)
        self.assertIn('- Guide -> https://example.com/guide', rendered)
        self.assertIn('- External -> https://other.example/x', rendered)

    def test_relative_links_resolve_against_the_page_url(self) -> None:
        html = '<a href="guide">Guide</a>'
        page = extract_page_text(html, 'https://example.com/docs/index')
        rendered = render_page(page)

        self.assertIn('https://example.com/docs/guide', rendered)

    def test_link_list_is_capped_with_a_notice(self) -> None:
        html = ''.join(f'<a href="/p{i}">p{i}</a>' for i in range(60))
        page = extract_page_text(html, 'https://example.com')
        rendered = render_page(page, link_limit=40)

        self.assertIn('... and 20 more links', rendered)

    def test_long_text_is_capped(self) -> None:
        page = extract_page_text(f'<p>{"word " * 5000}</p>', 'https://example.com')
        rendered = render_page(page)

        self.assertLess(len(rendered), 8000)


class TestFetch(TestCase):
    def make_response(
        self,
        text: str,
        content_type: str = 'text/html',
        url: str = 'https://example.com',
        status: int = 200,
    ) -> mock.Mock:
        response = mock.Mock()
        response.text = text
        response.headers = {'content-type': content_type}
        response.url = url
        response.status_code = status
        return response

    def test_schemeless_urls_default_to_https(self) -> None:
        with mock.patch(
            'dandy.application.agent.intelligence.tools.web.fetch.requests.get',
            return_value=self.make_response('<title>x</title>'),
        ) as get:
            fetch_page('example.com')

        self.assertEqual(get.call_args.args[0], 'https://example.com')

    def test_non_text_content_types_are_refused(self) -> None:
        with mock.patch(
            'dandy.application.agent.intelligence.tools.web.fetch.requests.get',
            return_value=self.make_response(b'\x00', content_type='application/octet-stream'),
        ):
            with self.assertRaises(requests.RequestException):
                fetch_page('https://example.com/file.bin')

    def test_redirect_url_is_reported(self) -> None:
        with mock.patch(
            'dandy.application.agent.intelligence.tools.web.fetch.requests.get',
            return_value=self.make_response('<p>moved</p>', url='https://final.example/page'),
        ):
            page = fetch_page('https://start.example')

        self.assertEqual(page.url, 'https://final.example/page')

    def test_a_sentry_status_is_carried_through(self) -> None:
        with mock.patch(
            'dandy.application.agent.intelligence.tools.web.fetch.requests.get',
            return_value=self.make_response('<p>gone</p>', status=404),
        ):
            page = fetch_page('https://example.com/missing')

        self.assertEqual(page.status_code, 404)
