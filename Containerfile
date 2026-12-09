# Build context is the repository root.
# The skills tree is baked in, so AGENT_SKILLS_DIR never depends on a mount.
FROM registry.access.redhat.com/ubi10/python-312-minimal:latest AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

USER 0
RUN pip install --no-cache-dir uv==0.5.11

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev


FROM registry.access.redhat.com/ubi10/python-312-minimal:latest AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/app/.venv/bin:$PATH \
    HOST=0.0.0.0 \
    PORT=8081 \
    AGENT_SKILLS_DIR=/app/skills

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/src /app/src
COPY skills /app/skills

EXPOSE 8081

# Arbitrary UID safe: the process owns nothing writable and needs no home.
USER 1001

CMD ["documentation-agent"]
