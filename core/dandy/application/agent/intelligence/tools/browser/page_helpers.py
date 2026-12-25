from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# provider-documented (Chrome DevTools key event fields); keys outside this
# table are rejected so the model gets guidance instead of a silent no-op.
KEY_DEFINITIONS: dict[str, dict[str, Any]] = {  # DevTools key-event field dicts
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


def key_event_fields(definition: dict[str, Any]) -> dict[str, Any]:
    return {
        'key': definition['key'],
        'code': definition['code'],
        'windowsVirtualKeyCode': definition['windowsVirtualKeyCode'],
        'nativeVirtualKeyCode': definition['windowsVirtualKeyCode'],
    }


def exception_text(exception_details: dict[str, Any]) -> str:
    exception = exception_details.get('exception') or {}
    text = exception.get('description') or exception.get('value')
    if text:
        return str(text).splitlines()[0]
    return str(exception_details.get('text', 'script error'))


def next_screenshot_path(screenshots_directory: Path) -> Path:
    stem = datetime.now(UTC).astimezone().strftime('%Y-%m-%d-%H-%M-%S')
    candidate = screenshots_directory / f'{stem}.png'
    counter = 2

    while candidate.exists():
        candidate = screenshots_directory / f'{stem}-{counter}.png'
        counter += 1

    return candidate
