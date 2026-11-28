FROM oven/bun:1 AS frontend
WORKDIR /src/web
COPY web/package.json web/bun.lock ./
RUN bun install --frozen-lockfile
COPY web/ ./
RUN bun run build

WORKDIR /src/saas
COPY saas/package.json saas/bun.lock ./
RUN bun install --frozen-lockfile
COPY saas/ ./
RUN bun run build

FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      pandoc libpango-1.0-0 libpangocairo-1.0-0 libcairo2 \
      libgdk-pixbuf-2.0-0 libffi8 shared-mime-info fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend /app/backend
RUN pip install --upgrade pip \
    && pip install -e '/app/backend[ml,report,postgis]' rasterio pillow pandas
COPY --from=frontend /src/web/dist /app/web/dist
COPY --from=frontend /src/saas/dist /app/saas/dist
COPY forestcarbon_platform.html /app/forestcarbon_platform.html
COPY assets /app/assets
COPY data /app/data
RUN mkdir -p /app/artifacts/reports
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
