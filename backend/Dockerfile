# Match Predictions API
#   docker build -t match-api .
#   docker run -p 8000:8000 -e API_KEY_HASHES=<hash of your key> match-api
# API_KEY_HASHES is required: without it the app refuses to start. Make a hash with
#   python -m app.security <your-key>
# The image holds no key hashes: .dockerignore keeps .env out of it.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies first: this layer is cached until requirements.txt changes
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY training ./training
COPY data ./data

# Train the model at build time, so the image is self-contained
RUN python -m training.train_model

# Run as an unprivileged user
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
