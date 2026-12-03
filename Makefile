.PHONY: setup test lint format build clean upgrade-deps

setup:
	uv sync

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run python tools/check_identifiers.py

format:
	uv run ruff check --fix .
	uv run ruff format .

build:
	uv run python tools/build.py

upgrade-deps:
	uv lock --upgrade
	uv sync

clean:
	rm -rf .venv .pytest_cache .mypy_cache .ruff_cache dist
