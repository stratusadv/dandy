#!/usr/bin/env python3
"""Delete every non-directive comment whose start line is not in KEEP for that file."""
import io
import tokenize
from pathlib import Path

KEEP: dict[str, object] = {
    # --- framework ------------------------------------------------------------
    'dandy/shared/cancellation.py': set(),
    'dandy/shared/constants.py': {9, 32},
    'dandy/shared/exceptions.py': set(),
    'dandy/shared/hashing.py': {18, 47},
    'dandy/shared/interaction.py': set(),
    'dandy/shared/jobs.py': {80},
    'dandy/shared/media.py': {8, 39},
    'dandy/shared/notifications.py': {37},
    'dandy/shared/settings/settings.py': {69},
    'dandy/shared/subprocess.py': {20},
    'dandy/shared/typing/signature.py': {25},
    'dandy/shared/utils.py': {8},
    'dandy/domain/guard/guard.py': {12},
    'dandy/domain/guard/repeat_guard.py': {9},
    'dandy/domain/message/compaction.py': {11},
    'dandy/domain/skill/skill.py': {35},
    'dandy/domain/tokens/estimate.py': {3, 22, 31, 39, 46, 50, 56},
    'dandy/domain/tool/arguments.py': {26},
    'dandy/application/agent/agent.py': {52, 467},
    'dandy/application/agent/attachments.py': {49},
    'dandy/application/agent/compaction.py': {73},
    'dandy/application/agent/intelligence/tools/browser/browser_tool.py': {99},
    'dandy/application/agent/intelligence/tools/browser/cdp.py': {18},
    'dandy/application/agent/intelligence/tools/browser/discovery.py': {10},
    'dandy/application/agent/intelligence/tools/browser/fetch_fallback.py': set(),
    'dandy/application/agent/intelligence/tools/browser/page.py': {26, 223},
    'dandy/application/agent/intelligence/tools/browser/session.py': set(),
    'dandy/application/agent/intelligence/tools/browser/websocket.py': {176, 316},
    'dandy/application/agent/intelligence/tools/file/edit_file_tool.py': {72},
    'dandy/application/agent/intelligence/tools/web/extract.py': {14, 27, 64, 215},
    'dandy/application/agent/intelligence/tools/web/fetch.py': {37, 136},
    'dandy/application/diligence/diligence.py': {26},
    'dandy/application/tool/service.py': {228},
    'dandy/infrastructure/cache/decorators.py': {17},
    'dandy/infrastructure/cache/sqlite/cache.py': {43, 105, 113},
    'dandy/infrastructure/future/future.py': {14},
    'dandy/infrastructure/http/connector.py': {21, 78},
    'dandy/infrastructure/http/intel.py': {41},
    'dandy/infrastructure/http/streaming.py': {12},
    'dandy/infrastructure/llm/config.py': {101},
    'dandy/infrastructure/recorder/bot_events.py': {16},
    'dandy/infrastructure/recorder/events.py': {44},
    'dandy/infrastructure/recorder/llm_events.py': {14},
    'dandy/infrastructure/recorder/recorder.py': {20, 30, 57},
    'dandy/infrastructure/recorder/renderer/html.py': {25},
    'dandy/interfaces/cli/cli.py': set(),
    'dandy/interfaces/cli/thinking_phrases.py': {3, 11},
    'dandy/interfaces/cli/tui/input_buffer.py': {401},
    'dandy/interfaces/cli/tui/input_keys.py': 'all',
    'dandy/interfaces/cli/tui/notify.py': {20},
    'dandy/interfaces/cli/tui/story_progress.py': {13, 72, 149, 397, 415, 460, 471},
    'dandy/interfaces/cli/tui/tui.py': {75, 108, 153, 290},
    # --- tests ----------------------------------------------------------------
    'tests/application/agent/cli/test_shell_ritual_smoke.py': set(),
    'tests/application/agent/intelligence/tools/browser/intelligence/websocket_server.py': {12, 205},
    'tests/application/agent/intelligence/tools/browser/test_browser_performance.py': set(),
    'tests/application/agent/intelligence/tools/browser/test_cdp.py': {40},
    'tests/application/agent/intelligence/tools/browser/test_page.py': set(),
    'tests/application/agent/intelligence/tools/browser/test_session.py': set(),
    'tests/application/agent/intelligence/tools/browser/test_websocket.py': set(),
    'tests/application/agent/intelligence/tools/test_agent_tools.py': {386},
    'tests/application/agent/intelligence/tools/test_file_tools.py': {105},
    'tests/application/agent/intelligence/tools/test_web_fetch_tool.py': set(),
    'tests/application/agent/test_agent.py': {41, 796, 817},
    'tests/application/agent/test_session_store.py': set(),
    'tests/application/bot/test_bot.py': {116},
    'tests/application/bot/test_bot_vision.py': set(),
    'tests/application/diligence/test_diligence_hermetic.py': set(),
    'tests/application/skill/test_service.py': {207},
    'tests/application/tool/test_service.py': {455, 952, 980, 1021, 1053, 1085, 1120, 1204},
    'tests/dandy_settings.py': {10, 16, 26, 30},
    'tests/domain/request/test_request.py': {97},
    'tests/infrastructure/cache/test_cache.py': set(),
    'tests/infrastructure/cache/test_cache_hashing.py': set(),
    'tests/infrastructure/future/test_future.py': {83},
    'tests/infrastructure/http/test_http_connector.py': set(),
    'tests/infrastructure/http/test_http_service.py': set(),
    'tests/infrastructure/llm/test_connector.py': {102, 305},
    'tests/infrastructure/llm/test_connector_performance.py': set(),
    'tests/infrastructure/recorder/test_event_gating.py': {16},
    'tests/infrastructure/recorder/test_recorder.py': {118},
    'tests/interfaces/cli/intelligence/screen.py': 'all',
    'tests/interfaces/cli/test_cli_performance.py': set(),
    'tests/interfaces/cli/test_highlight.py': set(),
    'tests/interfaces/cli/test_input_buffer.py': set(),
    'tests/interfaces/cli/test_input_keys.py': set(),
    'tests/interfaces/cli/test_markdown.py': set(),
    'tests/interfaces/cli/test_notify.py': set(),
    'tests/interfaces/cli/test_printer.py': {957, 1052, 1106, 1211},
    'tests/interfaces/cli/test_tui.py': {86, 765, 815},
    'tests/interfaces/cli/test_tui_paste.py': {91},
    'tests/interfaces/cli/test_webview.py': {94, 101},
    'tests/shared/test_hashing.py': {222},
    'tests/shared/test_media.py': {45},
    'tests/shared/test_subprocess.py': set(),
    # --- evals ------------------------------------------------------------------
    'evals/harness/common.py': {67},
    'evals/harness/usage_proxy.py': {15},
    'evals/task/hidden_tests/test_stockroom.py': {20, 97, 665},
    'evals/conftest.py': {1},
}

DIRS = ['dandy', 'tests', 'evals/harness', 'evals/task', 'evals/conftest.py', 'scripts']


def files():
    for entry in DIRS:
        path = Path(entry)
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from sorted(p for p in path.rglob('*.py') if '__pycache__' not in p.parts)


def is_directive(comment: str) -> bool:
    body = comment.lstrip('#').strip()
    return body.startswith(('noqa', 'type:', 'pragma:', 'isort:', 'ruff:', 'pylint:', 'pyright:', 'ty:'))


for path in files():
    rel = str(path)
    keep = KEEP.get(rel)
    if keep is None or keep == 'all':
        continue
    source = path.read_text(encoding='utf-8')
    lines = source.splitlines(keepends=True)
    tokens = [t for t in tokenize.generate_tokens(io.StringIO(source).readline)
              if t.type == tokenize.COMMENT and not is_directive(t.string)]
    decisions = [token.start[0] in keep for token in tokens]
    for index, token in enumerate(tokens):
        if not decisions[index] and not token.string.lstrip('#').strip():
            if index > 0 and decisions[index - 1] and index + 1 < len(tokens) and tokens[index + 1].start[0] in keep:
                decisions[index] = True
    for index in range(1, len(tokens)):
        if decisions[index - 1] and tokens[index].start[0] == tokens[index - 1].end[0] + 1:
            decisions[index] = True
        elif not decisions[index - 1] and tokens[index].start[0] == tokens[index - 1].end[0] + 1:
            decisions[index] = False
    doomed = []
    trailing = []
    for token, kept in zip(tokens, decisions):
        if kept:
            continue
        row, col = token.start
        if col == 0 or not lines[row - 1][:col].strip():
            doomed.append(row)
        else:
            trailing.append((row, col))
    drop = set(doomed)
    for row, col in trailing:
        stripped = lines[row - 1][:col].rstrip()
        lines[row - 1] = stripped + '\n'
    if drop:
        lines = [line for index, line in enumerate(lines, start=1) if index not in drop]
    path.write_text(''.join(lines), encoding='utf-8')
    if drop or trailing:
        print(f'{rel}: dropped {len(drop)} comment lines, stripped {len(trailing)} trailing')
