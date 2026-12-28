import json
from typing import Any, Literal

from dandy.application.agent.intelligence.tools.browser.discovery import (
    browser_install_hint,
    find_browser_executable,
)
from dandy.application.agent.intelligence.tools.browser.fetch_fallback import (
    fetch_page,
    render_page,
)
from dandy.application.agent.intelligence.tools.browser.page import PageActions
from dandy.application.agent.intelligence.tools.browser.session import browser_session
from dandy.application.agent.intelligence.tools.paths import to_display_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.intelligence.tools.web.fetch import normalize_url
from dandy.application.agent.intelligence.tools.web.url_policy import validate_browser_host
from dandy.domain.tool.tool import BaseTool, ToolResult

BrowserAction = Literal[
    'open',
    'back',
    'forward',
    'snapshot',
    'get_text',
    'screenshot',
    'click',
    'type',
    'press_key',
    'select',
    'scroll',
    'evaluate',
    'close',
]

_FALLBACK_ACTIONS = frozenset({'open', 'get_text', 'snapshot', 'close'})

_SCROLL_MODES = ('down', 'up', 'top', 'bottom')

_INTERACTIVE_PAGE_ACTIONS_HELP = (
    'Clicks, typing, screenshots, and scripts need a real browser; the no-browser fallback '
    f'only reads static pages. {browser_install_hint()}'
)


class BrowserTool(BaseTool):
    name = 'browser'
    description = (
        'Drive a real Chrome/Chromium/Edge/Brave browser through one persistent session: '
        'open a URL, snapshot the page (interactive [eN] element handles plus visible text), '
        'click/type/select/press_key/scroll by element handle, selector, or text= match, '
        'screenshot the page (returned as an image you can inspect), evaluate JS, go back or '
        'forward, and close the session. The browser stays open between calls; an idle one is '
        'reaped automatically. Prefer snapshot over screenshot for reading, screenshots for '
        'visual layout. When no browser is installed, open/get_text/snapshot fall back to a '
        'plain HTTP text extraction (no JavaScript) and the other actions report that a '
        'browser is required.'
    )

    action_label = 'Browsing'
    can_mutate_state = True
    can_affect_system = True

    def __init__(self, session: Any | None = None) -> None:
        # Dynamic seam: an injected stand-in for the BrowserSession singleton; the
        # test fakes deliberately do not share its type.
        self.session: Any = session if session is not None else browser_session

        super().__init__()

    def action_output(self, **kwargs: Any) -> str:
        action = kwargs.get('action', '')
        detail = (
            kwargs.get('url')
            or kwargs.get('target')
            or kwargs.get('key')
            or kwargs.get('text')
            or ''
        )
        return f'{action} {detail}'.strip()

    def handle(
        self,
        action: BrowserAction,
        url: str = '',
        target: str = '',
        text: str = '',
        key: str = '',
        code: str = '',
        value: str = '',
        direction: str = 'down',
        amount: int = 0,
        full_page: bool = False,
    ) -> str | ToolResult:
        return self._run(action, url, target, text, key, code, value, direction, amount, full_page)

    @tool_error('browsing')
    def _run(
        self,
        action: BrowserAction,
        url: str,
        target: str,
        text: str,
        key: str,
        code: str,
        value: str,
        direction: str,
        amount: int,
        full_page: bool,
    ) -> str | ToolResult:
        if not self.session.is_running and find_browser_executable() is None:
            return self._handle_fallback(action, url)

        return self._handle_live(
            action, url, target, text, key, code, value, direction, amount, full_page
        )

    def _handle_live(
        self,
        action: BrowserAction,
        url: str,
        target: str,
        text: str,
        key: str,
        code: str,
        value: str,
        direction: str,
        amount: int,
        full_page: bool,
    ) -> str | ToolResult:
        if action == 'close':
            self.session.close()
            return 'Browser session closed.'

        try:
            page = PageActions(self.session.ensure())

            if action == 'open':
                normalized_url = self._normalize_url(url)
                validate_browser_host(normalized_url)
                return self._render_page_info(page.navigate(normalized_url))

            if action in ('back', 'forward'):
                page.evaluate(f'history.{action}()')
                page.wait_for_load()
                return self._render_page_info(page.snapshot())

            if action == 'snapshot':
                return self._render_page_info(page.snapshot())

            if action == 'get_text':
                return self._render_page_text(page.snapshot() or {})

            if action == 'screenshot':
                return self._render_screenshot(page, full_page)

            if action == 'click':
                return self._render_action_result('click', target, page.click(target))

            if action == 'type':
                return self._handle_type(page, target, text)

            if action == 'press_key':
                return self._render_action_result('press_key', target, page.press_key(key, target))

            if action == 'select':
                result = page.select_option(target, value)
                return self._render_action_result('select', target, result)

            if action == 'scroll':
                mode = direction if direction in _SCROLL_MODES else 'down'
                return self._render_action_result(
                    'scroll', target, page.scroll(mode, target, amount)
                )

            if action == 'evaluate':
                return self._render_evaluation(page.evaluate_script(code))

            return f'Error: unsupported browser action "{action}".'

        finally:
            self.session.touch()

    def _render_screenshot(self, page: PageActions, full_page: bool) -> ToolResult:
        path = page.screenshot(full_page, self.session.screenshots_directory)
        info = page.page_info()

        return ToolResult(
            text=(
                f'Screenshot of {info.get("url", "the page")} saved to "{to_display_path(path)}"'
            ),
            image_file_paths=(path,),
        )

    def _handle_type(self, page: PageActions, target: str, text: str) -> str:
        if not target:
            return 'Error: the type action needs a "target" (an [eN] handle from a snapshot).'

        focus_result = page.focus(target)

        if isinstance(focus_result, dict) and focus_result.get('error'):
            return f'Error typing: {focus_result["error"]}'

        page.insert_text(text)

        return f'Typed into {target}: "{_clip(text, 80)}"'

    def _handle_fallback(self, action: BrowserAction, url: str) -> str:
        if action not in _FALLBACK_ACTIONS:
            help_text = _INTERACTIVE_PAGE_ACTIONS_HELP
            return f'Error: the "{action}" action needs a real browser. {help_text}'

        if action == 'close':
            return 'No browser was running (nothing to close).'

        if not url:
            return 'Error: this action needs a "url".'

        try:
            page = fetch_page(self._normalize_url(url))

        except (ValueError, OSError) as error:
            # stdlib-documented: requests errors subclass OSError and
            # RunStoppedError is neither, so a stop aborts the turn instead of
            # becoming tool output.
            return f'Error fetching {url}: {error}'

        notice = '[no browser installed: static HTTP text extraction, no JavaScript executed]\n'

        return f'{notice}{render_page(page)}'

    @staticmethod
    def _normalize_url(url: str) -> str:
        return normalize_url(url)

    @staticmethod
    def _render_page_info(info: dict[str, Any]) -> str:
        # Dynamic seam: the DevTools/snapshot JSON payload rendered for the model.
        if not info:
            return 'Error: the page returned no information.'

        lines = [f'URL: {info.get("url", "")}', f'Title: {info.get("title", "")}']

        elements = info.get('elements') or []

        if elements:
            lines.extend(['', '--- interactive elements ---'])
            lines.extend(_render_element(element) for element in elements)

        body = (info.get('text') or '').strip() or '(no visible text)'

        lines.extend(['', '--- page text ---', body])

        return '\n'.join(lines)

    @staticmethod
    def _render_page_text(info: dict[str, Any]) -> str:
        # Dynamic seam: the DevTools/snapshot JSON payload rendered for the model.
        body = (info.get('text') or '').strip() or '(no visible text)'
        return f'URL: {info.get("url", "")}\nTitle: {info.get("title", "")}\n\n{body}'

    @staticmethod
    def _render_action_result(action: str, target: str, result: dict[str, Any]) -> str:
        # Dynamic seam: the injected-JS result payload, error key or all.
        if isinstance(result, dict) and result.get('error'):
            return f'Error in {action}: {result["error"]}'

        detail = json.dumps(result, ensure_ascii=False) if result else 'done'

        return f'{action} on {target or "page"}: {_clip(detail, 400)}'

    @staticmethod
    def _render_evaluation(result: Any) -> str:
        # Dynamic seam: whatever value the page script returned, any JSON type.
        if result is None:
            return 'evaluated: (undefined/null)'

        if isinstance(result, str):
            return f'evaluated: {_clip(result, 4000)}'

        return f'evaluated: {_clip(json.dumps(result, ensure_ascii=False, default=str), 4000)}'


def _render_element(element: dict[str, Any]) -> str:
    # Dynamic seam: one element record from the injected snapshot script.
    role = element.get('role', 'generic')
    name = element.get('name') or ''
    parts = [f'[{element.get("handle", "?")}]', role, f'"{name}"' if name else '']

    if element.get('href'):
        parts.append(f'-> {_clip(str(element["href"]), 80)}')

    if element.get('value'):
        parts.append(f'value="{_clip(str(element["value"]), 40)}"')

    return ' '.join(part for part in parts if part)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else f'{text[:limit]}...'
