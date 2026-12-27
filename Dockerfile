FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    MAX_CONCURRENT_STREAMS=6 \
    MAX_CONCURRENT_VID_STREAMS=2

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    "Flask>=3.0.0" \
    "gunicorn>=22.0.0"

COPY main.py .

EXPOSE 8000

CMD exec gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 1 --threads 16 --timeout 0 --graceful-timeout 10 main:app
