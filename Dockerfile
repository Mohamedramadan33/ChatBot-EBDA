# syntax=docker/dockerfile:1
# AgriPulse - unified FastAPI + Gradio application (app.py)
#
#   docker build -t agripulse-api .
#   docker run --rm -p 7860:7860 --env-file .env agripulse-api
#
# app.py reads the port from $PORT (default 7860), which is also the port
# Hugging Face Spaces expects, so the same image works locally and on HF.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=7860 \
    GRADIO_ANALYTICS_ENABLED=False \
    CHROMA_TELEMETRY_DISABLED=1

WORKDIR /app

# libgomp1 is needed by the numpy / chromadb wheels; curl is used by HEALTHCHECK.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

RUN useradd --create-home --uid 1000 app \
    && chown -R app:app /app
USER app

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" || exit 1

CMD ["python", "app.py"]
