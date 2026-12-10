.PHONY: setup lint typecheck test chart-dependency chart-lint chart-template build ci

CONTAINER_ENGINE ?= $(shell command -v podman 2>/dev/null || command -v docker 2>/dev/null || printf docker)
CHART_DIR ?= charts/documentation-agent

setup:
	uv sync --frozen

lint:
	uv run ruff check src tests

typecheck:
	uv run pyright

test:
	uv run pytest

chart-dependency:
	helm dependency update --skip-refresh $(CHART_DIR)

chart-lint: chart-dependency
	helm lint $(CHART_DIR)

chart-template: chart-dependency
	helm template documentation-agent $(CHART_DIR)

build:
	$(CONTAINER_ENGINE) build -f Containerfile -t documentation-agent:dev .

ci: lint typecheck test chart-lint chart-template

