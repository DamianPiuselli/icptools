.PHONY: check lint typecheck test format examples app build-wasm

format:
	uv run ruff format .
	uv run ruff check --fix .

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy src/icptools

test:
	uv run pytest

examples:
	uv run pytest tests/golden

app:
	uv run --extra app icptools-app

build-wasm:
	uv run python scripts/build_wasm_site.py --output-dir _site

check: lint typecheck test
