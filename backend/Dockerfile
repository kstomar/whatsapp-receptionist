FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    EMBEDDING_CACHE_DIR=/models
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
# Bake the embedding model in, so the running server never has to download it.
COPY app/__init__.py app/config.py app/models.py app/
COPY app/services/__init__.py app/services/embeddings.py app/services/
RUN python -m app.services.embeddings
COPY . .
# Readable even if the files were checked out with private permissions.
RUN chmod -R a+rX /srv && useradd --uid 10001 --no-create-home receptionist && mkdir -p /data/storage && chown -R receptionist /data /models
USER receptionist
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && python -m app.bootstrap && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'"]
