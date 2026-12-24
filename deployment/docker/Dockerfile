# Build from the repository root:  docker build -f deployment/docker/Dockerfile .
FROM node:22-bookworm-slim AS web
WORKDIR /src/apps/web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web ./
RUN npm run build

FROM python:3.12-slim-bookworm AS app
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr curl ca-certificates fonts-thai-tlwg fonts-liberation \
 && rm -rf /var/lib/apt/lists/*
# Same models as the desktop build, verified by checksum.
WORKDIR /opt/tessdata
RUN base=https://github.com/tesseract-ocr/tessdata_best/raw/4.1.0 \
 && for l in tha eng osd; do curl -fsSLO "$base/$l.traineddata"; done \
 && printf '%s  %s\n' \
    ee8adab6dc69eb8df3d3c8307ae8295471b7bd7d86a06d9267aa8f479b064eac tha.traineddata \
    8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba eng.traineddata \
    9cf5d576fcc47564f11265841e5ca839001e7e6f38ff7f7aacf46d15a96b00ff osd.traineddata | sha256sum -c -
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY LICENSE ./LICENSE
COPY docs/LICENSES.md ./docs/LICENSES.md
COPY packages ./packages
COPY database ./database
COPY assets ./assets
COPY apps/__init__.py ./apps/__init__.py
COPY apps/api ./apps/api
COPY --from=web /src/apps/web/dist ./apps/web/dist
ENV PYTHONPATH=/app/packages:/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PMS_MODE=web PMS_STORAGE_DIR=/data PMS_TESSDATA_DIR=/opt/tessdata \
    PYTHAINLP_DATA=/tmp/pythainlp
RUN useradd --uid 10001 --create-home pms && mkdir /data && chown pms /data
USER pms
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "apps.api.main:asgi", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
