# Pyrex — Remaining Production Readiness Blockers

This document tracks the remaining infrastructure and security blockers that must be designed and addressed **before public production deployment**. These items were intentionally **not** rushed into Phase 1 hardening so each can be properly architected.

---

## 1. Code-Execution Sandbox Isolation (`backend/sandbox.py`) — **BLOCKER**

### Current State
- `execute_python_safely()` uses an AST allowlist + isolated subprocess (`python -I`, stripped env, 2s wall-clock timeout, bounded 8 KB stdout, recursion/exponent/sequence-repetition guards, concurrency semaphore of 4).
- Memory capping (`256 MB`) is currently enforced only on Windows via Win32 Job Objects (`_create_windows_memory_job`).

### Production Gaps
1. **No OS-level memory/CPU/process limits on Linux:** Linux containers (Docker / Cloud Run / Kubernetes) currently execute student Python without `resource.setrlimit` (`RLIMIT_AS`, `RLIMIT_CPU`, `RLIMIT_NPROC`, `RLIMIT_FSIZE`).
2. **No kernel isolation boundary:** A Python AST sandbox is defense-in-depth, not a true security boundary against unknown CPython interpreter bugs or resource-exhaustion gadgets.
3. **In-API synchronous execution:** Subprocesses spawn inside the FastAPI worker container and share an in-process `threading.Semaphore(4)`, coupling API availability to untrusted user code execution.

### Planned Architecture (Separate Design Track)
- Offload student code execution to a dedicated, stateless sandbox worker service running ephemeral unprivileged microVMs or hardened containers (e.g., gVisor / Firecracker / Docker with `--network=none`, `--read-only`, `--pids-limit`, cgroups v2 CPU/RAM caps, seccomp profile, and no database or secret credentials in scope).
- Add Linux `resource.setrlimit` guards inside the runner as defense-in-depth.

---

## 2. Distributed Rate Limiting & Proxy Header Trust (`backend/main.py`) — **BLOCKER**

### Current State
- `_enforce_rate_limit()` uses an in-memory per-process dictionary (`_RATE_BUCKETS`).
- When `PYREX_TRUST_PROXY_HEADERS=true`, `_client_ip_for_rate_limit()` reads the **leftmost** entry of `X-Forwarded-For`.

### Production Gaps
1. **Multi-worker / horizontal bypass:** Running multiple Uvicorn/Gunicorn workers or Kubernetes replicas multiplies effective rate limits by worker count and resets buckets on restart.
2. **`X-Forwarded-For` spoofing risk:** If the upstream reverse proxy appends rather than overwrites `X-Forwarded-For`, clients can spoof the leftmost IP unless the app strips a configured number of trusted proxy hops from the right (or relies on edge WAF/CDN rate limiting).

### Recommended Solution
- Replace in-memory `_RATE_BUCKETS` with Redis-backed sliding-window / token-bucket counters (with graceful fail-open/fail-closed policy per endpoint).
- Configure exact trusted-proxy hop count (or reverse-proxy-stamped `X-Real-IP` / Cloudflare `CF-Connecting-IP`) alongside edge WAF rate limits.

---

## 3. Authentication & Session Lifecycle (`backend/auth.py`, `frontend/src/services/api.ts`) — **BLOCKER**

### Current State
- Stateless 7-day `HS256` JWTs stored in browser `localStorage`.
- `PYREX_ENV=production` already enforces `>=32`-char `PYREX_SECRET_KEY` and fail-closed `PYREX_ADMIN_EMAILS`.

### Production Gaps
1. **No server-side revocation:** Logging out clears `localStorage` client-side only; a stolen token remains valid for up to 7 days.
2. **XSS exposure of `localStorage` tokens:** Any future XSS vulnerability can exfiltrate the long-lived bearer token.
3. **No account-level brute-force lockout or email verification:** Login throttling is IP-only; password reset and email verification flows do not exist yet.

### Recommended Solution
- Move to short-lived access tokens (15 min) + revocable, rotating refresh tokens stored in `HttpOnly; Secure; SameSite=Lax` cookies with a `refresh_sessions` revocation collection.
- Add per-account failed-login backoff and email verification / password-reset flows before public launch.

---

## 4. MongoDB Production Operations & Disaster Recovery (`backend/database.py`, `backend/migrations/`) — **HIGH**

### Current State
- Phase 1 enforces replica-set / `mongos` topology, thread-safe client initialization, `retryWrites=True`, bounded transaction commit timeout (`max_commit_time_ms=10_000`), and index-backed all-time leaderboard sorting.
- `migrations/migrate_xp_ledger.py --rollback` restores 4 collections (`users`, `xp_transactions`, `user_progress`, `counters`) from a local JSON file inside a single multi-document transaction.

### Production Gaps
1. **Backup scope & scale:** Single-transaction JSON rollback does not snapshot all 13 collections and can exceed WiredTiger transaction oplog/cache limits on large production databases.
2. **Connection pool sizing & monitoring:** `maxPoolSize` should be tuned per API worker against Atlas cluster connection limits (`M0`/`M10` tiers).

### Recommended Solution
- Enable **MongoDB Atlas Continuous Backup / Point-in-Time Recovery (PITR)** and use `mongodump`/`mongorestore` for full-cluster pre-migration snapshots in production.
- Add a scheduled integrity check running `verify_ledger_integrity(db)` with alerting on any non-zero drift.

---

## 5. Observability & Operational Guardrails — **MEDIUM**

### Production Gaps
- Standard Python logging without structured JSON fields, request correlation IDs, or transaction retry/conflict telemetry.
- No Prometheus/OpenTelemetry metrics for `xp_transactions` throughput, `WriteConflict` retry rate, `IdempotencyConflictError` rate, or Gemini fallback latency.

### Recommended Solution
- Add structured JSON logging with request IDs, OpenTelemetry tracing, and metrics/alerts for transaction retry spikes, `5xx` errors, and daily XP integrity checks.
