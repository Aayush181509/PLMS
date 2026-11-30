# Development image for the PLMS Django backend.
# Runs the dev server directly (no gunicorn yet) — fine for local/VPS testing.
# We'll swap to a production entrypoint (gunicorn/uvicorn) when you're ready to go live.

FROM python:3.11-slim

WORKDIR /app

# System deps needed to build some Python packages (grpcio, cryptography, etc.)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Actual code comes in via the docker-compose volume mount, not COPY —
# this keeps local edits reflected instantly without rebuilding the image.
EXPOSE 8000

COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

ENTRYPOINT ["bash", "/app/entrypoint.sh"]
