from __future__ import annotations

from typing import TYPE_CHECKING

from dandy.interfaces.cli.tui.highlight.patterns import (
    c_family,
    css,
    dockerfile,
    env,
    go,
    graphql,
    hcl,
    html,
    ini,
    javascript,
    json,
    lua,
    makefile,
    markdown,
    mojo,
    php,
    powershell,
    python,
    ruby,
    rust,
    shell,
    sql,
    toml,
    yaml,
    zig,
)

if TYPE_CHECKING:
    import re

_PATTERN_MODULES = (
    python,
    mojo,
    javascript,
    shell,
    powershell,
    dockerfile,
    makefile,
    env,
    ini,
    json,
    yaml,
    toml,
    hcl,
    graphql,
    markdown,
    sql,
    rust,
    go,
    zig,
    c_family,
    ruby,
    php,
    lua,
    html,
    css,
)

LANGUAGE_PATTERNS: dict[str, re.Pattern[str]] = {
    alias: module.PATTERN for module in _PATTERN_MODULES for alias in module.ALIASES
}

__all__ = ['LANGUAGE_PATTERNS']
