FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.25 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --extra api --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --extra api --no-editable

FROM python:3.12-slim
RUN useradd --create-home transit
USER transit
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "transitcore.api:app", "--host", "0.0.0.0", "--port", "8000"]
