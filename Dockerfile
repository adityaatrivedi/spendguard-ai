FROM python:3.12-slim

# Install Tesseract OCR binary required by pytesseract for PNG/JPG and scanned PDF ingestion
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Run as UID 1000 (standard non-root user for Hugging Face Spaces & cloud containers)
RUN useradd -m -u 1000 user
WORKDIR /app

# Install lean runtime dependencies (excludes local dev/Streamlit/test packages)
COPY requirements-prod.txt .
RUN pip install --no-cache-dir -r requirements-prod.txt \
    && python -m spacy download en_core_web_sm

# Copy application, frontend console, and seeded data directory with writable permissions
COPY --chown=user:user app ./app
COPY --chown=user:user data ./data
COPY --chown=user:user frontend ./frontend
RUN chmod -R u+rwX /app/data

USER user

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=7860 \
    SPENDGUARD_DB_PATH=/app/data/spendguard.db

EXPOSE 7860

# Idempotent seed ensures policies & baseline claims exist even on empty persistent mounts
CMD ["sh", "-c", "python data/seed.py && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
