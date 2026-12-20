# NEURO-MAS API (FastAPI). Build context = backend/.  Works on Render, Railway, Fly.io, Cloud Run, Hugging Face Spaces (Docker).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

# OCR engine for image / scanned-PDF reports
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY ml ./ml
COPY data ./data
COPY pytest.ini ./pytest.ini

# Run as a normal user: a flaw in the app must not become root inside the container. Uploads are read in memory and the
# app writes no files, so nothing here needs to be writable.
RUN useradd --system --no-create-home --uid 10001 neuromas && chown -R neuromas /srv
USER neuromas

# Hosts inject $PORT (Render, Railway, Cloud Run). 8000 is the local default.
EXPOSE 8000
# One worker keeps the in-memory rate limiter and the model files in a single process (the free/starter plans are small).
# The rate limiter reads X-Forwarded-For itself, trusting exactly TRUSTED_PROXY_COUNT hops (render.yaml sets 1).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --timeout-keep-alive 30"]
