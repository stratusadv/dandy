"""Word-level attachment *detection*: which words in user text are file paths.

Nothing here copies or reads file contents: the job is to pull existing
path-like words out of a message (and return the message with them removed)
so the delivery half can decide what to do with them.
"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING

from dandy.shared.files import expand_user_path

if TYPE_CHECKING:
    from pathlib import Path

_WORD_RE = re.compile(r"[^\s'\"`|*?]+")

_EDGE_CHARACTERS = ' \t\n\r,.;:!?"\'`()[]{}<>~'

# measured: 'update README.md please' and '3.0.0a10' attached as files, silently
# rewriting the user's own message. A relative path therefore needs structural
# evidence (a slash or backslash inside it, or a leading `~`) before it is even
# checked against the filesystem; a bare `word.ext` is deliberately not evidence.
_RELATIVE_PATH_RE = re.compile(r'(^~[/\\])|([/\\])')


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
                replacements.append((piece_start - 1, piece_start))

            piece_start += len(piece) + 1

    remaining = text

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
