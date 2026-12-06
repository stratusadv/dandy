set windows-shell := ["powershell.exe", "-c"]
set shell := ["sh", "-c"]
set dotenv-load
set dotenv-filename := "development.env"

export PYTHONPATH := if os() == "linux" { env_var_or_default("PYTHONPATH_APPEND", "") + ":." } else { env_var_or_default("PYTHONPATH_APPEND", "") + ";." }
export DANDY_SETTINGS_MODULE := env_var_or_default("DANDY_SETTINGS_MODULE", "tests.dandy_settings")
PYTHON := if os() == "linux" { ".venv/bin/python" } else { ".venv/Scripts/python.exe" }
LINT_IMPORTS := if os() == "linux" { ".venv/bin/lint-imports" } else { ".venv/Scripts/lint-imports.exe" }

default:
    just --list
python *ARGS:
    {{ PYTHON }} {{ ARGS }}
test:
    {{ PYTHON }} -m pytest . -n auto
test-serial:
    {{ PYTHON }} -m pytest .
test-app app:
    {{ PYTHON }} -m pytest {{ app }}
test-coverage:
    {{ PYTHON }} -m pytest . -n auto --cov=dandy --cov-report=term-missing --cov-report=html:.coverage_html
test-coverage-app app:
    {{ PYTHON }} -m pytest {{ app }} --cov={{ app }} --cov-report=term-missing
test-failed:
    {{ PYTHON }} -m pytest --ff --lf
venv:
    uv venv --clear .venv
    uv sync --all-extras --upgrade
venv-upgrade:
    uv sync --all-extras --upgrade
cli *ARGS:
    {{ PYTHON }} ./dandy/interfaces/cli/main.py {{ ARGS }}
# Live smoke test for the REPL session system. Needs the real LLM
# credentials from development.env (dotenv-load). Drives two REPL
# sessions with scripted input in a scratch project: turn one is
# auto-saved as a session, run two resumes it and must answer from the
# loaded context. Implementation: scripts/repl-smoke.sh
repl-smoke:
    bash scripts/repl-smoke.sh
# Live smoke test for the MCP client. Needs the real LLM credentials from
# development.env (dotenv-load). Drives one scratch-project REPL session whose
# settings configure the test fixture MCP server over stdio: /mcp must list it,
# one turn must activate it, read its resource, call its tool, and the spawned
# server process must be gone afterwards.
# Implementation: scripts/mcp-smoke.sh
mcp-smoke:
    bash scripts/mcp-smoke.sh
lint:
    {{ PYTHON }} -m ruff check .
    {{ PYTHON }} -m ruff format --check .
lint-imports:
    {{ LINT_IMPORTS }}
docs:
    {{ PYTHON }} -m mkdocs serve
docs-tests:
    {{ PYTHON }} -m mkdocs build --strict
