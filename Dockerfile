FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY kree/ /app/kree/

ARG VERSION=dev
LABEL org.opencontainers.image.title="kree" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.source="https://github.com/t0mer/kree" \
      org.opencontainers.image.licenses="Apache-2.0"

RUN useradd --create-home --uid 10001 kree
USER kree

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,sys,urllib.request; \
sys.exit(0 if urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('KREE_HTTP_PORT','8080')}/healthz\",timeout=3).status==200 else 1)"

ENTRYPOINT ["python", "-m", "kree"]
CMD ["run"]
