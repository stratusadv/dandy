import threading
from time import perf_counter

from blessed import Terminal

from dandy.domain.tool.beat import StoryBeat
from dandy.interfaces.cli.thinking_phrases import thinking_phrase
from dandy.interfaces.cli.tui.markdown import MarkdownRenderer
from dandy.interfaces.cli.tui.text import linkify_file_paths

EVALUATING_PHRASE_CHANGE_SECONDS = 3.0

# The beat that stands in for the live region while a task has not pushed a
# story beat yet, so the thinking-phrase animation starts the moment a request
# is submitted.
_PLACEHOLDER_BEAT = StoryBeat(description='')


class StoryProgress:
    """Thread-safe accumulator for the story beats of a running task.

    The worker thread pushes `StoryBeat`s (AI summary sentences, tool action
    labels with their per-call detail, or plain notices) with `update`; the
    rendering thread prints them as a running list: consecutive tool beats
    with the same label share one heading line (the label in bold skyblue, or
    bold orange when the beat can mutate state), printed once when the label
    appears and again whenever the label changes or a non-tool line (a
    thought or a notice) has printed in between, and each beat's description
    prints below it on its own line prefixed by a `↳` arrow colored like
    the label. Each heading, and each narration, is preceded by a blank
    line. File paths in a tool beat's description are emitted as clickable
    file:// links. Non-tool beats print with no prefix: a settled narration
    renders its text as markdown (like the final answer) between blue
    divider lines, compaction notices print bold purple, and system notices
    print plain.
    The newest beat animates with a bold blue thinking-phrase line below
    it: a random phrase is drawn once and held for
    `EVALUATING_PHRASE_CHANGE_SECONDS`, and the region is redrawn in place
    every tick. Every line is flush left.
    The animating frame folds a multi-line description onto the single line
    above the phrase line; the settled frame prints the beat's text in full,
    clearing every line it overwrites so no tail of the longer animating
    frame survives. The leftover phrase line is not deleted but reused as
    the first line of the next region, so beats within a group settle with
    no blank line between them.
    A question prompt pauses the animation: `pause_at_fresh_line` settles
    the newest beat (or the placeholder region) and lands on the fresh line
    below it, and `resume_animation` re-arms the placeholder region after the
    answer is delivered so the thinking phrase keeps moving while the model
    works on the answer, until the next real beat settles it. When the task
    ends with no beat following a question, `settle_animation` clears the
    leftover placeholder region so no orphaned thinking-phrase line survives
    above the completion line.
    """

    def __init__(self, term: Terminal) -> None:
        self.term = term
        self.markdown_renderer = MarkdownRenderer(term)
        self._beats: list[StoryBeat] = []
        self._beat_indices: dict[int, list[int]] = {}
        self._lock = threading.Lock()
        self._active_heading_label: str | None = None
        self._evaluating_phrase: str | None = None
        self._evaluating_phrase_since: float = 0.0
        self._live_frame: bool = False
        self._live_beat: StoryBeat | None = None
        self._live_lines: int = 0
        self._live_desc_index: int = 1
        self._carry_lines: int = 0
        self._pending_animation: bool = False
        self._last_live_key: tuple[int, int, str, int] | None = None
        # The beat count the placeholder region was armed for at
        # resume_animation time: the placeholder keeps animating until a beat
        # beyond this count arrives. None while the placeholder is not in a
        # resumed state (the request-start case).
        self._animation_base_beat_count: int | None = None

    def update(self, beat: StoryBeat) -> None:
        with self._lock:
            self._beat_indices.setdefault(id(beat), []).append(len(self._beats))
            self._beats.append(beat)

    @property
    def beats(self) -> list[StoryBeat]:
        with self._lock:
            return list(self._beats)

    def beats_since(self, start: int) -> list[StoryBeat]:
        with self._lock:
            return self._beats[start:]

    def invalidate_live_frame_cache(self) -> None:
        self._last_live_key = None

    def _needs_heading(self, beat: StoryBeat, *, index: int | None = None) -> bool:
        if not beat.label:
            return False

        with self._lock:
            if index is None:
                indices = self._beat_indices.get(id(beat))
                index = indices[0] if indices else None
            if index is None or index == 0:
                return True

            earlier = self._beats[index - 1]
            return not earlier.label or earlier.label != beat.label

    def _label_style(self, beat: StoryBeat) -> str:
        if beat.is_dangerous:
            return self.term.bold_red

        if beat.can_affect_system:
            return self.term.bold_orange

        if beat.can_mutate_state:
            return self.term.bold_purple

        return self.term.bold_skyblue

    def _styled_label(self, beat: StoryBeat) -> str:
        return f'\n{self._label_style(beat)}{beat.label}{self.term.normal}'

    def _styled_description(self, beat: StoryBeat, description: str) -> str:
        if beat.label:
            return linkify_file_paths(description)

        if beat.kind == 'narration':
            return f'\n{self.term.bold_blue}{description}{self.term.normal}'

        if beat.kind == 'compaction':
            return f'\n{self.term.bold_purple}{description}{self.term.normal}'

        return description

    def _emit_heading(self, beat: StoryBeat) -> str:
        if beat is _PLACEHOLDER_BEAT:
            return ''

        if not beat.label:
            self._active_heading_label = None
            return ''

        if self._active_heading_label == beat.label:
            return ''

        self._active_heading_label = beat.label

        # A bare LF keeps the cursor's column, so the description line below
        # the heading gets an explicit CR back to column zero.
        return f'{self.term.normal}{self._styled_label(beat)}{self.term.clear_eol()}\n\r'

    def _rotating_evaluating_phrase(self) -> str:
        """The current thinking phrase, re-drawn at most every 3 seconds."""
        now = perf_counter()

        if (
            self._evaluating_phrase is None
            or now - self._evaluating_phrase_since >= EVALUATING_PHRASE_CHANGE_SECONDS
        ):
            self._evaluating_phrase = thinking_phrase()
            self._evaluating_phrase_since = now

        return self._evaluating_phrase

    def drop_live_frame(self) -> None:
        """Forget the live frame so the next write starts on a fresh line."""
        self._live_frame = False
        self._live_beat = None
        self._live_lines = 0
        self._live_desc_index = 1
        self._carry_lines = 0
        self._last_live_key = None

    @property
    def is_animating(self) -> bool:
        """Whether the thinking-phrase region is (or is about to be) live."""
        return self._pending_animation or (
            self._live_frame and self._live_beat is _PLACEHOLDER_BEAT
        )

    def resume_animation(self) -> None:
        """Arm the placeholder region to animate again from the next fresh line.

        Called after a question has been answered on the prompt's line, so the
        thinking phrase keeps moving while the model works on the answer,
        until the next real beat settles the region. Beats already in the list
        are considered settled, so the base count records them.
        """
        with self._lock:
            self._animation_base_beat_count = len(self._beats)
        self._pending_animation = True
        self._last_live_key = None

    def tick_frame(self, *, skip_unchanged: bool = False) -> str:
        """One animation step: the frame the render loop should write now.

        While no story beat has arrived yet, the placeholder beat animates the
        region so the thinking phrase is moving from the moment the request is
        submitted. The first real beat settles the placeholder region (its
        empty description line and phrase line) so the beat starts a fresh
        region with correct layout, even when the beat carries a heading.
        """
        with self._lock:
            beat_count = len(self._beats)
            latest_beat = self._beats[-1] if beat_count else None

        if self._pending_animation:
            # The region restarts after an answered question: the placeholder
            # animates on the fresh line below the prompt, and the next real
            # beat settles it through the normal path.
            self._pending_animation = False

            return self._render_frame(
                _PLACEHOLDER_BEAT,
                phrase=self._rotating_evaluating_phrase(),
                width=self.term.width,
                beat_count=beat_count,
            )

        if latest_beat is not None:
            base_count = self._animation_base_beat_count

            if (
                self._live_frame
                and self._live_beat is _PLACEHOLDER_BEAT
                and base_count is not None
                and beat_count <= base_count
            ):
                # A resumed placeholder: no new beat has arrived yet, so the
                # phrase keeps animating instead of redrawing an old beat.
                return self._maybe_frame(
                    _PLACEHOLDER_BEAT, beat_count=beat_count, skip_unchanged=skip_unchanged
                )

            settle = self._settle_placeholder_if_live()

            if settle:
                self._animation_base_beat_count = None

            beat = latest_beat
        else:
            settle = ''
            beat = _PLACEHOLDER_BEAT

        if settle:
            frame = self._render_frame(
                beat,
                phrase=self._rotating_evaluating_phrase(),
                width=self.term.width,
                beat_count=beat_count,
            )
            return f'{settle}{frame}'

        return self._maybe_frame(beat, beat_count=beat_count, skip_unchanged=skip_unchanged)

    def _maybe_frame(self, beat: StoryBeat, *, beat_count: int, skip_unchanged: bool) -> str:
        phrase = self._rotating_evaluating_phrase()
        width = self.term.width
        live_key = (id(beat), beat_count, phrase, width)

        if skip_unchanged and self._live_frame and self._last_live_key == live_key:
            return ''

        return self._render_frame(beat, phrase=phrase, width=width, beat_count=beat_count)

    def _settle_placeholder_if_live(self) -> str:
        if not self._live_frame or self._live_beat is not _PLACEHOLDER_BEAT:
            return ''

        return self.settled_frame(_PLACEHOLDER_BEAT)

    def _placeholder_pause_settle(self) -> str:
        """Settle the live placeholder region for a pause.

        The placeholder's live lines hold no description text of their own
        (only a blank line and the phrase), so the settle is a plain clear
        rather than `settled_frame` (which would draw the tool-beat arrow
        prefix onto the prompt's line). The cursor sits on the phrase line
        after the last tick, so it clears just that line and climbs to the
        region's blank first line — the same landing a settled beat's phrase
        line carries — leaving the prompt's own leading newline as the only
        blank line of separation. Clearing both lines instead left a second
        blank line in the scrollback between every consecutive question.
        """
        live_lines = self._live_lines
        self._live_frame = False
        self._live_beat = None
        self._live_lines = 0
        self._live_desc_index = 1
        self._last_live_key = None

        clear_phrase = f'\r{self.term.clear_eol()}'
        if live_lines > 1:
            clear_phrase += f'\x1b[{live_lines - 1}A\r'

        return clear_phrase

    def _fresh_line_prefix(self) -> str:
        carry = self._carry_lines
        self._carry_lines = 0
        return f'\x1b[{carry}A\r' if carry else '\r'

    def settle_animation(self) -> str:
        """Clear the live placeholder region when the task ends.

        If the last thing the model did was answer a question (so the region
        holds the resumed placeholder and no final beat ever arrived to
        settle it), the phrase line would otherwise survive above the
        completion line; settle it like a pause does, clearing the phrase and
        landing on the region's blank line so the completion sentence's
        leading newline leaves a single blank line of separation.
        """
        if not (self._pending_animation or self._live_frame):
            return ''

        if self._live_beat is not _PLACEHOLDER_BEAT:
            self._live_frame = False
            self._live_beat = None
            self._live_lines = 0
            self._live_desc_index = 1
            self._last_live_key = None

            return ''

        return self._placeholder_pause_settle()

    def pause_at_fresh_line(self) -> str:
        """Stop the animation and land on a fresh line at column zero.

        Settles the newest beat while it still animates, then moves the
        cursor onto the leftover phrase line; used before a question prompt
        that must not share a line with the animating frame.
        """
        if not self._live_frame:
            return self._fresh_line_prefix()

        if self._live_beat is _PLACEHOLDER_BEAT:
            return self._placeholder_pause_settle()

        with self._lock:
            last_beat = self._beats[-1] if self._beats else _PLACEHOLDER_BEAT

        return self.settled_frame(last_beat) + self._fresh_line_prefix()

    def carry_prefix(self) -> str:
        """The cursor move onto a leftover carry line, or '' when there is none."""
        if not self._carry_lines:
            return ''

        return self._fresh_line_prefix()

    def _clear_line_tails(self, text: str) -> str:
        """Clear to the end of every line of `text` except the last.

        A settled multi-line description overwrites the live region line by
        line; without a clear per line, a longer old line would leave its
        tail visible behind the shorter new line.
        """
        parts = text.split('\n')

        for index in range(len(parts) - 1):
            parts[index] = f'{parts[index]}{self.term.clear_eol()}'

        return '\n'.join(parts)

    def _narration_block(self, description: str) -> str:
        """The settled narration: markdown text framed by blue divider lines.

        The thought renders like the final answer (markdown, so a long
        question or wall of feedback stays readable), with a blue divider
        above and below so scrolling readers can spot the thought boundary.
        The leading newline keeps the blank line that separates a narration
        from the lines before it.
        """
        divider = self.term.blue('\u2500' * self.term.width)
        rendered = self.markdown_renderer.render(description)

        if not rendered:
            return f'\n{divider}'

        return f'\n{divider}\n{rendered}\n{divider}'

    def settled_frame(self, beat: StoryBeat) -> str:
        heading = self._emit_heading(beat)

        if not beat.label and beat.kind == 'narration':
            description = self._narration_block(beat.description)
        else:
            description = self._styled_description(beat, beat.description)

        if beat.label:
            line = f'{self._label_style(beat)}↳{self.term.normal} {description}'
        else:
            line = f'{self.term.normal}{description}'

        # A bare LF keeps the cursor's column, so every line of a multi-line
        # description gets an explicit CR back to column zero.
        line = line.replace('\n', '\n\r')
        content = f'{heading}{line}'
        content_lines = content.count('\n') + 1

        if not self._live_frame:
            self._last_live_key = None
            return f'{self._fresh_line_prefix()}{content}{self.term.clear_eol()}\n\r'

        live_lines = self._live_lines
        desc_index = self._live_desc_index
        self._live_frame = False
        self._live_lines = 0
        self._live_desc_index = 1
        self._last_live_key = None

        if description.startswith('\n'):
            # A narration region starts with a blank line; settle from the
            # region start so the content's leading newline lands the text
            # on its own line, and clear the stale start line.
            move_up = f'\x1b[{live_lines - 1}A\r{self.term.clear_eol()}'
            leftover_lines = max(0, live_lines - content_lines)
        else:
            move_up = f'\x1b[{live_lines - desc_index}A\r'
            leftover_lines = max(0, (live_lines - desc_index + 1) - content_lines)

        self._carry_lines = leftover_lines
        clear_leftover = f'{self.term.clear_eol()}\n\r' * leftover_lines

        return (
            f'{move_up}{self._clear_line_tails(content)}{self.term.clear_eol()}\n\r{clear_leftover}'
        )

    def frame(self, beat: StoryBeat) -> str:
        with self._lock:
            beat_count = len(self._beats)
        return self._render_frame(
            beat,
            phrase=self._rotating_evaluating_phrase(),
            width=self.term.width,
            beat_count=beat_count,
        )

    def _render_frame(self, beat: StoryBeat, *, phrase: str, width: int, beat_count: int) -> str:
        heading = self._emit_heading(beat)

        prefix = (
            f'{self._label_style(beat)}↳{self.term.normal} ' if beat.label else self.term.normal
        )
        plain_description = ' '.join(beat.description.split())
        max_beat_length = max(1, width - self.term.length(prefix) - 1)

        if len(plain_description) > max_beat_length:
            description_part = plain_description[: max_beat_length - 1]
        else:
            description_part = plain_description

        beat_text = self._styled_description(beat, description_part)
        beat_line = f'{prefix}{beat_text}'
        evaluating_line = f'{self.term.bold_grey}✦ {phrase}{self.term.normal}'

        if self._live_frame:
            # A narration region's own text begins with a leading newline,
            # so a redraw must return to the region's start line; every
            # other region is re-drawn from its description line.
            up_lines = (
                self._live_lines - 1
                if beat_text.startswith('\n')
                else self._live_lines - self._live_desc_index
            )
            line_prefix = f'\x1b[{up_lines}A\r'
        else:
            line_prefix = self._fresh_line_prefix()
            # Redraws keep the region's layout; only a fresh frame can add a
            # heading line or a leading blank line (narration) above the
            # description line. A carry line only moves where the region
            # starts, not how tall it is.
            self._live_desc_index = (
                1 + (1 if heading else 0) + (1 if beat_text.startswith('\n') else 0)
            )
            self._live_lines = self._live_desc_index + 1

        frame_str = (
            f'{line_prefix}{heading}{beat_line}{self.term.clear_eol()}\n\r'
            f'{evaluating_line}{self.term.clear_eol()}'
        )

        self._live_frame = True
        self._live_beat = beat
        self._last_live_key = (id(beat), beat_count, phrase, width)

        return frame_str
