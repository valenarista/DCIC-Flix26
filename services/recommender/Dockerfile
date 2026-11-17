FROM python:3.12.15-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

# uv.lock referencia shared como ../../shared: se replica esa disposición en la imagen.
COPY --from=shared . /opt/shared
WORKDIR /opt/services/app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY app ./app

FROM python:3.12.15-slim-bookworm
RUN useradd --system --uid 10001 --no-create-home app \
    && mkdir -p /models && chown app:app /models
COPY --from=builder /opt/services/app /opt/services/app
WORKDIR /opt/services/app
# surprise crea su carpeta de datos al importarse y el usuario app no tiene home.
ENV PATH="/opt/services/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    SURPRISE_DATA_FOLDER=/tmp/surprise_data
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
