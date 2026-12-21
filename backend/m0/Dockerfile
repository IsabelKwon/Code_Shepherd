FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice \
    fonts-noto-cjk \
    fonts-nanum \
    fontconfig \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

RUN pip install uv

WORKDIR /app

COPY _shared /app/_shared
COPY m0 /app/service

WORKDIR /app/service

# Create the venv at /app/.venv — keeps it outside the volume mount (/app/service)
# to prevent import hangs through Docker Desktop's 9P filesystem
ENV UV_PROJECT_ENVIRONMENT=/app/.venv
RUN uv sync --no-dev

EXPOSE 8002

CMD ["/app/.venv/bin/python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002"]
