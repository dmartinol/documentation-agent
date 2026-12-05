.PHONY: setup lint typecheck test chart-lint chart-template build ci

setup:
	uv sync --frozen

lint:
	uv run ruff check src tests

typecheck:
	uv run pyright

test:
	uv run pytest

chart-lint:
	helm lint charts/documentation-agent

chart-template:
	helm template documentation-agent charts/documentation-agent

build:
	docker build -f Containerfile -t documentation-agent:dev .

ci: lint typecheck test chart-lint chart-template

