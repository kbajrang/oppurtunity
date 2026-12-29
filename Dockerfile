FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PORT=7860
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gosu tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-tel libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt /app/backend/requirements.txt
RUN python -m pip install --no-cache-dir -r /app/backend/requirements.txt && python -m playwright install --with-deps chromium && chmod -R a+rX /ms-playwright
COPY backend /app/backend
RUN mkdir -p /data/document_storage && useradd --create-home --uid 10001 webmap && chown -R webmap:webmap /app /data && chmod -R a+rwX /data && chmod +x /app/backend/entrypoint.sh
ENV WEBMAP_DB_PATH=/data/webmap.sqlite3 \
    WEBMAP_DOCUMENT_STORAGE=/data/document_storage \
    WEBMAP_ENV=production \
    WEBMAP_CORS_ORIGINS=https://oppurtunity.vercel.app,http://localhost:5173,http://127.0.0.1:5173
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"7860\")}/api/health', timeout=3)" || exit 1
ENTRYPOINT ["/app/backend/entrypoint.sh"]
CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
