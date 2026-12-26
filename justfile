set windows-shell := ["powershell.exe", "-c"]
set shell := ["sh", "-c"]

default:
    @just --list

setup:
    uv sync --all-packages --all-extras

venv:
    uv venv --clear .venv
    uv sync --all-packages --all-extras --upgrade

venv-upgrade:
    uv sync --all-packages --all-extras --upgrade

ide *args:
    uv run dandy-ide {{ if args == "" { "." } else if args == "-f" { "-f ." } else if args == "--foreground" { "--foreground ." } else { args } }}

install-ide:
    uv tool install --force --reinstall-package dandy --reinstall-package dandy-ide ./ide

mcp *args:
    uv run dandy-ide mcp {{args}}

test-core *args:
    cd core && AI_API_KEY=placeholder uv run pytest -n auto {{args}}

test-ide *args:
    cd ide && uv run pytest {{args}}

test-coverage:
    cd core && AI_API_KEY=placeholder uv run pytest -n auto --cov=dandy --cov-config=pyproject.toml --cov-report=term-missing --cov-report=html:../.coverage_html

smoke:
    SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python -m dandy_ide.presentation.smoke

visual *args:
    cd ide && SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python -m dandy_ide.infrastructure.visual_matrix {{args}}

icons *args:
    cd ide && SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python -m dandy_ide.infrastructure.icons.sheet {{args}}

lint:
    uv run ruff check core/ ide/dandy_ide/
    uv run ruff format --check core/ ide/dandy_ide/
    cd core && uv run lint-imports
    cd ide && uv run lint-imports
    ! rg -n "pygame|infrastructure|presentation" ide/dandy_ide/domain ide/dandy_ide/application

lint-imports:
    cd core && uv run lint-imports
    cd ide && uv run lint-imports

test-all: test-core smoke test-ide

docs:
    PYTHONPATH=core DANDY_SETTINGS_MODULE=tests.dandy_settings uv run mkdocs serve

docs-tests:
    PYTHONPATH=core DANDY_SETTINGS_MODULE=tests.dandy_settings uv run mkdocs build --strict

build:
    rm -rf dist/
    uv build --all-packages --out-dir dist/
