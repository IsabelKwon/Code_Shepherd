FROM python:3.12-slim AS base

RUN pip install uv

WORKDIR /app

# Copy the _shared package
COPY _shared /app/_shared

# Copy the service code
COPY api-core /app/service

WORKDIR /app/service

# Install dependencies (install _shared as a local package)
RUN uv sync --no-dev

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
