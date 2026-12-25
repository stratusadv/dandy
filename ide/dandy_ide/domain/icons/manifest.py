import re
from dataclasses import dataclass, field
from typing import Any

from dandy_ide.domain.theme import Theme

_CURRENT_COLOR_PATTERN = re.compile(r'\bcurrentColor\b', re.IGNORECASE)
_CSS_VAR_PATTERN = re.compile(r'var\(\s*--([a-zA-Z0-9_-]+)\s*(?:,\s*([^)]+?)\s*)?\)')
_BRACE_TOKEN_PATTERN = re.compile(r'\{\{\s*([a-zA-Z0-9_-]+)\s*\}\}')
_HEX_COLOR_PATTERN = re.compile(r'^#[0-9a-fA-F]{6}$')


@dataclass(frozen=True)
class IconManifest:
    aliases: dict[str, str] = field(default_factory=dict)
    roles: dict[str, str] = field(default_factory=dict)
    tokens: dict[str, dict[str, str]] = field(default_factory=dict)
    # Any: per-icon style keys ("tier": str, "normalize": bool) come straight off parsed JSON.
    style: dict[str, dict[str, Any]] = field(default_factory=dict)


def normalize_icon_name(raw_name: str) -> str:
    cleaned = raw_name.strip().replace('\\', '/')
    if cleaned.lower().endswith('.svg'):
        cleaned = cleaned[:-4]
    parts = [segment for segment in cleaned.split('/') if segment]
    if not parts:
        error_message = 'icon name must not be empty'
        raise ValueError(error_message)
    for segment in parts:
        if segment in ('.', '..'):
            error_message = f'icon name must not traverse directories: {raw_name!r}'
            raise ValueError(error_message)
    return '/'.join(parts)


def parse_icon_manifest(
    payload: dict[str, Any],
) -> IconManifest:  # Any: parsed JSON object from icons.json
    aliases: dict[str, str] = {}
    raw_aliases = payload.get('aliases')
    if isinstance(raw_aliases, dict):
        for source_name, target_name in raw_aliases.items():
            if isinstance(source_name, str) and isinstance(target_name, str):
                aliases[normalize_icon_name(source_name)] = normalize_icon_name(target_name)

    roles: dict[str, str] = {}
    raw_roles = payload.get('roles')
    if isinstance(raw_roles, dict):
        for icon_name, role_name in raw_roles.items():
            if isinstance(icon_name, str) and isinstance(role_name, str):
                roles[normalize_icon_name(icon_name)] = role_name.strip()

    tokens: dict[str, dict[str, str]] = {}
    raw_tokens = payload.get('tokens')
    if isinstance(raw_tokens, dict):
        for icon_name, mapping in raw_tokens.items():
            if isinstance(icon_name, str) and isinstance(mapping, dict):
                normalized_icon = normalize_icon_name(icon_name)
                token_map: dict[str, str] = {}
                for token_key, token_value in mapping.items():
                    if isinstance(token_key, str) and isinstance(token_value, str):
                        token_map[token_key.strip()] = token_value.strip()
                if token_map:
                    tokens[normalized_icon] = token_map

    style: dict[str, dict[str, Any]] = {}
    raw_style = payload.get('style')
    if isinstance(raw_style, dict):
        for icon_name, style_entry in raw_style.items():
            if isinstance(icon_name, str) and isinstance(style_entry, dict):
                try:
                    normalized_icon = normalize_icon_name(icon_name)
                except ValueError:
                    continue
                entry: dict[str, Any] = {}
                for key, value in style_entry.items():
                    if not isinstance(key, str):
                        continue
                    if key == 'tier' and isinstance(value, str):
                        entry[key] = value.strip()
                    elif key == 'normalize' and isinstance(value, bool):
                        entry[key] = value
                    elif key not in ('tier', 'normalize') and isinstance(value, str):
                        entry[key.strip()] = value.strip()
                if entry:
                    style[normalized_icon] = entry

    return IconManifest(aliases=aliases, roles=roles, tokens=tokens, style=style)


def merge_icon_manifests(*manifests: IconManifest) -> IconManifest:
    aliases: dict[str, str] = {}
    roles: dict[str, str] = {}
    tokens: dict[str, dict[str, str]] = {}
    style: dict[str, dict[str, Any]] = {}
    for manifest in manifests:
        aliases.update(manifest.aliases)
        roles.update(manifest.roles)
        for icon_name, token_map in manifest.tokens.items():
            merged_tokens = dict(tokens.get(icon_name, {}))
            merged_tokens.update(token_map)
            tokens[icon_name] = merged_tokens
        for icon_name, style_entry in manifest.style.items():
            merged_style = dict(style.get(icon_name, {}))
            merged_style.update(style_entry)
            style[icon_name] = merged_style
    return IconManifest(aliases=aliases, roles=roles, tokens=tokens, style=style)


def resolve_icon_alias(name: str, manifest: IconManifest) -> str:
    current = normalize_icon_name(name)
    visited: set[str] = {current}
    while current in manifest.aliases:
        next_name = manifest.aliases[current]
        if next_name in visited:
            break
        visited.add(next_name)
        current = next_name
    return current


def format_rgb_hex(color: tuple[int, int, int]) -> str:
    red = max(0, min(255, int(color[0])))
    green = max(0, min(255, int(color[1])))
    blue = max(0, min(255, int(color[2])))
    return f'#{red:02x}{green:02x}{blue:02x}'


def _resolve_color_value(
    value: tuple[int, int, int] | str, theme: Theme | None, primary_hex: str
) -> str:
    if isinstance(value, tuple):
        return format_rgb_hex(value)
    stripped = value.strip()
    if stripped.lower() == 'primary':
        return primary_hex
    if _HEX_COLOR_PATTERN.match(stripped):
        return stripped.lower()
    if theme is not None and (stripped in theme.overrides or stripped in theme.palette()):
        return format_rgb_hex(theme.color(stripped))
    return stripped


def _lookup_token_hex(
    token_name: str,
    fallback: str | None,
    primary_hex: str,
    theme: Theme | None,
    token_colors: dict[str, tuple[int, int, int] | str] | None,
) -> str:
    if token_colors is not None and token_name in token_colors:
        return _resolve_color_value(token_colors[token_name], theme, primary_hex)
    normalized_key = token_name.replace('-', '_')
    if token_colors is not None and normalized_key in token_colors:
        return _resolve_color_value(token_colors[normalized_key], theme, primary_hex)
    if normalized_key == 'primary':
        return primary_hex
    if theme is not None:
        theme_palette = theme.palette()
        if token_name in theme.overrides or token_name in theme_palette:
            return format_rgb_hex(theme.color(token_name))
        if normalized_key in theme.overrides or normalized_key in theme_palette:
            return format_rgb_hex(theme.color(normalized_key))
    if fallback is not None and fallback.strip():
        return _resolve_color_value(fallback, theme, primary_hex)
    return primary_hex


def resolve_svg_tokens(
    svg_text: str,
    primary_color: tuple[int, int, int],
    *,
    theme: Theme | None = None,
    token_colors: dict[str, tuple[int, int, int] | str] | None = None,
) -> str:
    primary_hex = format_rgb_hex(primary_color)
    resolved = _CURRENT_COLOR_PATTERN.sub(primary_hex, svg_text)
    resolved = _CSS_VAR_PATTERN.sub(
        lambda match: _lookup_token_hex(
            match.group(1), match.group(2), primary_hex, theme, token_colors
        ),
        resolved,
    )
    return _BRACE_TOKEN_PATTERN.sub(
        lambda match: _lookup_token_hex(match.group(1), None, primary_hex, theme, token_colors),
        resolved,
    )
