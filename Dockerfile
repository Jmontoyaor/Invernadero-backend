FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Dependencias primero para aprovechar la cache de capas.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .
ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000
# El esquema se migra solo al arrancar (ver app/main.py); no hay hardware: INVERNADERO_SERIAL=sim por defecto.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
