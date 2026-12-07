FROM python:3.11-slim-trixie
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt gunicorn
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin dsar
COPY --chown=10001:10001 . .
RUN chmod 0555 /app/pims-migrate /app/pims-restore /app/pims-backup /app/pims-db-check /app/pims-import
RUN mkdir -p /app/backend/instance /data && chown 10001:10001 /app /data
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIMS_DATA_DIR=/data
USER 10001:10001
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/api/health', timeout=3)" || exit 1
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "4", "--timeout", "150", "--worker-tmp-dir", "/data", "app:app"]
