.PHONY: check lint typecheck test format examples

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

check: lint typecheck test
