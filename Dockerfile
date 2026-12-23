FROM python:3.13-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
COPY config ./config
RUN uv sync --locked --no-dev --no-editable
RUN useradd --create-home app

# The demo page on AWS. The adapter passes Lambda requests to it as ordinary web requests.
FROM base AS lambda
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter
RUN uv sync --locked --no-dev --no-editable --group aws
COPY deploy/start.py ./deploy/start.py
COPY data/practice ./data/practice
ENV AWS_LWA_READINESS_CHECK_PATH=/health
USER app
CMD ["python", "deploy/start.py"]

# The default image. Keep it last.
FROM base AS app
USER app
CMD ["invoice-agent", "--help"]
