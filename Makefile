.PHONY: setup test lint format build release-check probes clean upgrade-deps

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

# Offline Maven runs of the probes in probes/; needs the artifacts in the local repository. Never in CI.
probes:
	uv run python tools/probes.py

release-check:
	@test -n "$(VERSION)" || { echo "usage: make release-check VERSION=x.y.z"; exit 2; }
	uv run --frozen python -B tools/release_check.py "$(VERSION)"

upgrade-deps:
	uv lock --upgrade
	uv sync

clean:
	rm -rf .venv .pytest_cache .mypy_cache .ruff_cache dist
