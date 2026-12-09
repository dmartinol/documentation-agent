.PHONY: setup lint typecheck test chart-lint chart-template build ci

CONTAINER_ENGINE ?= $(shell command -v podman 2>/dev/null || command -v docker 2>/dev/null || printf docker)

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
	$(CONTAINER_ENGINE) build -f Containerfile -t documentation-agent:dev .

ci: lint typecheck test chart-lint chart-template

