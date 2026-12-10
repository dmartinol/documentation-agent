.PHONY: setup lint typecheck test chart-dependency chart-lint chart-template build push-image ci

CONTAINER_ENGINE ?= $(shell command -v podman 2>/dev/null || command -v docker 2>/dev/null || printf docker)
CHART_DIR ?= charts/documentation-agent
IMAGE_REPOSITORY ?= quay.io/dmartino/documentation-agent
IMAGE_TAG ?= dev
IMAGE_PLATFORM ?= linux/amd64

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
	$(CONTAINER_ENGINE) build --platform $(IMAGE_PLATFORM) \
		-f Containerfile -t $(IMAGE_REPOSITORY):$(IMAGE_TAG) .

push-image: build
	$(CONTAINER_ENGINE) push $(IMAGE_REPOSITORY):$(IMAGE_TAG)

ci: lint typecheck test chart-lint chart-template

