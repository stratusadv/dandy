from __future__ import annotations

import contextlib
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from dandy.domain.tokens.estimate import (
    get_estimated_token_count_for_audio_length,
    get_estimated_token_count_for_image,
)
from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.exceptions import FileUsageError
from dandy.shared.files import encode_file_header_to_base64, expand_user_path
from dandy.shared.media import (
    get_audio_mime_type_from_base64_string,
    get_image_mime_type_from_base64_string,
)

ATTACHMENT_KIND_IMAGE = 'image'
ATTACHMENT_KIND_AUDIO = 'audio'
ATTACHMENT_KIND_PROJECT_FILE = 'project_file'

_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
_AUDIO_EXTENSIONS = {'.mp3', '.wav', '.ogg', '.m4a', '.flac'}

# The largest file the CLI will put on the wire for a turn. `view_image` and
# `listen_audio` already cap the files the *model* asks for at 20 MB and 25 MB;
# a file named in the user's own message gets the same treatment, because the
# image and audio paths base64 the whole file into the request body and the
# project-file path copies it into the project with no cap at all.
ATTACHMENT_MAX_FILE_BYTES = 25 * 1024 * 1024

# A run of characters that can be part of a path. Only whitespace, the quote
# characters the tokenizer cannot tell from prose, and the shell/markdown
# globbing characters break a word — so `a/b.txt`, `C:\x`, `a(b).py`,
# `list[a.py]` and `http://x/y.png` all stay whole for the forms below to judge.
_WORD_RE = re.compile(r"[^\s'\"`|*?]+")

# Punctuation stripped from the edges of a word: commas (a batch typed as
# `src/a.py,src/b.py`) and the sentence/markdown punctuation that clings to a
# real path (`files.py.`, `see (src/a.py)`). A path's own characters (slashes,
# dots, colons, tildes, backslashes) are only ever stripped when they sit on the
# very edge, so `~/notes.txt`, `C:\x` and `a~/b` resolve exactly as typed.
_EDGE_CHARACTERS = ' \t\n\r,.;:!?"\'`()[]{}<>~'

# A project-root-relative path needs this much structural evidence before it is
# even checked against the filesystem: a slash or backslash somewhere inside it,
# or a leading `~`. A bare `word.ext` is deliberately not evidence — 'update
# README.md please' and '3.0.0a10' are prose, and attaching them silently
# rewrites the user's own message.
_RELATIVE_PATH_RE = re.compile(r'(^~[/\\])|([/\\])')


@dataclass(frozen=True)
class TurnAttachment:
    """One file attached to a turn, classified for how it reaches the model.

    `image` and `audio` attachments go to the LLM as native content parts;
    `project_file` attachments are copied under `<project>/.dandy/attachments/`
    and the agent is told to read `delivery_path` with its own tools.
    """

    source_path: Path
    kind: str
    delivery_path: Path | None = None


def _recover_prefixed_form(word: str) -> str | None:
    """The `./`, `../` or `~/` path hidden inside a word, if it has one.

    A relative path may sit behind prose punctuation — `see(./notes.txt)` or
    `(../other/x.md)` — where trimming the edges cannot reach it. Recovering it
    from the first path prefix character is safe because the caller only accepts
    the form when that exact string is a file that exists.
    """
    prefix_match = re.search(r'~[/\\]|\.{1,2}[/\\]', word)

    if prefix_match is None:
        return None

    return word[prefix_match.start() :].rstrip(_EDGE_CHARACTERS)


def _path_like_forms(word: str) -> list[str]:
    """The ways this word could be written as a path, most literal first.

    Every form is checked against the filesystem by the caller, so nothing here
    has to guess: the word as typed (so an absolute or `~` path is recognised
    directly, and a path containing a backslash or a tilde is never mangled),
    then the edge-trimmed word, then a path prefix recovered from inside the
    punctuation.
    """
    forms = [word, word.strip(_EDGE_CHARACTERS)]
    recovered = _recover_prefixed_form(word)

    if recovered is not None:
        forms.append(recovered)

    return [form for form in dict.fromkeys(forms) if form]


def _looks_like_relative_path(form: str) -> bool:
    return bool(_RELATIVE_PATH_RE.search(form))


def _candidate_path(form: str, base_path: Path) -> Path | None:
    """Resolve a path form to an existing file, or `None` when it is not one.

    Relative forms resolve against `base_path` (the project root); absolute and
    `~`-prefixed forms are honoured as given. Never raises: a form the OS cannot
    resolve (including a `~` with no resolvable home) is simply not a file.
    """
    path = expand_user_path(form)

    if not path.is_absolute():
        path = base_path / path

    with contextlib.suppress(OSError):
        if path.is_file():
            return path

    return None


def detect_attachment_paths(text: str, base_path: Path) -> tuple[str, list[Path]]:
    """Pull existing file-path words out of the input text.

    Returns the text with the attached path words replaced by a space, and the
    resolved paths in the order they appear. Words that are not paths (prose,
    versions, URLs) are kept exactly as typed, so the user's own message survives
    intact. Splitting each word on commas means a batch typed as `src/a.py,src/b.py`
    attaches both files.
    """
    if not text:
        return text, []

    found: list[Path] = []
    replacements: list[tuple[int, int]] = []

    for word_match in _WORD_RE.finditer(text):
        word = word_match.group(0)
        piece_start = word_match.start()

        for piece_index, piece in enumerate(word.split(',')):
            _attach_word_piece(piece, piece_start, base_path, found, replacements)

            if piece_index > 0:
                # The separator between batched paths is not prose either.
                replacements.append((piece_start - 1, piece_start))

            piece_start += len(piece) + 1

    remaining = text

    # Removal is positional, so only the words that actually became attachments
    # disappear from the message. Overlapping mentions (the same path named twice,
    # or a path and the comma that batched it) collapse to one space.
    for start, end in _without_overlap(replacements):
        remaining = f'{remaining[:start]} {remaining[end:]}'

    return ' '.join(remaining.split()), found


def _without_overlap(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge spans that touch or overlap, so one removal cannot resurrect another."""
    merged: list[list[int]] = []

    for start, end in sorted(set(spans)):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
            continue

        merged.append([start, end])

    return [(start, end) for start, end in reversed(merged)]


def _attach_word_piece(
    piece: str,
    piece_start: int,
    base_path: Path,
    found: list[Path],
    replacements: list[tuple[int, int]],
) -> None:
    """Attach the file a comma-separated piece names, recording its text span.

    A piece only attaches when one of its path forms is a file that exists. An
    absolute form is only ever treated as absolute, and a relative form needs
    structural evidence before it is stat'ed at all, so prose never disappears.
    """
    for form in _path_like_forms(piece):
        if not _is_form_candidate(form):
            continue

        candidate = _candidate_path(form, base_path)

        if candidate is None:
            continue

        form_start = piece_start + piece.index(form)
        found.append(candidate)
        replacements.append((form_start, form_start + len(form)))
        return


def _is_form_candidate(form: str) -> bool:
    """Whether a form is worth stat'ing: an absolute path or a shaped relative one.

    Absolute paths (after `~` expansion) are always candidates. A relative form
    must look like a path, which keeps bare words, versions and a filename's bare
    extension out of the filesystem check entirely.
    """
    if '://' in form:
        return False

    if expand_user_path(form).is_absolute():
        return True

    return _looks_like_relative_path(form)


def _sniff_mime_type(file_path: Path, kind: str) -> str | None:
    """The sniffed MIME type of a media file, or `None` when it is not that media.

    Classification starts from the extension, but the wire format is decided by
    the file's magic header (that is what the message builders sniff when they
    base64 the file), so an extension that lies about its contents is caught
    here rather than blowing up on the way to the provider.
    """
    try:
        header = encode_file_header_to_base64(file_path)
    except (FileUsageError, OSError):
        return None

    sniffer = (
        get_image_mime_type_from_base64_string
        if kind == ATTACHMENT_KIND_IMAGE
        else get_audio_mime_type_from_base64_string
    )

    try:
        mime_type = sniffer(header)
    except FileUsageError:
        return None

    prefix = f'{kind}/'

    if not mime_type.startswith(prefix):
        return None

    return mime_type


def _attachment_kind(file_path: Path) -> str:
    """Classify a file by the header it actually has, falling back to its suffix.

    An image or audio extension is only trusted when the file's magic header
    agrees; anything else becomes a `project_file`, which the agent reads with
    its own tools instead of the provider rejecting the request.
    """
    suffix = file_path.suffix.lower()

    for kind in (ATTACHMENT_KIND_IMAGE, ATTACHMENT_KIND_AUDIO):
        extensions = _IMAGE_EXTENSIONS if kind == ATTACHMENT_KIND_IMAGE else _AUDIO_EXTENSIONS

        if suffix in extensions and _sniff_mime_type(file_path, kind) is not None:
            return kind

    return ATTACHMENT_KIND_PROJECT_FILE


def _size_issue(file_path: Path) -> str | None:
    """Why the file cannot go on a turn, or `None` when it can."""
    try:
        size_bytes = file_path.stat().st_size
    except OSError as error:
        return f'Could not be read ({error.strerror or error})'

    if size_bytes == 0:
        return 'is empty'

    if size_bytes > ATTACHMENT_MAX_FILE_BYTES:
        size_mb = size_bytes / (1024 * 1024)
        limit_mb = ATTACHMENT_MAX_FILE_BYTES / (1024 * 1024)
        return f'is too large ({size_mb:.1f} MB; max {limit_mb:.0f} MB)'

    return None


def _delivery_name(file_path: Path) -> str:
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S')
    return f'{stamp}__{file_path.name}'


def _unique_delivery_path(directory: Path, name: str) -> Path:
    delivery = directory / name
    counter = 2
    suffix = Path(name).suffix
    stem = Path(name).name[: -len(suffix)] if suffix else name

    while delivery.exists():
        delivery = directory / f'{stem}-{counter}{suffix}'
        counter += 1

    return delivery


def prepare_turn_attachments(
    paths: list[Path], base_path: Path
) -> tuple[list[TurnAttachment], list[str]]:
    """Classify the detected paths and copy project files into the project.

    Images and audio stay where they are (the connector base64-encodes them);
    every other file is copied into `<base>/.dandy/attachments/` so the agent
    can read it with its read_file tool. Empty, unreadable and oversized files
    become issue strings and never raise, so a mis-detected token costs the
    user a notice rather than their message.
    """
    attachments: list[TurnAttachment] = []
    issues: list[str] = []

    for source_path in paths:
        try:
            size_issue = _size_issue(source_path)

            if size_issue is not None:
                issues.append(f'"{source_path.name}" {size_issue}')
                continue

            kind = _attachment_kind(source_path)

            if kind == ATTACHMENT_KIND_PROJECT_FILE:
                directory = base_path / DANDY_LOCAL_DIRECTORY_NAME / 'attachments'
                directory.mkdir(parents=True, exist_ok=True)
                delivery_path = _unique_delivery_path(directory, _delivery_name(source_path))
                shutil.copyfile(source_path, delivery_path)
                attachments.append(
                    TurnAttachment(source_path=source_path, kind=kind, delivery_path=delivery_path)
                )
            else:
                attachments.append(TurnAttachment(source_path=source_path, kind=kind))
        except Exception as error:
            issues.append(f'Could not attach "{source_path.name}": {error}')

    return attachments, issues


def attachments_token_count(attachments: list[TurnAttachment]) -> int:
    """The calibrated token estimate the attachments add to a turn.

    Images are priced at the high-detail default (they are attached at the
    wire default `auto`, which the estimator treats as high); audio is priced
    on its base64 payload size computed directly from the file size on disk.
    """
    token_count = 0

    for attachment in attachments:
        if attachment.kind == ATTACHMENT_KIND_IMAGE:
            token_count += get_estimated_token_count_for_image(detail='auto')
        elif attachment.kind == ATTACHMENT_KIND_AUDIO:
            with contextlib.suppress(OSError):
                file_size = attachment.source_path.stat().st_size
                base64_length = ((file_size + 2) // 3) * 4 if file_size > 0 else 0
                token_count += get_estimated_token_count_for_audio_length(base64_length)

    return token_count
