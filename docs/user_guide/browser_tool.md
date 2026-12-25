# The Browser Tool

The [Coding Agent](coding_agent.md) ships one browser tool, `browser`, that drives a real
Chrome/Chromium/Edge/Brave installation through the DevTools protocol. It is
built for the full agentic loop: open a page, snapshot it, click and type,
screenshot what came back and *look at it*, then close the session — all
across one persistent browser.

There are no extra Python dependencies: Dandy speaks the DevTools protocol
directly over a stdlib WebSocket client and launches the browser you already
have installed.

## Actions

| Action | What it does | Key params |
|---|---|---|
| `open` | Navigate to a URL and return the new page's snapshot | `url` |
| `back` / `forward` | Move through the session history | |
| `snapshot` | The reading action: URL, title, interactive elements, visible text | |
| `get_text` | Visible page text only | |
| `screenshot` | Capture the page as a PNG the agent can see | `full_page` |
| `click` | Click an element | `target` |
| `type` | Focus a field and type into it | `target`, `text` |
| `press_key` | Press a named key (Enter, Tab, Escape, arrows, ...) | `key`, `target` |
| `select` | Choose an option in a `<select>` | `target`, `value` |
| `scroll` | Scroll the page or bring an element into view | `direction`, `amount`, `target` |
| `evaluate` | Run JavaScript in the page and report the value | `code` |
| `close` | End the session, deleting its profile | |

`target` accepts three forms:

- an **`[eN]` handle** from the latest snapshot (the reliable form — handles
  are re-issued by every snapshot);
- a **CSS selector**;
- **`text=Label`**, matching an interactive element by its accessible name.

A snapshot lists the page's interactive elements first — role, accessible
name, href, current value — followed by the visible text, so the agent can
pick a handle and act on it without ever parsing HTML itself. Screenshots are
written under `<project>/.dandy/browser/screenshots/` and handed back through
the same image channel `view_image` uses, so with a VISION model configured
the agent describes what it sees.

## Session lifecycle

The browser is launched once per conversation, detached, with a throwaway
profile under `<project>/.dandy/browser/`. Every action refreshes its activity
stamp; a session idle for more than `BROWSER_IDLE_TIMEOUT_SECONDS` (300) is
reaped — process killed, profile deleted — before the next action starts a
fresh one. A browser that died on its own is detected and restarted rather
than hanging the turn. `Agent.clear()` / `CodingAgent.close()` closes the session
immediately, and `close` does it on request.

## Headed mode and picking the executable

The browser runs headless (`--headless=new`) unless `BROWSER_HEADED = True` is
set in your settings module (or the `dandy.json` fallback). Dandy finds the
executable in this order:

1. the `DANDY_BROWSER_PATH` environment variable;
2. the `BROWSER_PATH` setting;
3. executables on `PATH` (`google-chrome`, `chromium`, `microsoft-edge`,
   `brave-browser`, ...);
4. per-OS install locations on Linux, macOS, and Windows.

Chrome-family only, deliberately: the DevTools protocol is what makes
interactive automation and screenshots possible without a driver dependency,
and Firefox speaks a different protocol (WebDriver BiDi) while Safari exposes
only a sudo-enabled WebDriver — neither offers the headless control this tool
uses. Users of either browser still get the fallback below.

## When no browser is installed

The tool stays useful instead of dead: `open`, `get_text`, and `snapshot` fall
back to a plain HTTP fetch with a dependency-free text extraction, every
result prefixed with a notice that no browser is installed and no JavaScript
ran. Interactive actions (click, type, screenshot, evaluate, ...) report that
a real browser is required and name `DANDY_BROWSER_PATH` so the fix is obvious.
That extraction is the same reader [web_fetch](coding_agent.md#the-toolset) uses — page chrome
(`nav`, `header`, `footer`, `aside`, forms) and payloads (`script`, `style`,
`iframe`) scrubbed out, headings kept as markdown — so the two tools read a
page identically; if you only need to *read* a URL, `web_fetch` is the cheaper
call even when a browser is installed.

## Example

```python
from dandy.application.coding.coding_agent import CodingAgent

agent = CodingAgent()
try:
    result = agent.turn(
        'Open https://example.com in the browser, tell me the page title, '
        'then screenshot the page.'
    )
    print(result.text)
finally:
    agent.close()
```

The story shows `Browsing` beats, the agent reports `Example Domain`, a PNG
lands under `.dandy/browser/screenshots/`, and with a VISION config it also
describes the screenshot.
