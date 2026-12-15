FROM python:3.15-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Version déployée, affichée dans les alertes (passée au build par le déploiement).
ARG GIT_SHA=inconnue
ENV GIT_SHA=$GIT_SHA
ENV LOG_DIR=/app/logs
RUN mkdir -p /app/media /app/logs \
    && adduser --disabled-password --gecos "" appuser \
    && chown -R appuser:appuser /app
USER appuser

# Nombre de workers : WEB_CONCURRENCY (lu par uvicorn), 1 par défaut ; compose.yml le règle.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
