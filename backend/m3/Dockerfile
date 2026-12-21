# dev3 m3 drop-in image — takes the place of the m3 service in the team compose (port 8004).
# Never put secret keys in the image — inject them only at runtime with env_file/-e.
FROM python:3.13-slim

WORKDIR /app

# build context = ./backend (team convention) → path prefix m3/
COPY m3/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY m3/contracts/ contracts/
COPY m3/src/ src/
COPY m3/corpus/ corpus/

# Inside Docker → host ollama (localhost for a direct run — switch with .env only)
ENV OLLAMA_BASE_URL=http://host.docker.internal:11434
ENV ENABLE_DB_WRITE=true

EXPOSE 8004

# Mounting the index (.chroma) as a volume is recommended — otherwise, once on first use:
#   docker exec <ctr> python -m src.ingestion
CMD ["uvicorn", "src.adapters.http_adapter:app", "--host", "0.0.0.0", "--port", "8004"]
