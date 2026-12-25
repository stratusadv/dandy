import re
from dataclasses import dataclass
from urllib.parse import unquote

from dandy_ide.domain.serialization import JsonObject

IDE_LINK_KINDS: frozenset[str] = frozenset(
    {'file', 'changes', 'chat', 'spec', 'plan', 'task', 'deviation', 'setting'}
)

_MARKDOWN_LINK_PATTERN = re.compile(r'\[([^\]]+)\]\(ide://([a-z_]+)(?:/([^\)\s]*))?\)')
_GENERIC_MARKDOWN_LINK_PATTERN = re.compile(r'\[([^\]]+)\]\(([^\)\s]+)\)')
_IDE_URL_PATTERN = re.compile(r'^ide://([a-z_]+)(?:/([^\s]*))?$')
_EXTERNAL_SCHEME_PATTERN = re.compile(r'^[a-zA-Z][a-zA-Z0-9+.-]*://')
_FILE_LINE_SUFFIX_PATTERN = re.compile(
    r'(?:#L(\d+)(?:-L?(\d+))?|:(\d+)(?::\d+)?(?:-(\d+)(?::\d+)?)?)$'
)
_KNOWN_EXTENSIONLESS_FILENAMES: frozenset[str] = frozenset(
    {
        'justfile',
        'makefile',
        'dockerfile',
        'crushrc',
        'readme',
        'license',
        'procfile',
        'gemfile',
        'rakefile',
    }
)
_PLAIN_FILE_LINE_PATTERN = re.compile(
    r'(?<![A-Za-z0-9_./:-])'
    r'((?:(?:\.\.?/|[A-Za-z0-9_.-]+/)*'
    r'(?:[A-Za-z0-9_.-]+\.[A-Za-z][A-Za-z0-9]{0,9}|[A-Za-z][A-Za-z0-9_.-]*))'
    r'(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?(?:-\d+(?::\d+)?)?))'
    r'(?![A-Za-z0-9_/#])'
)
_FENCED_CODE_BLOCK_PATTERN = re.compile(r'(^|\n)([`~]{3,})[^\n]*\n.*?\n\2[ \t]*(?=\n|$)', re.DOTALL)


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


def _split_file_target_and_lines(raw_target: str) -> tuple[str, int | None, int | None]:
    match = _FILE_LINE_SUFFIX_PATTERN.search(raw_target)
    if match is None:
        return raw_target, None, None
    start_text = match.group(1) or match.group(3)
    end_text = match.group(2) or match.group(4)
    cleaned_target = raw_target[: match.start()]
    start_line = int(start_text) if start_text and int(start_text) > 0 else None
    end_line = (
        int(end_text)
        if end_text and start_line is not None and int(end_text) >= start_line
        else None
    )
    return cleaned_target, start_line, end_line


def _looks_like_file_path(path_text: str) -> bool:
    cleaned = path_text.strip()
    if not cleaned or cleaned.startswith('#'):
        return False
    if '://' in cleaned or cleaned.startswith('mailto:'):
        return False
    basename = cleaned.rstrip('/').rsplit('/', 1)[-1]
    if not basename or basename in ('.', '..'):
        return False
    if basename.lower() in _KNOWN_EXTENSIONLESS_FILENAMES:
        return True
    dot_index = basename.rfind('.')
    if dot_index <= 0 or dot_index >= len(basename) - 1:
        return False
    extension = basename[dot_index + 1 :]
    return extension[0].isalpha() and extension.isalnum() and len(extension) <= 10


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


def parse_file_line_reference(raw_text: str) -> IdeLink | None:
    cleaned = raw_text.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return None
    if cleaned.startswith('file://'):
        cleaned = unquote(cleaned[len('file://') :])
    elif _EXTERNAL_SCHEME_PATTERN.match(cleaned) or cleaned.startswith('mailto:'):
        return None
    target, line, end_line = _split_file_target_and_lines(cleaned)
    if line is None or not _looks_like_file_path(target):
        return None
    return IdeLink(
        label=_format_file_label(target, line, end_line),
        kind='file',
        target=target,
        line=line,
        end_line=end_line,
    )


def find_file_line_references(text: str) -> list[tuple[int, int, IdeLink]]:
    results: list[tuple[int, int, IdeLink]] = []
    for match in _PLAIN_FILE_LINE_PATTERN.finditer(text):
        token = match.group(1)
        start, end = match.span(1)
        prefix = text[max(0, start - 10) : start]
        if '://' in prefix:
            continue
        link = parse_file_line_reference(token)
        if link is not None:
            results.append((start, end, link))
    return results


def parse_ide_link(label: str, raw_url: str) -> IdeLink | None:
    stripped_url = raw_url.strip()
    match = _IDE_URL_PATTERN.match(stripped_url)
    if match is not None:
        kind = match.group(1).strip().lower()
        if kind not in IDE_LINK_KINDS:
            return None
        target = (match.group(2) or '').strip()
        line: int | None = None
        end_line: int | None = None
        if kind == 'file' and target:
            target, line, end_line = _split_file_target_and_lines(target)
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
        if not _looks_like_file_path(target):
            return None
        cleaned_label = _clean_link_label(label)
        return IdeLink(
            label=cleaned_label or _format_file_label(target, line, end_line),
            kind='file',
            target=target,
            line=line,
            end_line=end_line,
        )

    if _EXTERNAL_SCHEME_PATTERN.match(stripped_url) or stripped_url.startswith(('mailto:', '#')):
        return None

    target, line, end_line = _split_file_target_and_lines(stripped_url)
    if not _looks_like_file_path(target):
        return None
    cleaned_label = _clean_link_label(label)
    return IdeLink(
        label=cleaned_label or _format_file_label(target, line, end_line),
        kind='file',
        target=target,
        line=line,
        end_line=end_line,
    )


def parse_ide_links(text: str) -> tuple[IdeLink, ...]:
    links: list[IdeLink] = []
    seen: set[tuple[str, str, int | None, int | None]] = set()
    searchable = _FENCED_CODE_BLOCK_PATTERN.sub('\n', text)

    def _add(link: IdeLink) -> None:
        key = (link.kind, link.target, link.line, link.end_line)
        if key in seen:
            return
        seen.add(key)
        links.append(link)

    markdown_spans: list[tuple[int, int]] = []
    for match in _GENERIC_MARKDOWN_LINK_PATTERN.finditer(searchable):
        parsed = parse_ide_link(match.group(1), match.group(2))
        if parsed is not None:
            _add(parsed)
            markdown_spans.append(match.span())

    for start, end, link in find_file_line_references(searchable):
        if any(ms <= start and end <= me for ms, me in markdown_spans):
            continue
        _add(link)

    return tuple(links)


def strip_ide_link_urls(text: str) -> str:
    return _MARKDOWN_LINK_PATTERN.sub(lambda match: match.group(1).strip(), text)
