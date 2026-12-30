# LUICode — Technical / Developer Guide

This is the technical documentation for the LUICode codebase. User-facing docs live elsewhere:

- [README.md](../README.md) — install, quick start, providers, agents, integrations
- [GUIDE.md](../GUIDE.md) — Admin UI complete guide
- [FEATURES.md](../FEATURES.md) — full feature reference, config reference, adding providers/integrations
- [docs/android.md](android.md) — Termux/Android install and persistence
- [docs/deployment.md](deployment.md) — container, TLS, runtime limits
- [docs/security.md](security.md) — security model and known limits

## Project layout

```
luicode/
├── pyproject.toml        # project metadata, dependencies, tool config
├── uv.lock               # locked dependency tree
├── src/luicode/          # Python package (the gateway)
│   ├── __init__.py
│   ├── _version/         # version metadata
│   ├── api/              # FastAPI app, Admin UI routes, static assets
│   ├── application/      # application layer (services, ports, use cases)
│   ├── cli/              # command-line entry points
│   ├── config/           # settings, env schema, provider catalog
│   ├── core/             # core logic (diagnostics, providers, etc.)
│   ├── harnesses/        # coding-agent harness launchers
│   ├── providers/        # provider clients + factory
│   └── runtime/          # runtime wiring, browser tools client
├── tests/                # pytest suite
├── scripts/              # install / uninstall scripts
├── smoke/                # product E2E smoke tests
├── docs/                 # this folder
├── assets/               # images, SVGs
├── config/               # example config files
├── dist/                 # build output (untracked)
├── Dockerfile
├── docker-compose.example.yml
├── CONTRIBUTING.md
├── LICENSE
└── README.md
```

## Architecture

LUICode is a single local gateway process (`luicode-server`, FastAPI + Uvicorn) that sits between coding agents and provider model APIs.

- **`api/`** — HTTP surface: Admin UI (`/admin`), provider endpoints (`/v1/*`), health checks (`/health`, `/ready`). Serves the Admin UI static assets from `api/admin_static/`.
- **`application/`** — business logic organized as services + ports (interfaces). Contains model routing, fallbacks, reasoning control, optimizations, usage tracking, code sessions, messaging, browser tools.
- **`config/`** — settings loaded from `~/.luicode/.env` and env vars; the provider catalog (`PROVIDER_CATALOG`).
- **`core/`** — cross-cutting logic: diagnostics/redaction, provider admission controllers.
- **`providers/`** — one subpackage per provider implementing a common client interface, registered through a factory in `providers/runtime/factory.py`.
- **`runtime/`** — runtime wiring; e.g., `BrowserToolsClient` implements `BrowserToolsPort` over Chrome DevTools Protocol via `browser-harness`.
- **`harnesses/`** — launchers for each coding agent (`luicode-claude`, `luicode-codex`, etc.).
- **`cli/`** — CLI entry points (`luicode-server`, `luicode-update`, …).

Data lives under `~/.luicode/` (config, SQLite usage/code DBs, logs, auth).

## Development setup

Prerequisites: Python 3.14+, `uv`.

```bash
# Clone and create the venv
uv sync

# Run the server
uv run luicode-server --port 8082

# Open Admin UI
# http://127.0.0.1:8082/admin
```

Optional extras:

```bash
uv sync --extra browser     # browser automation (Jev Ultrafast)
uv sync --extra voice_local # local Whisper
```

## Testing

```bash
uv run pytest
```

The suite covers provider clients, routing, optimizations, usage, code sessions, and Admin UI API routes. Product E2E smoke tests live in `smoke/` (see `smoke/README.md`).

## Lint / format / type check

The project uses `ruff` (format + lint) and `ty` (type checker). Run them via the repo's pre-commit/CI config or directly:

```bash
uv run ruff check .
uv run ruff format --check .
uv run ty check src/
```

## Adding a new provider

1. Add an entry to `PROVIDER_CATALOG` in `src/luicode/config/provider_catalog.py`.
2. Add a logo SVG to `src/luicode/api/admin_static/providers/`.
3. Implement the provider client under `src/luicode/providers/<name>/` following the common client interface.
4. Register the factory entry in `src/luicode/providers/runtime/factory.py`.
5. Add tests under `tests/`; asset-serving and model-discovery tests run automatically.

See [FEATURES.md → Adding a New Provider](../FEATURES.md#adding-a-new-provider) for the full checklist.

## Adding a new Admin UI integration

1. Add dialog markup to `src/luicode/api/admin_static/index.html`.
2. Add state in `src/luicode/api/admin_static/admin.js`.
3. Implement `renderXxxIntegration()` + `refreshXxxIntegration()`.
4. Add API endpoints in `src/luicode/api/admin_routes.py`.
5. Add button handlers and file-modification logic.

See [FEATURES.md → Adding a New Integration](../FEATURES.md#adding-a-new-integration).

## API reference (summary)

| Endpoint | Method | Purpose |
|---|---|---|
| `/admin` | GET | Admin UI page |
| `/admin/assets/{version}/{file}` | GET | Versioned static assets |
| `/admin/api/config` | GET | Current config |
| `/admin/api/config/apply` | POST | Apply config changes |
| `/admin/api/status` | GET | Server status |
| `/admin/api/providers/{id}/test` | POST | Test provider connectivity |
| `/admin/api/providers/{id}/auth` | GET | OAuth status |
| `/admin/api/providers/{id}/auth/login` | POST | Start OAuth flow |
| `/admin/api/integrations/*` | GET/POST | Integration status / connect |
| `/admin/browser` | GET | Browser Agent page |
| `/admin/api/browser/jev/*` | GET/POST | Jev Ultrafast status, connect, disconnect, stop, runs |
| `/admin/api/models` | GET | Discovered models |
| `/admin/api/models/refresh` | POST | Re-discover models |
| `/admin/api/code/*` | GET/POST/WS | Code sessions |
| `/admin/api/usage/events` | GET | Usage SSE feed |
| `/v1/messages` | POST | Anthropic Messages API |
| `/v1/responses` | POST | OpenAI Responses API |
| `/v1/chat/completions` | POST | OpenAI Chat Completions |
| `/health` | GET | Liveness probe |
| `/ready` | GET | Readiness probe (config + usage store usable) |

Full OpenAPI is served at `/openapi.json` when the server runs.

## Configuration

Settings are read from `~/.luicode/.env` and environment variables. The complete reference is in [FEATURES.md → Configuration Reference](../FEATURES.md#configuration-reference).

Key categories: server (`HOST`, `PORT`), proxy auth (`PROXY_AUTH_ENABLED`, `ANTHROPIC_AUTH_TOKEN`), model routing (`MODEL`, `MODEL_FALLBACKS`, per-tier overrides), reasoning (`REASONING_POLICY`…), optimizations (`ENABLE_*_*` flags), web tools, voice, messaging, rate limiting.

## Contributing

See [CONTRIBUTING.md](../CONTRIBUTING.md). File bugs and feature requests at https://github.com/Luigibarte4563/luicode/issues.

## License

MIT. See [LICENSE](../LICENSE).
