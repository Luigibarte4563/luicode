# Security model

luicode is a **local, single-user gateway** that spends your configured provider
credentials. It is not a hosted multi-tenant API and should not be exposed to
untrusted networks.

## Defaults

- Binds `127.0.0.1`; non-loopback `HOST` is rejected unless
  `PROXY_AUTH_ENABLED=true`.
- `PROXY_AUTH_ENABLED=true` rejects the default `luicode` token; pick a strong
  shared secret in `ANTHROPIC_AUTH_TOKEN`.
- Admin API/UI is loopback-only: client IP, `Host`, and `Origin` must all be
  local (`api/admin_security.py`). There are no user accounts or RBAC.
- Raw payload, SSE, CLI diagnostic, and error-traceback logging are opt-in;
  error text is redacted by `core/diagnostics.py`.
- Proxy rate limiting (`LUICODE_PROXY_RATE_LIMIT_PER_MINUTE`, default off) and
  body size limit (`LUICODE_MAX_REQUEST_BODY_BYTES`, default 10 MiB) apply to
  proxy API routes only.

## Known limits (do not expose as a hosted service without redesign)

- One shared proxy token, no per-user keys, rotation, or audit trail.
- No built-in TLS; use a reverse proxy if remote access is required.
- Credentials are stored in plaintext under `~/.luicode` (managed env/auth files).
- In-memory rate-limit counters reset on restart and are per-process.
- `/health` and `/ready` are unauthenticated but never return secrets.

See `docs/deployment.md` for container and reverse-proxy guidance.
