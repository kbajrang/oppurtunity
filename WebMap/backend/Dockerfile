FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gosu tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-tel libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /app/backend/requirements.txt
RUN python -m pip install --no-cache-dir -r /app/backend/requirements.txt && python -m playwright install --with-deps chromium
COPY . /app/backend
RUN mkdir -p /data/document_storage && useradd --create-home --uid 10001 webmap && chown -R webmap:webmap /app /data && chmod +x /app/backend/entrypoint.sh
ENV WEBMAP_DB_PATH=/data/webmap.sqlite3 WEBMAP_DOCUMENT_STORAGE=/data/document_storage WEBMAP_ENV=production WEBMAP_AUTH_REQUIRED=true WEBMAP_COOKIE_SECURE=true WEBMAP_COOKIE_SAMESITE=none
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1
ENTRYPOINT ["/app/backend/entrypoint.sh"]
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
