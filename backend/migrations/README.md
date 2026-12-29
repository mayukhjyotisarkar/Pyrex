# Phase 1 — Authoritative XP Ledger Migration & Rollback Runbook

This runbook covers MongoDB Replica Set setup, schema compatibility, idempotent migration execution, integrity verification, and full rollback for **Phase 1 (Authoritative XP Ledger, Idempotency & Anti-Farming)**.

---

## 1. MongoDB Replica Set Requirement (Local Dev & Atlas)

Pyrex uses a **single unified MongoDB multi-document ACID transaction path** (`ReadConcern("snapshot")`, `WriteConcern("majority")`) for all XP balance, ledger, lesson progress, assessment, event, and achievement writes. There is no separate standalone fallback path.

- **Production / Staging (MongoDB Atlas):** Every Atlas tier (`M0` Free, Serverless, Dedicated) runs as a replica set out of the box—no cluster changes are required.
- **Local Development (Workspace Replica Set `rs0` on port `27018`):**
  1. Start & initialize the workspace single-node replica set (no Administrator privileges required; leaves any existing Windows MongoDB service on `27017` untouched):
     ```powershell
     powershell -ExecutionPolicy Bypass -File backend/scripts/start_local_rs.ps1
     ```
  2. Set `MONGODB_URI` in `backend/.env`:
     ```env
     MONGODB_URI=mongodb://127.0.0.1:27018/?replicaSet=rs0
     MONGODB_DB_NAME=pyrex
     ```
- **Optional — Convert System Windows Service (`27017`) Instead (Requires Administrator):**
  If you prefer running the system MongoDB service on `27017` as `rs0`:
  1. Add the following to `C:\Program Files\MongoDB\Server\9.0\bin\mongod.cfg`:
     ```yaml
     replication:
       replSetName: rs0
     ```
  2. Restart the `MongoDB` Windows service as Administrator (`Restart-Service MongoDB`).
  3. Initiate `rs0` once: `rs.initiate({_id: "rs0", members: [{_id: 0, host: "127.0.0.1:27017"}]})`.
  4. Set `MONGODB_URI=mongodb://127.0.0.1:27017/?replicaSet=rs0`.

---

## 2. Schema & Behaviour Compatibility Matrix

| Collection / Area | Change | Backward Compatibility |
|---|---|---|
| `xp_transactions` | Adds `idempotency_key`, `counts_for_weekly`, `week_key`, `day_key`, `raw_amount`, `multiplier`, `metadata`; adds unique indexes `uq_xp_tx_id` and `uq_xp_tx_idempotency` (partial filter on non-empty string). | **Additive only.** Legacy rows retain all original fields and are backfilled with `legacy_tx:<id>`. |
| `users` | Preserves `xp` as the ledger-derived cached balance; adds `last_xp_at` and `xp_version`. | **Additive only.** Existing XP balances are preserved verbatim via `migration_reconcile` entries. |
| `user_progress` | Adds `attempt_count`, `completion_count`, `last_completed_at`, `xp_transaction_id`. | **Additive only.** Existing completions are preserved with `completion_count=1`. |
| `idempotency_records` | New collection storing HTTP `Idempotency-Key` response snapshots with 7-day TTL. | **Additive only.** Replay of an already-submitted `session_id` without a matching `Idempotency-Key` continues to return `409 Conflict`. |
| Welcome XP (`+50 XP`) | Still awarded atomically on signup (`users.xp == 50`), now with `counts_for_weekly=False`. | All-time totals unchanged; brand-new accounts do not appear on Weekly Leaderboard until earning gameplay XP. |
| Chapter Quizzes | Quizzes 1–2/UTC day earn `100%`, 3–4 earn `50%`, 5+ earn `0 XP` with `xp_cap_notice`. | Quizzes still grade normally with full feedback/explanations. |
| Daily Soft Cap (`600 XP`) | Above `600` weekly-eligible XP/UTC day, diminishing returns apply (`601–900`: `50%`, `901–1200`: `25%`, `>1200`: `10%`, minimum `1 XP` for positive grants). | Legitimate learning rewards never halt completely. |
| Failed / 0-Correct Rewards | Failed or 0-correct assessments and timed-out/0-correct events award `0 XP` instead of free participation XP, and do not consume the user's one-time reward key. | Users earn full first-time XP when they later succeed. |

---

## 3. Migration Procedure

Run all commands from the `backend/` directory with the project virtualenv active:

1. **Dry-Run Audit (Read-Only):**
   ```bash
   python migrations/migrate_xp_ledger.py --dry-run
   ```
   Review `before_audit.drifts`, `legacy_xp_tx_updated`, and `reconciled_users`.

2. **Apply Migration (Auto-Backup + Transactional Backfill + Reconciliation + Indexes):**
   ```bash
   python migrations/migrate_xp_ledger.py --apply
   ```
   - Writes a BSON-preserving JSON snapshot to `backend/migrations/backups/pre_phase1_<timestamp>.json` before mutating any collection.
   - Backfills all legacy `xp_transactions`, `user_progress`, and `users` metadata inside transactions.
   - Inserts idempotent `migration_reconcile:<user_id>` (`counts_for_weekly=False`) transactions for any account whose pre-migration `users.xp` exceeded `SUM(xp_transactions.amount)` so existing user XP is preserved with `0` drift.
   - Creates all Phase 1 indexes and asserts `after_audit.ok == true`.

3. **Independent Verification:**
   ```bash
   python migrations/migrate_xp_ledger.py --verify
   ```
   Confirm `"ok": true`, `"drifts": []`, `"missing_idempotency_keys": 0`, and `"uq_xp_tx_idempotency"` in `indexes.xp_transactions`.

4. **Ongoing Ledger Reconciliation (Operational Audit Tool):**
   If you ever need to recompute cached balances strictly from the authoritative ledger:
   ```bash
   python migrations/migrate_xp_ledger.py --reconcile-from-ledger
   ```

---

## 4. Rollback Procedure

If you need to revert the database to its exact pre-migration state:

1. Stop the FastAPI server (`uvicorn`).
2. Restore the pre-migration snapshot transactionally (optionally dropping Phase 1 indexes if rolling back code to pre-Phase 1):
   ```bash
   python migrations/migrate_xp_ledger.py --rollback migrations/backups/pre_phase1_<timestamp>.json --drop-indexes
   ```
3. If rolling back local MongoDB from workspace `rs0` (`27018`) to the untouched standalone instance (`27017`), revert `MONGODB_URI=mongodb://localhost:27017` in `backend/.env` and check out the pre-Phase 1 git commit.
4. Restart the application and confirm `users.xp`, `xp_transactions`, and `user_progress` match the pre-migration counts.
