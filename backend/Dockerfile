# PLMS Django backend — one image for dev and prod.
# APP_ENV=dev  -> Django dev server (code is bind-mounted by docker compose)
# APP_ENV=prod -> gunicorn (code baked into the image)
FROM python:3.11-slim

WORKDIR /app

# Build tools for packages without wheels on some platforms
RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
ENTRYPOINT ["bash", "/app/entrypoint.sh"]
