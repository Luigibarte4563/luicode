# luicode Performance Optimization Plan

## Goal
Optimize luicode to avoid running unwanted commands and reduce CPU/RAM usage during idle and active operation.

## Current Issues Identified

### 1. **Excessive Preflight Health Checks** (cli/launchers/common.py)
- `preflight_proxy()` polls `/health` endpoint every 1.5s for up to 30s
- Creates unnecessary network traffic and CPU usage during launcher startup
- Each launcher runs its own preflight check independently

### 2. **Eager Model Catalog Discovery** (runtime/provider_manager.py)
- `_start_pass()` immediately starts discovery for ALL referenced providers on startup
- Creates multiple concurrent async tasks for model listing
- Runs even when no client is connected or requesting models
- `start_model_list_refresh()` called on every startup regardless of need

### 3. **Continuous Background Polling** (runtime/application.py)
- `refresh_claude_vscode()`, `refresh_codex_integration()`, `refresh_claude_desktop()`, `refresh_jetbrains_acp()` run on every startup
- Integration status checks run eagerly even when not needed
- Retired chat cleanup task runs on every startup

### 4. **Verbose Logging Default** (cli/commands.py line 272)
- `log_level="debug"` hardcoded in uvicorn config
- Generates excessive log output even in production

### 5. **Eager Token Estimation Initialization** (runtime/provider_manager.py line 188-190)
- `initialize_token_estimation()` runs on first acquire, creating background task
- Runs even when no requests need token estimation

### 6. **Unnecessary Admin UI Browser Opening** (cli/commands.py)
- Browser opens automatically on startup (`open_admin_browser: bool = True`)
- Creates unwanted process spawn on headless servers

### 7. **Model Catalog File Publication** (runtime/provider_manager.py)
- `_publish_generation()` writes catalog file on every model change
- Uses `run_sync_owned` which spawns thread pool workers

### 8. **Launcher Catalog Fetching** (cli/launchers/catalog_http.py)
- Each launcher fetches `/v1/models` with 35s timeout
- Multiple launchers = multiple redundant catalog fetches

## Optimization Strategy

### Phase 1: Lazy Initialization (High Impact, Low Risk)
1. **Make model catalog discovery lazy** - Only discover providers when first requested
2. **Remove eager integration refreshes** - Only refresh when Admin UI explicitly requests
3. **Lazy token estimation** - Only initialize when first needed
4. **Fix log level default** - Change from "debug" to "info" for production

### Phase 2: Reduce Redundant Operations (Medium Impact)
5. **Cache preflight results** - Share health check between launchers
6. **Optimize catalog fetching** - Share catalog between launchers, add caching
7. **Make browser opening opt-in** - Default to false, only open when explicitly requested

### Phase 3: Resource Management (Medium Impact)
8. **Limit concurrent discovery tasks** - Add semaphore to bound parallelism
9. **Add idle timeout for provider runtimes** - Clean up unused generations faster
10. **Optimize catalog file writes** - Debounce writes, only write on meaningful changes

### Phase 4: Advanced Optimizations (Lower Priority)
11. **Add connection pooling for local HTTP** - Reuse connections
12. **Implement request coalescing** - Merge simultaneous catalog requests
13. **Add metrics for monitoring** - Track actual resource usage

## Scope / Affected Areas

| Component | Files | Changes |
|-----------|-------|---------|
| Provider Manager | `src/luicode/runtime/provider_manager.py` | Lazy discovery, bounded concurrency |
| Application Runtime | `src/luicode/runtime/application.py` | Remove eager refreshes |
| Server Commands | `src/luicode/cli/commands.py` | Log level, browser default |
| Launcher Common | `src/luicode/cli/launchers/common.py` | Preflight optimization |
| Launcher Catalog | `src/luicode/cli/launchers/catalog_http.py` | Caching, shared catalog |
| Config/Settings | `src/luicode/config/settings.py` | New settings for optimization flags |

## Approach (Concrete Ordered Steps)

### Step 1: Fix Log Level Default (Immediate)
- Change `log_level="debug"` to `log_level="info"` in `commands.py`
- Add setting `LUICODE_LOG_LEVEL` to control via config

### Step 2: Make Browser Opening Opt-In
- Change `open_admin_browser` default from `True` to `False` in settings
- Update desktop tray to explicitly request browser open

### Step 3: Lazy Model Catalog Discovery
- Remove `start_model_list_refresh()` call from `ApplicationRuntime.start()`
- Modify `acquire()` to trigger discovery on first use
- Add `initial_discovery_complete` flag to track state

### Step 4: Remove Eager Integration Refreshes
- Remove `refresh_claude_vscode()`, `refresh_codex_integration()`, etc. from `start()`
- Add explicit admin API endpoints for manual refresh
- Keep only essential startup tasks (configuration initialization)

### Step 5: Optimize Preflight Health Check
- Add in-memory cache for health check results (TTL: 10s)
- Share cache between launcher processes via file-based cache
- Reduce timeout and retry intervals

### Step 6: Implement Catalog Caching for Launchers
- Add local cache file for model catalog (TTL: 5min)
- Launchers read cache first, only fetch if stale
- Server writes cache on catalog updates

### Step 7: Bound Concurrent Discovery Tasks
- Add semaphore (max 3 concurrent) in `_start_pass()`
- Process providers sequentially in small batches
- Add configurable `MAX_CONCURRENT_DISCOVERY` setting

### Step 8: Lazy Token Estimation
- Remove eager `_ensure_encoder()` call from `acquire()`
- Only create encoder task when `wait_for_token_estimation()` is called

### Step 9: Optimize Catalog File Publication
- Debounce `_publish_generation()` calls (1s window)
- Only write file when model list actually changes
- Use atomic writes with comparison

### Step 10: Add Performance Settings
- Add new settings: `LAZY_DISCOVERY`, `MAX_CONCURRENT_DISCOVERY`, `CATALOG_CACHE_TTL`, `HEALTH_CHECK_CACHE_TTL`
- Document in README

## Validation

Each optimization will be verified by:

1. **Memory profiling** - Use `tracemalloc` to measure baseline vs optimized
2. **CPU profiling** - Use `py-spy` or `cProfile` during idle and active states
3. **Startup time** - Measure `luicode-server` startup to ready state
4. **Launcher latency** - Measure time from launcher invoke to client ready
5. **Integration tests** - Ensure all existing tests pass
6. **Manual verification** - Run server, launch clients, verify functionality

### Success Criteria
- Idle CPU < 1% (currently ~2-5% due to background tasks)
- Idle RAM < 100MB (currently ~150-200MB)
- Launcher startup < 2s (currently 3-5s due to preflight + catalog fetch)
- No functional regressions in provider routing, fallbacks, integrations

## Open Questions / Decisions

1. **Should lazy discovery be opt-in or default?**
   - Default ON for new installs, but provide `LAZY_DISCOVERY=false` for compatibility

2. **What's the acceptable staleness for cached catalogs?**
   - 5 minutes seems reasonable; user can manual refresh in Admin UI

3. **Should we remove the retired chat cleanup from startup?**
   - It's a one-time cleanup; could run on a schedule instead (daily)

4. **How to handle the preflight cache across processes?**
   - Option A: File-based cache in `~/.luicode/cache/health.json`
   - Option B: Shared memory (complex on Windows)
   - Recommendation: File-based with atomic writes

5. **Should token estimation stay eager for first request latency?**
   - Current: eager on first acquire
   - Proposed: lazy on first `wait_for_token_estimation()`
   - Trade-off: ~100ms added to first request vs continuous background task

---