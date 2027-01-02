set windows-shell := ["powershell.exe", "-c"]
set shell := ["sh", "-c"]
set dotenv-filename := "development.env"
set dotenv-load := true

os_path_separator := if os_family() == "windows" { ";" } else { ":" }
venv_path := justfile_directory() / ".venv"
venv_bin_path := venv_path / if os_family() == "windows" { "Scripts" } else { "bin" }
export VIRTUAL_ENV := venv_path
export PATH := venv_bin_path + os_path_separator + env("PATH")
uv_exec := "uv run --active"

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
    {{uv_exec}} dandy-ide {{ if args == "" { "." } else if args == "-f" { "-f ." } else if args == "--foreground" { "--foreground ." } else { args } }}

install-ide:
    uv tool install --force --reinstall-package dandy --reinstall-package dandy-ide ./ide

mcp *args:
    {{uv_exec}} dandy-ide mcp {{args}}

test-core *args:
    cd core && AI_API_KEY=placeholder {{uv_exec}} pytest -n auto {{args}}

test-ide *args:
    cd ide && {{uv_exec}} pytest {{args}}

test-coverage:
    cd core && AI_API_KEY=placeholder {{uv_exec}} pytest -n auto --cov=dandy --cov-config=pyproject.toml --cov-report=term-missing --cov-report=html:../.coverage_html

smoke:
    SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy {{uv_exec}} python -m dandy_ide.presentation.smoke

visual *args:
    cd ide && SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy {{uv_exec}} python -m dandy_ide.infrastructure.visual_matrix {{args}}

icons *args:
    cd ide && SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy {{uv_exec}} python -m dandy_ide.infrastructure.icons.sheet {{args}}

lint:
    {{uv_exec}} ruff check core/ ide/dandy_ide/
    {{uv_exec}} ruff format --check core/ ide/dandy_ide/
    cd core && {{uv_exec}} lint-imports
    cd ide && {{uv_exec}} lint-imports
    ! rg -n "pygame|infrastructure|presentation" ide/dandy_ide/domain ide/dandy_ide/application

lint-imports:
    cd core && {{uv_exec}} lint-imports
    cd ide && {{uv_exec}} lint-imports

test-all: test-core smoke test-ide

docs:
    PYTHONPATH=core {{uv_exec}} mkdocs serve

docs-tests:
    PYTHONPATH=core {{uv_exec}} mkdocs build --strict

build:
    rm -rf dist/
    uv build --all-packages --out-dir dist/
