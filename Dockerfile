FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

# Install ffmpeg and CA certificates for HTTPS Akashvani/HLS fetches
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies without needing a separate requirements.txt
RUN pip install --no-cache-dir \
    "Flask>=3.0.0" \
    "gunicorn>=22.0.0"

COPY . .

EXPOSE 8000

# Single worker with threads preserves in-memory AIR_STATIONS and active_recordings state
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 1 --threads 16 --timeout 0 app:app"]
