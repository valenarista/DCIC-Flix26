FROM python:3.12.15-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

# uv.lock referencia shared como ../../shared: se replica esa disposición en la imagen.
COPY --from=shared . /opt/shared
WORKDIR /opt/services/gateway
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY app ./app

FROM python:3.12.15-slim-bookworm
RUN useradd --system --uid 10001 --no-create-home app
COPY --from=builder /opt/services/gateway /opt/services/gateway
WORKDIR /opt/services/gateway
ENV PATH="/opt/services/gateway/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
