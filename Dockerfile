FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8082 \
    PROXY_AUTH_ENABLED=true \
    HOME=/data

RUN useradd --create-home --home-dir /data --uid 10001 luicode
WORKDIR /app
COPY --chown=luicode:luicode pyproject.toml README.md ./
COPY --chown=luicode:luicode src ./src

RUN pip install --no-cache-dir .

USER luicode
VOLUME ["/data"]
EXPOSE 8082
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8082/ready', timeout=2)" || exit 1

ENTRYPOINT ["luicode-server"]
