# TestForge: uji beban + UAT otomasi. Chromium bawaan Playwright dipakai untuk UAT (Chrome tidak ada di image).
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers \
    UAT_BROWSER_CHANNEL= \
    STRESS_DATA_DIR=/app/data

WORKDIR /app

# Dependensi dulu supaya layer ini ter-cache selama requirements tidak berubah.
COPY requirements.txt requirements-db.txt ./
RUN pip install -r requirements.txt -r requirements-db.txt
# libatomic1: dibutuhkan node bawaan Playwright, tidak ada di image slim. --with-deps memasang pustaka sistem Chromium.
# sqlite3: dipakai deploy/backup-db.sh (backup konsisten database UAT mode WAL).
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 sqlite3 \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY stresstest ./stresstest
COPY uat ./uat
COPY static ./static
COPY scenarios ./scenarios
COPY locustfiles ./locustfiles
COPY deploy/backup-db.sh deploy/prune-old-data.sh ./deploy/

# User non-root; folder data/runs/storage dibuat agar volume baru ikut dimiliki user ini.
RUN useradd --system --create-home --uid 10001 testforge \
    && mkdir -p data runs storage \
    && chown -R testforge:testforge /app
USER testforge

EXPOSE 8000
# Di dalam container harus 0.0.0.0; pembatasan akses dilakukan di compose (publish ke 127.0.0.1) dan reverse proxy.
CMD ["python", "-m", "stresstest", "serve", "--host", "0.0.0.0", "--port", "8000"]
