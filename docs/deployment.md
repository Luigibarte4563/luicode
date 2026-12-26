# Deployment notes

luicode is a single-user local gateway. Keep it on `127.0.0.1` unless you have
a specific reason to expose it, and put TLS in front of it when you do.

## Container

```bash
export LUICODE_AUTH_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose -f docker-compose.example.yml up --build
```

- Config, provider credentials, SQLite databases (`usage/usage.db`, `code/code.db`),
  and logs live under `/data/.luicode` (`~/.luicode` on the host). Back up that volume.
- The container runs as non-root (`uid 10001`), binds `0.0.0.0` internally so Docker
  port mapping works, and requires `PROXY_AUTH_ENABLED=true` plus a strong
  `LUICODE_AUTH_TOKEN`. The published port is bound to `127.0.0.1` on the host.
- `GET /ready` returns 200 when config + usage store are usable; otherwise 503.
  `GET /health` is a lightweight liveness probe.

## Exposing beyond loopback

1. Set `HOST=0.0.0.0`, `PROXY_AUTH_ENABLED=true`, and a strong random
   `ANTHROPIC_AUTH_TOKEN` (the default `luicode` placeholder is rejected).
2. Terminate TLS in a reverse proxy (Caddy/Nginx) and restrict who can reach it.
   The Admin UI stays loopback-only by design (`require_loopback_admin`).
3. Set `LUICODE_PROXY_RATE_LIMIT_PER_MINUTE` (0 disables) and
   `LUICODE_MAX_REQUEST_BODY_BYTES` (default 10 MiB, 0 disables).
4. Rate limiting keys on the direct peer IP; behind a reverse proxy all clients
   share the proxy's IP, so enforce per-client limits at the proxy as well.

## Runtime limits

- Single uvicorn process with SQLite under `/data/.luicode`: suitable for one
  user / one node, not multi-instance HA or multi-tenant hosted use.
- Python >= 3.14 is required.
