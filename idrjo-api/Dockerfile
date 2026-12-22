FROM python:3.13-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src/ src/
RUN --mount=type=cache,target=/root/.cache/uv UV_HTTP_TIMEOUT=120 uv sync --frozen --no-dev && useradd --create-home --uid 1000 idrjo \
    && mkdir -p /var/lib/idrjo && chown idrjo:idrjo /var/lib/idrjo
ENV PATH="/app/.venv/bin:$PATH"
USER idrjo
EXPOSE 8200
CMD ["uvicorn", "idrjo_api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8200", "--no-access-log"]
