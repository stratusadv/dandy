import base64
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dandy.application.agent.intelligence.tools.browser.cdp import (
    BrowserConnectionError,
    BrowserError,
    DevToolsClient,
)
from dandy.shared.cancellation import stop_signal
from dandy.shared.constants import BROWSER_PAGE_LOAD_TIMEOUT_SECONDS
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError

# How many interactive elements a snapshot lists before it stops.
_ELEMENT_LIMIT = 200

# Cap visible body text transferred across DevTools during a snapshot.
_MAX_SNAPSHOT_TEXT_CHARACTERS = 50_000

# Pixels a bare scroll moves when the model does not name an amount.
_SCROLL_DEFAULT_PIXELS = 600

# A short settle after `load` so single-page apps have painted something.
_NAVIGATION_SETTLE_SECONDS = 0.5
_READY_STATE_POLL_SECONDS = 0.05

# The JS every action evaluates first; it defines the helpers the action
# bodies use. Each navigation gives the page a fresh context, so the guard
# only matters for repeated calls on the same page.
_JS_LIBRARY = """
if (!window.__dandy) {
  window.__dandy = {
    registry: [],
    interactiveSelector: [
      'a[href]', 'button', 'input', 'textarea', 'select', 'summary',
      '[role=button]', '[role=link]', '[role=checkbox]', '[role=radio]',
      '[role=combobox]', '[role=listbox]', '[role=menuitem]', '[role=option]',
      '[role=tab]', '[role=textbox]', '[role=searchbox]', '[role=switch]',
      '[role=slider]', '[role=treeitem]', '[onclick]', '[contenteditable=true]',
      '[tabindex]:not([tabindex="-1"])'
    ].join(','),
    isVisible(el) {
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden') return false;
      if (parseFloat(style.opacity) === 0) return false;
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    },
    roleOf(el) {
      const explicit = el.getAttribute('role');
      if (explicit) return explicit;
      const tag = el.tagName.toLowerCase();
      if (tag === 'a' && el.hasAttribute('href')) return 'link';
      if (tag === 'button' || tag === 'summary') return 'button';
      if (tag === 'select') return 'combobox';
      if (tag === 'textarea') return 'textbox';
      if (el.isContentEditable) return 'textbox';
      if (tag === 'input') {
        const type = (el.getAttribute('type') || 'text').toLowerCase();
        if (['hidden'].includes(type)) return 'hidden';
        if (['button', 'submit', 'reset', 'image', 'file'].includes(type)) return 'button';
        if (type === 'checkbox') return 'checkbox';
        if (type === 'radio') return 'radio';
        if (type === 'range') return 'slider';
        return 'textbox';
      }
      return 'generic';
    },
    nameOf(el) {
      const aria = (el.getAttribute('aria-label') || '').trim();
      if (aria) return aria;
      if (el.labels && el.labels.length) {
        const label = el.labels[0].textContent.trim();
        if (label) return label.slice(0, 100);
      }
      const text = (el.textContent || '').trim().replace(/\\s+/g, ' ');
      if (text) return text.slice(0, 100);
      for (const attr of ['placeholder', 'alt', 'title', 'value', 'name']) {
        const value = (el.getAttribute(attr) || '').trim();
        if (value) return value.slice(0, 100);
      }
      return '';
    },
    isEditable(el) {
      const tag = el.tagName.toLowerCase();
      return tag === 'input' || tag === 'textarea' || el.isContentEditable === true;
    },
    resolve(target) {
      if (!target) return null;
      if (/^e\\d+$/.test(target)) return this.registry[parseInt(target.slice(1), 10)] || null;
      if (target.startsWith('text=')) {
        const wanted = target.slice(5).trim().toLowerCase();
        const candidates = Array.from(document.querySelectorAll(this.interactiveSelector));
        return candidates.find((el) => this.nameOf(el).toLowerCase() === wanted) ||
          candidates.find((el) => this.nameOf(el).toLowerCase().includes(wanted)) || null;
      }
      try {
        return document.querySelector(target);
      } catch (error) {
        return null;
      }
    },
    missing(target) {
      const lead = 'no element matched "' + target + '"';
      return { error: lead + '; take a snapshot for the [eN] handles' };
    },
    describe(el) {
      const info = { role: this.roleOf(el), name: this.nameOf(el) };
      const tag = el.tagName ? el.tagName.toLowerCase() : '';
      if (tag === 'input') info.type = el.getAttribute('type') || 'text';
      const href = el.getAttribute ? el.getAttribute('href') : null;
      if (href) info.href = href;
      if (typeof el.value === 'string' && el.value) info.value = el.value.slice(0, 100);
      return info;
    }
  };
}
"""

_SNAPSHOT_BODY = """
const dandy = window.__dandy;
dandy.registry = [];
const elements = [];
const limit = __ELEMENT_LIMIT__;
for (const el of document.querySelectorAll(dandy.interactiveSelector)) {
  if (elements.length >= limit) break;
  if (!dandy.isVisible(el) || dandy.roleOf(el) === 'hidden') continue;
  const index = elements.length;
  dandy.registry[index] = el;
  const info = dandy.describe(el);
  elements.push({ handle: 'e' + index, role: info.role, name: info.name,
                  href: info.href || null, value: info.value || null });
}
const rawText = document.body ? document.body.innerText : '';
const bodyText = rawText.length > __TEXT_LIMIT__ ? rawText.slice(0, __TEXT_LIMIT__) : rawText;
return { url: location.href, title: document.title, elements: elements, text: bodyText };
"""

_PAGE_INFO_BODY = """
return { url: location.href, title: document.title };
"""

_READY_STATE_BODY = """
return document.readyState;
"""

_CLICK_BODY = """
const dandy = window.__dandy;
const el = dandy.resolve(__TARGET__);
if (!el) return dandy.missing(__TARGET__);
el.scrollIntoView({ block: 'center', inline: 'center' });
el.click();
return { clicked: dandy.describe(el) };
"""

_FOCUS_BODY = """
const dandy = window.__dandy;
const el = dandy.resolve(__TARGET__);
if (!el) return dandy.missing(__TARGET__);
if (!dandy.isEditable(el)) {
  return { error: 'the element is not an input, textarea, or contenteditable' };
}
el.scrollIntoView({ block: 'center', inline: 'center' });
el.focus();
return { focused: dandy.describe(el) };
"""

_FOCUS_ANY_BODY = """
const dandy = window.__dandy;
const el = dandy.resolve(__TARGET__);
if (!el) return dandy.missing(__TARGET__);
el.scrollIntoView({ block: 'center', inline: 'center' });
el.focus();
return { focused: dandy.describe(el) };
"""

_SELECT_BODY = """
const dandy = window.__dandy;
const el = dandy.resolve(__TARGET__);
if (!el) return dandy.missing(__TARGET__);
if (el.tagName.toLowerCase() !== 'select') return { error: 'the element is not a <select>' };
const wanted = __VALUE__.toLowerCase();
const options = Array.from(el.options);
const option =
  options.find((o) => (o.value || '').toLowerCase() === wanted) ||
  options.find((o) => (o.textContent || '').trim().toLowerCase() === wanted) ||
  options.find((o) => (o.textContent || '').trim().toLowerCase().includes(wanted));
if (!option) {
  return { error: 'no option matched "' + __VALUE__ + '"',
           options: options.map((o) => (o.textContent || '').trim()).filter(Boolean).slice(0, 50) };
}
el.value = option.value;
el.dispatchEvent(new Event('input', { bubbles: true }));
el.dispatchEvent(new Event('change', { bubbles: true }));
return { selected: (option.textContent || '').trim() };
"""

_SCROLL_BODY = """
if (__HAS_TARGET__) {
  const dandy = window.__dandy;
  const el = dandy.resolve(__TARGET__);
  if (!el) return dandy.missing(__TARGET__);
  el.scrollIntoView({ block: 'center', inline: 'center' });
  return { scrolled: 'element scrolled into view' };
}
const mode = __MODE__;
if (mode === 'top') window.scrollTo(0, 0);
else if (mode === 'bottom') window.scrollTo(0, document.documentElement.scrollHeight);
else if (mode === 'up') window.scrollBy(0, -__AMOUNT__);
else window.scrollBy(0, __AMOUNT__);
return { scrolled: mode };
"""

_EVALUATE_BODY = """
return (() => {
__CODE__
})();
"""

# Keys the press_key action knows by name, mapped to the DevTools key event
# fields. Keys outside this table are rejected so the model gets guidance
# instead of a silent no-op.
_KEY_DEFINITIONS: dict[str, dict[str, Any]] = {
    'Enter': {'key': 'Enter', 'code': 'Enter', 'windowsVirtualKeyCode': 13, 'text': '\r'},
    'Tab': {'key': 'Tab', 'code': 'Tab', 'windowsVirtualKeyCode': 9},
    'Escape': {'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27},
    'Backspace': {'key': 'Backspace', 'code': 'Backspace', 'windowsVirtualKeyCode': 8},
    'Delete': {'key': 'Delete', 'code': 'Delete', 'windowsVirtualKeyCode': 46},
    'ArrowUp': {'key': 'ArrowUp', 'code': 'ArrowUp', 'windowsVirtualKeyCode': 38},
    'ArrowDown': {'key': 'ArrowDown', 'code': 'ArrowDown', 'windowsVirtualKeyCode': 40},
    'ArrowLeft': {'key': 'ArrowLeft', 'code': 'ArrowLeft', 'windowsVirtualKeyCode': 37},
    'ArrowRight': {'key': 'ArrowRight', 'code': 'ArrowRight', 'windowsVirtualKeyCode': 39},
    'Home': {'key': 'Home', 'code': 'Home', 'windowsVirtualKeyCode': 36},
    'End': {'key': 'End', 'code': 'End', 'windowsVirtualKeyCode': 35},
    'PageUp': {'key': 'PageUp', 'code': 'PageUp', 'windowsVirtualKeyCode': 33},
    'PageDown': {'key': 'PageDown', 'code': 'PageDown', 'windowsVirtualKeyCode': 34},
    'Space': {'key': ' ', 'code': 'Space', 'windowsVirtualKeyCode': 32, 'text': ' '},
}


class PageActions:
    """The browser actions a live page answers, on top of one DevTools session."""

    def __init__(self, client: DevToolsClient) -> None:
        self._client = client

    def evaluate(
        self, body: str, timeout_seconds: float | None = None, include_library: bool = True
    ) -> Any:
        if include_library:
            expression = f'{_JS_LIBRARY}\n(() => {{\n{body}\n}})()'
        else:
            expression = f'(() => {{\n{body}\n}})()'

        result = self._client.send_command(
            'Runtime.evaluate',
            {'expression': expression, 'returnByValue': True},
            timeout_seconds=timeout_seconds,
        )

        exception_details = result.get('exceptionDetails')

        if exception_details:
            detail = _exception_text(exception_details)
            message = f'Page script failed: {json.dumps(body)[:200]} ({detail})'
            raise BrowserError(message)

        return (result.get('result') or {}).get('value')

    def page_info(self) -> dict[str, Any]:
        return self.evaluate(_PAGE_INFO_BODY, include_library=False) or {}

    def ready_state(self, timeout_seconds: float | None = None) -> str:
        return str(
            self.evaluate(_READY_STATE_BODY, timeout_seconds=timeout_seconds, include_library=False)
            or ''
        )

    def wait_for_load(
        self,
        timeout_seconds: float | None = None,
        *,
        initial_wait_seconds: float = _READY_STATE_POLL_SECONDS,
    ) -> None:
        """Wait for a navigation to begin, reach readyState 'complete', and settle."""
        load_timeout = timeout_seconds if timeout_seconds is not None else _page_load_timeout()
        deadline = time.monotonic() + load_timeout

        if initial_wait_seconds > 0:
            if stop_signal.is_set():
                raise RunStoppedError(RUN_STOPPED_MESSAGE)
            time.sleep(min(initial_wait_seconds, max(0.0, load_timeout)))

        while True:
            if stop_signal.is_set():
                raise RunStoppedError(RUN_STOPPED_MESSAGE)

            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                break

            try:
                if self.ready_state(timeout_seconds=remaining) == 'complete':
                    break
                time.sleep(min(_READY_STATE_POLL_SECONDS, max(0.0, deadline - time.monotonic())))

            except (BrowserConnectionError, RunStoppedError):
                raise

            except BrowserError:
                time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))

        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        time.sleep(_NAVIGATION_SETTLE_SECONDS)

    def navigate(self, url: str, timeout_seconds: float | None = None) -> dict[str, Any]:
        self._client.send_command('Page.navigate', {'url': url})
        self.wait_for_load(timeout_seconds=timeout_seconds)
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        body = _SNAPSHOT_BODY.replace('__ELEMENT_LIMIT__', str(_ELEMENT_LIMIT)).replace(
            '__TEXT_LIMIT__', str(_MAX_SNAPSHOT_TEXT_CHARACTERS)
        )
        return self.evaluate(body) or {}

    def click(self, target: str) -> dict[str, Any]:
        return self.evaluate(_CLICK_BODY.replace('__TARGET__', json.dumps(target))) or {}

    def focus(self, target: str) -> dict[str, Any]:
        return self.evaluate(_FOCUS_BODY.replace('__TARGET__', json.dumps(target))) or {}

    def insert_text(self, text: str) -> None:
        self._client.send_command('Input.insertText', {'text': text})

    def select_option(self, target: str, value: str) -> dict[str, Any]:
        return (
            self.evaluate(
                _SELECT_BODY.replace('__TARGET__', json.dumps(target)).replace(
                    '__VALUE__', json.dumps(value)
                )
            )
            or {}
        )

    def scroll(self, mode: str, target: str, amount: int) -> dict[str, Any]:
        resolved_amount = amount if amount > 0 else _SCROLL_DEFAULT_PIXELS

        return (
            self.evaluate(
                _SCROLL_BODY.replace('__HAS_TARGET__', 'true' if target else 'false')
                .replace('__TARGET__', json.dumps(target))
                .replace('__MODE__', json.dumps(mode))
                .replace('__AMOUNT__', str(resolved_amount))
            )
            or {}
        )

    def press_key(self, key: str, target: str) -> dict[str, Any]:
        definition = _KEY_DEFINITIONS.get(key)

        if definition is None:
            known = ', '.join(_KEY_DEFINITIONS)
            return {'error': f'unknown key "{key}"; known keys: {known}'}

        if target:
            focus_result = self.evaluate(_FOCUS_ANY_BODY.replace('__TARGET__', json.dumps(target)))

            if isinstance(focus_result, dict) and focus_result.get('error'):
                return focus_result

        key_down: dict[str, Any] = {'type': 'keyDown', **_key_event_fields(definition)}

        if 'text' in definition:
            key_down['text'] = definition['text']

        self._client.send_command('Input.dispatchKeyEvent', key_down)
        self._client.send_command(
            'Input.dispatchKeyEvent', {'type': 'keyUp', **_key_event_fields(definition)}
        )

        return {'pressed': key}

    def evaluate_script(self, code: str) -> Any:
        return self.evaluate(_EVALUATE_BODY.replace('__CODE__', code), include_library=False)

    def screenshot(self, full_page: bool, screenshots_directory: Path) -> Path:
        result = self._client.send_command(
            'Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': bool(full_page)}
        )

        data = result.get('data')

        if not data:
            message = 'the browser returned no screenshot data'
            raise BrowserError(message)

        screenshots_directory.mkdir(parents=True, exist_ok=True)
        path = _next_screenshot_path(screenshots_directory)
        path.write_bytes(base64.b64decode(data))

        return path


def _key_event_fields(definition: dict[str, Any]) -> dict[str, Any]:
    return {
        'key': definition['key'],
        'code': definition['code'],
        'windowsVirtualKeyCode': definition['windowsVirtualKeyCode'],
        'nativeVirtualKeyCode': definition['windowsVirtualKeyCode'],
    }


def _exception_text(exception_details: dict[str, Any]) -> str:
    exception = exception_details.get('exception') or {}
    text = exception.get('description') or exception.get('value')
    if text:
        return str(text).splitlines()[0]
    return str(exception_details.get('text', 'script error'))


def _next_screenshot_path(screenshots_directory: Path) -> Path:
    stem = datetime.now(UTC).astimezone().strftime('%Y-%m-%d-%H-%M-%S')
    candidate = screenshots_directory / f'{stem}.png'
    counter = 2

    while candidate.exists():
        candidate = screenshots_directory / f'{stem}-{counter}.png'
        counter += 1

    return candidate


def _page_load_timeout() -> float:
    return float(BROWSER_PAGE_LOAD_TIMEOUT_SECONDS)
