#!/usr/bin/env bash
set -euo pipefail

case "${AI_API_KEY:-}" in
    ''|test-key|changeme|your-api-key|placeholder)
        echo "mcp-smoke needs a real AI_API_KEY in development.env (dotenv-load)" >&2
        exit 1
        ;;
esac

repo="$PWD"
scratch="$(mktemp -d)"
cd "$scratch"
fail() {
    echo "" >&2
    echo "MCP SMOKE FAILED: $1" >&2
    echo "Scratch project kept for inspection: $scratch" >&2
    exit 1
}

cp "$repo/tests/infrastructure/mcp/intelligence/mcp_fixture_server.py" "$scratch/"

cat > "$scratch/dandy_settings.py" <<PY
import os
from pathlib import Path

BASE_PATH = Path(r"$scratch")
AI_API = {'HOST': os.environ['AI_API_HOST'], 'PORT': int(os.environ.get('AI_API_PORT', 443)), 'API_KEY': os.environ['AI_API_KEY']}
LLM_CONFIGS = {
    'DEFAULT': {**AI_API, 'MODEL': os.environ['LLM_DEFAULT_MODEL'], 'CONTEXT_SIZE': 65536},
    'THINKING': {'MODEL': os.environ.get('LLM_THINKING_MODEL', os.environ['LLM_DEFAULT_MODEL'])},
}
CLI_CONFIG = {'CODING': 'DEFAULT', 'DEFAULT': 'DEFAULT'}
MCP_SERVERS = {
    'fixture': {
        'command': '$repo/.venv/bin/python',
        'args': ['mcp_fixture_server.py'],
        'cwd': '$scratch',
        'description': 'A fixture server that adds numbers and holds one note resource',
    }
}
PY

cat > "$scratch/mcp_smoke_driver.py" <<'PY'
import sys
from unittest import mock


def run_repl(scripted_lines):
    import dandy.interfaces.cli.main as cli_main

    with mock.patch(
        'dandy.interfaces.cli.tui.tui.Tui.get_user_input', side_effect=list(scripted_lines)
    ):
        sys.argv = ['dandy']
        cli_main.main()


if __name__ == '__main__':
    run_repl(sys.argv[1:])
PY

run_dandy() {
    timeout 600 env PYTHONPATH="$repo" DANDY_SETTINGS_MODULE=dandy_settings "$repo/.venv/bin/python" \
        "$scratch/mcp_smoke_driver.py" "$@"
}

echo "=== /mcp lists the server, then one turn activates it and calls its tool ==="
run_dandy \
    '/mcp' \
    'Activate the fixture server, read its note resource and tell me the text, then call its add tool with 20 and 22 and tell me the number.' \
    '/quit' > "$scratch/run.out" 2>&1 || fail "the run crashed (see $scratch/run.out)"

grep -qE 'fixture: (connected|configured, not activated)' "$scratch/run.out" \
    || fail "/mcp did not report the fixture server (see $scratch/run.out)"
grep -qi 'buy milk' "$scratch/run.out" || fail "the answer did not quote the fixture resource text"
grep -q '42' "$scratch/run.out" || fail "the answer did not report the tool's 42"

grep -qE 'fixture: connected \([0-9]+ tools' "$scratch/run.out" \
    || echo "note: /mcp listed the server before activation; activation text seen in the turn"

sleep 2

if pgrep -f "mcp_fixture_server.py" > /dev/null; then
    fail "a fixture server process is still alive after the CLI exited"
fi

echo
echo "=== resume: the session file remembers the activated server ==="
session_file="$(ls "$scratch"/.dandy/agent/sessions/*.json 2>/dev/null | head -n 1 || true)"
[ -n "$session_file" ] || fail "no session was auto-saved"
grep -q 'activated_mcp_servers' "$session_file" || fail "the session did not record MCP servers"
python3 - "$session_file" <<'PY' || fail "the session recorded no activated MCP server"
import json, sys
from pathlib import Path

raw = json.load(open(sys.argv[1]))
servers = raw.get('session', raw).get('activated_mcp_servers')
print('session records activated_mcp_servers:', servers)
assert servers, servers
PY

rm -rf "$scratch"
echo "MCP SMOKE OK: server activated over stdio, resource text and tool result answered, no server process left, session recorded the activation"
