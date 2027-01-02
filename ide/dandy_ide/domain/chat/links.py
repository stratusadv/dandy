from collections.abc import Sequence
from dataclasses import dataclass
import re
from urllib.parse import unquote

from dandy_ide.domain.serialization import JsonObject

IDE_LINK_KINDS: frozenset[str] = frozenset(
    {'file', 'changes', 'chat', 'spec', 'plan', 'task', 'deviation', 'setting'}
)
_IDE_KIND_ALIASES: dict[str, str] = {
    'files': 'file',
    'path': 'file',
    'dir': 'file',
    'folder': 'file',
    'specs': 'spec',
    'plans': 'plan',
    'tasks': 'task',
    'deviations': 'deviation',
    'chats': 'chat',
    'settings': 'setting',
    'git': 'changes',
    'diff': 'changes',
}

_MARKDOWN_LINK_PATTERN = re.compile(
    r'\[([^\]]+)\]\(ide://([a-z_]+)(?:/([^\)\s]*))?\)', re.IGNORECASE
)
_GENERIC_MARKDOWN_LINK_PATTERN = re.compile(r'\[([^\]]+)\]\(([^\)\s]+)\)')
_IDE_URL_PATTERN = re.compile(r'^ide://([a-z_]+)(?:/([^\s]*))?$', re.IGNORECASE)
_EXTERNAL_SCHEME_PATTERN = re.compile(r'^[a-zA-Z][a-zA-Z0-9+.-]*://')
_FILE_LINE_SUFFIX_PATTERN = re.compile(
    r'(?:#L?(\d+)(?:-L?(\d+))?|\?line=(\d+)(?:-(\d+))?|:(\d+)(?::\d+)?(?:-(\d+)(?::\d+)?)?)$',
    re.IGNORECASE,
)
_KNOWN_EXTENSIONLESS_FILENAMES: frozenset[str] = frozenset(
    {
        'justfile',
        '.justfile',
        'makefile',
        'dockerfile',
        'containerfile',
        'crushrc',
        'readme',
        'license',
        'procfile',
        'gemfile',
        'rakefile',
    }
)
_KNOWN_FILE_LINE_EXTENSIONS: frozenset[str] = frozenset(
    {
        'py',
        'pyi',
        'js',
        'jsx',
        'mjs',
        'cjs',
        'ts',
        'tsx',
        'vue',
        'svelte',
        'json',
        'jsonc',
        'jsonl',
        'md',
        'markdown',
        'mdx',
        'pmd',
        'rst',
        'txt',
        'html',
        'htm',
        'xml',
        'svg',
        'css',
        'scss',
        'sass',
        'less',
        'toml',
        'yaml',
        'yml',
        'ini',
        'cfg',
        'conf',
        'env',
        'sql',
        'sh',
        'bash',
        'zsh',
        'fish',
        'ps1',
        'bat',
        'cmd',
        'c',
        'h',
        'cpp',
        'hpp',
        'cc',
        'cxx',
        'cs',
        'java',
        'kt',
        'kts',
        'go',
        'rs',
        'rb',
        'swift',
        'php',
        'lua',
        'r',
        'zig',
        'ex',
        'exs',
        'erl',
        'hs',
        'ml',
        'scala',
        'clj',
        'dart',
        'dockerfile',
        'containerfile',
        'just',
        'mk',
        'cmake',
        'proto',
        'graphql',
        'gql',
        'tf',
        'tfvars',
        'nix',
        'lock',
        'csv',
        'tsv',
        'log',
        'png',
        'jpg',
        'jpeg',
        'webp',
        'gif',
        'bmp',
    }
)
_PLAIN_FILE_LINE_PATTERN = re.compile(
    r'(?<![A-Za-z0-9_./:-])'
    r'((?:(?:\.\.?/|[A-Za-z0-9_.-]+/)*'
    r'(?:[A-Za-z0-9_.-]+\.[A-Za-z][A-Za-z0-9]{0,12}|[A-Za-z][A-Za-z0-9_.-]*))'
    r'(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?(?:-\d+(?::\d+)?)?))'
    r'(?![A-Za-z0-9_/#])'
)
_FENCED_CODE_BLOCK_PATTERN = re.compile(
    r'(^|\n)[ \t]*([`~]{3,})[^\n]*\n.*?(?:\n[ \t]*\2[ \t]*(?=\n|$)|$)', re.DOTALL
)


@dataclass(frozen=True)
class IdeLink:
    label: str
    kind: str
    target: str = ''
    line: int | None = None
    end_line: int | None = None

    def to_dict(self) -> JsonObject:
        payload: JsonObject = {'label': self.label, 'kind': self.kind, 'target': self.target}
        if self.line is not None:
            payload['line'] = self.line
        if self.end_line is not None:
            payload['end_line'] = self.end_line
        return payload

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'IdeLink | None':
        kind = str(data.get('kind') or '').strip().lower()
        if kind not in IDE_LINK_KINDS:
            return None
        label = str(data.get('label') or '').strip()
        target = str(data.get('target') or '').strip()
        raw_line = data.get('line')
        line = int(raw_line) if isinstance(raw_line, int) and raw_line > 0 else None
        raw_end = data.get('end_line')
        end_line = (
            int(raw_end)
            if isinstance(raw_end, int) and line is not None and raw_end >= line
            else None
        )
        if not label:
            label = target or kind
        return cls(label=label, kind=kind, target=target, line=line, end_line=end_line)


def _normalize_ide_kind(raw_kind: str) -> str | None:
    lowered = raw_kind.strip().lower()
    canonical = _IDE_KIND_ALIASES.get(lowered, lowered)
    return canonical if canonical in IDE_LINK_KINDS else None


def _normalize_file_target(raw_target: str) -> str:
    normalized = unquote(raw_target).strip().replace('\\', '/')
    while '//' in normalized:
        normalized = normalized.replace('//', '/')
    while normalized.startswith('./'):
        normalized = normalized[2:]
    if len(normalized) > 1:
        normalized = normalized.rstrip('/')
    return normalized


def _split_file_target_and_lines(raw_target: str) -> tuple[str, int | None, int | None]:
    match = _FILE_LINE_SUFFIX_PATTERN.search(raw_target)
    if match is None:
        return raw_target, None, None
    start_text = match.group(1) or match.group(3) or match.group(5)
    end_text = match.group(2) or match.group(4) or match.group(6)
    cleaned_target = raw_target[: match.start()]
    start_line = int(start_text) if start_text and int(start_text) > 0 else None
    end_line = (
        int(end_text)
        if end_text and start_line is not None and int(end_text) >= start_line
        else None
    )
    return cleaned_target, start_line, end_line


def _looks_like_file_path(path_text: str, *, strict_extension: bool = False) -> bool:
    cleaned = path_text.strip()
    if not cleaned or cleaned.startswith('#'):
        return False
    if '://' in cleaned or cleaned.startswith('mailto:'):
        return False
    basename = cleaned.rstrip('/').rsplit('/', 1)[-1]
    if not basename or basename in ('.', '..'):
        return False
    lowered_name = basename.lower()
    if lowered_name in _KNOWN_EXTENSIONLESS_FILENAMES:
        return True
    if lowered_name.startswith(('dockerfile.', 'containerfile.')):
        return True
    dot_index = basename.rfind('.')
    if dot_index <= 0 or dot_index >= len(basename) - 1:
        return False
    extension = basename[dot_index + 1 :]
    if not (extension[0].isalpha() and extension.isalnum() and len(extension) <= 13):
        return False
    if strict_extension and '/' not in cleaned:
        return extension.lower() in _KNOWN_FILE_LINE_EXTENSIONS
    return True


def _clean_link_label(label: str) -> str:
    cleaned = label.strip()
    if len(cleaned) >= 2 and cleaned.startswith('`') and cleaned.endswith('`'):
        inner = cleaned.strip('`').strip()
        if inner:
            return inner
    return cleaned


def _format_file_label(target: str, line: int | None, end_line: int | None) -> str:
    basename = target.rstrip('/').rsplit('/', 1)[-1] or target
    if line is None:
        return basename
    if end_line is not None and end_line > line:
        return f'{basename}:{line}-{end_line}'
    return f'{basename}:{line}'


def parse_file_line_reference(raw_text: str, *, strict_extension: bool = True) -> IdeLink | None:
    cleaned = raw_text.strip()
    if not cleaned or any(character.isspace() for character in cleaned):
        return None
    if cleaned.startswith('file://'):
        cleaned = unquote(cleaned[len('file://') :])
    elif _EXTERNAL_SCHEME_PATTERN.match(cleaned) or cleaned.startswith('mailto:'):
        return None
    target, line, end_line = _split_file_target_and_lines(cleaned)
    normalized_target = _normalize_file_target(target)
    if line is None or not _looks_like_file_path(
        normalized_target, strict_extension=strict_extension
    ):
        return None
    return IdeLink(
        label=_format_file_label(normalized_target, line, end_line),
        kind='file',
        target=normalized_target,
        line=line,
        end_line=end_line,
    )


def find_file_line_references(text: str) -> list[tuple[int, int, IdeLink]]:
    results: list[tuple[int, int, IdeLink]] = []
    for match in _PLAIN_FILE_LINE_PATTERN.finditer(text):
        token = match.group(1)
        start, end = match.span(1)
        prefix = text[max(0, start - 16) : start]
        if '://' in prefix:
            continue
        link = parse_file_line_reference(token, strict_extension=True)
        if link is not None:
            results.append((start, end, link))
    return results


def parse_ide_link(label: str, raw_url: str) -> IdeLink | None:
    stripped_url = raw_url.strip()
    match = _IDE_URL_PATTERN.match(stripped_url)
    if match is not None:
        kind = _normalize_ide_kind(match.group(1))
        if kind is None:
            return None
        raw_target = unquote((match.group(2) or '').strip())
        line: int | None = None
        end_line: int | None = None
        if kind == 'file' and raw_target:
            raw_target, line, end_line = _split_file_target_and_lines(raw_target)
            target = _normalize_file_target(raw_target)
        elif kind == 'changes':
            target = ''
        else:
            target = raw_target.strip('/')
        cleaned_label = _clean_link_label(label)
        return IdeLink(
            label=cleaned_label or target or kind,
            kind=kind,
            target=target,
            line=line,
            end_line=end_line,
        )

    if stripped_url.startswith('file://'):
        file_target = unquote(stripped_url[len('file://') :])
        target, line, end_line = _split_file_target_and_lines(file_target)
        normalized_target = _normalize_file_target(target)
        if not _looks_like_file_path(normalized_target):
            return None
        cleaned_label = _clean_link_label(label)
        return IdeLink(
            label=cleaned_label or _format_file_label(normalized_target, line, end_line),
            kind='file',
            target=normalized_target,
            line=line,
            end_line=end_line,
        )

    if _EXTERNAL_SCHEME_PATTERN.match(stripped_url) or stripped_url.startswith(('mailto:', '#')):
        return None

    target, line, end_line = _split_file_target_and_lines(stripped_url)
    normalized_target = _normalize_file_target(target)
    if not _looks_like_file_path(normalized_target):
        return None
    cleaned_label = _clean_link_label(label)
    return IdeLink(
        label=cleaned_label or _format_file_label(normalized_target, line, end_line),
        kind='file',
        target=normalized_target,
        line=line,
        end_line=end_line,
    )


def _is_same_file_target(first: str, second: str) -> bool:
    if first == second:
        return True
    if not first or not second:
        return False
    return first.endswith(f'/{second}') or second.endswith(f'/{first}')


def _disambiguate_duplicate_labels(links: list[IdeLink]) -> tuple[IdeLink, ...]:
    label_counts: dict[str, int] = {}
    for link in links:
        key = link.label.casefold()
        label_counts[key] = label_counts.get(key, 0) + 1
    disambiguated: list[IdeLink] = []
    for link in links:
        if (
            link.kind == 'file'
            and link.line is not None
            and label_counts.get(link.label.casefold(), 0) > 1
            and f':{link.line}' not in link.label
            and f'#L{link.line}' not in link.label
        ):
            suffix = (
                f':{link.line}-{link.end_line}'
                if link.end_line is not None and link.end_line > link.line
                else f':{link.line}'
            )
            disambiguated.append(
                IdeLink(
                    label=f'{link.label}{suffix}',
                    kind=link.kind,
                    target=link.target,
                    line=link.line,
                    end_line=link.end_line,
                )
            )
        else:
            disambiguated.append(link)
    return tuple(disambiguated)


def deduplicate_ide_links(raw_links: Sequence[IdeLink]) -> tuple[IdeLink, ...]:
    links: list[IdeLink] = []
    for raw_link in raw_links:
        normalized_target = (
            _normalize_file_target(raw_link.target)
            if raw_link.kind == 'file'
            else ('' if raw_link.kind == 'changes' else raw_link.target.strip().strip('/'))
        )
        candidate = IdeLink(
            label=_clean_link_label(raw_link.label) or normalized_target or raw_link.kind,
            kind=raw_link.kind,
            target=normalized_target,
            line=raw_link.line,
            end_line=raw_link.end_line,
        )
        duplicate_index: int | None = None
        for existing_index, existing in enumerate(links):
            if existing.kind != candidate.kind:
                continue
            if candidate.kind != 'file':
                if existing.target == candidate.target:
                    duplicate_index = existing_index
                    break
                continue
            if not _is_same_file_target(existing.target, candidate.target):
                continue
            if existing.line == candidate.line and (
                existing.end_line == candidate.end_line
                or existing.end_line is None
                or candidate.end_line is None
            ):
                duplicate_index = existing_index
                preferred_target = (
                    candidate.target
                    if len(candidate.target) >= len(existing.target)
                    else existing.target
                )
                preferred_end = (
                    candidate.end_line if existing.end_line is None else existing.end_line
                )
                preferred_label = (
                    candidate.label
                    if (existing.end_line is None and candidate.end_line is not None)
                    else existing.label
                )
                links[existing_index] = IdeLink(
                    label=preferred_label,
                    kind='file',
                    target=preferred_target,
                    line=existing.line,
                    end_line=preferred_end,
                )
                break
            if existing.line is None and candidate.line is not None:
                duplicate_index = existing_index
                preferred_target = (
                    candidate.target
                    if len(candidate.target) >= len(existing.target)
                    else existing.target
                )
                links[existing_index] = IdeLink(
                    label=candidate.label,
                    kind='file',
                    target=preferred_target,
                    line=candidate.line,
                    end_line=candidate.end_line,
                )
                break
            if existing.line is not None and candidate.line is None:
                duplicate_index = existing_index
                if len(candidate.target) > len(existing.target):
                    links[existing_index] = IdeLink(
                        label=existing.label,
                        kind='file',
                        target=candidate.target,
                        line=existing.line,
                        end_line=existing.end_line,
                    )
                break
        if duplicate_index is None:
            links.append(candidate)
    return _disambiguate_duplicate_labels(links)


def parse_ide_links(text: str) -> tuple[IdeLink, ...]:
    collected: list[IdeLink] = []
    searchable = _FENCED_CODE_BLOCK_PATTERN.sub('\n', text)

    markdown_spans: list[tuple[int, int]] = []
    for match in _GENERIC_MARKDOWN_LINK_PATTERN.finditer(searchable):
        parsed = parse_ide_link(match.group(1), match.group(2))
        if parsed is not None:
            collected.append(parsed)
            markdown_spans.append(match.span())

    for start, end, link in find_file_line_references(searchable):
        if any(ms <= start and end <= me for ms, me in markdown_spans):
            continue
        collected.append(link)

    return deduplicate_ide_links(collected)


def strip_ide_link_urls(text: str) -> str:
    return _MARKDOWN_LINK_PATTERN.sub(lambda match: match.group(1).strip(), text)
