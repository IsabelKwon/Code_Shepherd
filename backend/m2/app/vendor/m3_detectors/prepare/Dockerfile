# Dev3 test sandbox — runs new hires' PR code in isolation to measure coverage (TECH_SPEC §9.2)
# Usage: docker build -t dev3-sandbox -f prepare/Dockerfile prepare/
#       (settings.SANDBOX_IMAGE = "dev3-sandbox")
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest pytest-cov coverage
WORKDIR /work
