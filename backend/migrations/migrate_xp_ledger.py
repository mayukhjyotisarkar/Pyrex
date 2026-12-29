"""Phase 1 XP Ledger Migration, Integrity Audit, Reconciliation & Rollback CLI.

Usage (from `backend/`):
  # 1. Inspect drift & planned changes without writing anything:
  python migrations/migrate_xp_ledger.py --dry-run

  # 2. Apply idempotent migration (automatically creates a JSON backup first):
  python migrations/migrate_xp_ledger.py --apply

  # 3. Verify 0 drift, 0 missing keys, and all required indexes:
  python migrations/migrate_xp_ledger.py --verify

  # 4. Roll back to a pre-migration JSON backup snapshot if needed:
  python migrations/migrate_xp_ledger.py --rollback migrations/backups/pre_phase1_<ts>.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bson import json_util

# Ensure backend/ imports resolve regardless of caller working directory
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import close_db, connect_db, ensure_indexes  # noqa: E402
from xp_service import (  # noqa: E402
    NON_WEEKLY_DEFAULT_SOURCES,
    compute_day_key,
    compute_week_key,
    ensure_utc,
    reconcile_user_xp,
    run_in_transaction,
    verify_ledger_integrity,
)

BACKUP_DIR = Path(__file__).resolve().parent / "backups"
PHASE1_INDEX_NAMES = {
    "xp_transactions": [
        "uq_xp_tx_id",
        "uq_xp_tx_idempotency",
        "idx_xp_tx_user_created_desc",
        "idx_xp_tx_user_day_source",
        "idx_xp_tx_weekly_created",
        "idx_xp_tx_week_key_user",
    ],
    "users": ["idx_users_xp_leaderboard"],
    "idempotency_records": [
        "uq_idempotency_user_endpoint_key",
        "ttl_idempotency_records_7d",
    ],
}


def create_snapshot_backup(db: Any) -> Path:
    """Persist a full BSON-preserving JSON backup of users, xp_transactions, and user_progress."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = BACKUP_DIR / f"pre_phase1_{ts}.json"
    snapshot = {
        "created_at": datetime.now(timezone.utc),
        "db_name": db.name,
        "collections": {
            "users": list(db["users"].find({})),
            "xp_transactions": list(db["xp_transactions"].find({})),
            "user_progress": list(db["user_progress"].find({})),
            "counters": list(db["counters"].find({})),
        },
    }
    out_path.write_text(json_util.dumps(snapshot, indent=2), encoding="utf-8")
    return out_path


def _backfill_legacy_xp_transactions(db: Any, *, dry_run: bool) -> int:
    """Backfill deterministic idempotency_key, counts_for_weekly, week_key, day_key, raw_amount, multiplier."""
    legacy_filter = {
        "$or": [
            {"idempotency_key": {"$exists": False}},
            {"idempotency_key": ""},
            {"counts_for_weekly": {"$exists": False}},
            {"week_key": {"$exists": False}},
            {"week_key": ""},
            {"day_key": {"$exists": False}},
            {"day_key": ""},
            {"raw_amount": {"$exists": False}},
            {"multiplier": {"$exists": False}},
        ]
    }
    docs = list(db["xp_transactions"].find(legacy_filter))
    if dry_run or not docs:
        return len(docs)

    def _op(sess: Any) -> int:
        updated = 0
        for doc in docs:
            tx_id = int(doc["id"])
            source = str(doc.get("source", "lesson"))
            amount = int(doc.get("amount", 0))
            ts = ensure_utc(doc.get("created_at"))
            patch: dict[str, Any] = {}
            if not doc.get("idempotency_key"):
                patch["idempotency_key"] = f"legacy_tx:{tx_id}"
            if "counts_for_weekly" not in doc:
                patch["counts_for_weekly"] = source not in NON_WEEKLY_DEFAULT_SOURCES
            if not doc.get("week_key"):
                patch["week_key"] = compute_week_key(ts)
            if not doc.get("day_key"):
                patch["day_key"] = compute_day_key(ts)
            if "raw_amount" not in doc or doc["raw_amount"] is None:
                patch["raw_amount"] = amount
            if "multiplier" not in doc or doc["multiplier"] is None:
                patch["multiplier"] = 1.0
            if "metadata" not in doc or doc["metadata"] is None:
                patch["metadata"] = {}
            if patch:
                db["xp_transactions"].update_one(
                    {"_id": doc["_id"]}, {"$set": patch}, session=sess
                )
                updated += 1
        return updated

    return run_in_transaction(db, _op)


def _backfill_user_progress_fields(db: Any, *, dry_run: bool) -> int:
    """Backfill additive attempt_count, completion_count, and last_completed_at on user_progress."""
    filt = {
        "$or": [
            {"attempt_count": {"$exists": False}},
            {"completion_count": {"$exists": False}},
            {"last_completed_at": {"$exists": False}},
        ]
    }
    docs = list(db["user_progress"].find(filt))
    if dry_run or not docs:
        return len(docs)

    def _op(sess: Any) -> int:
        updated = 0
        for doc in docs:
            patch: dict[str, Any] = {}
            if "attempt_count" not in doc:
                patch["attempt_count"] = 1
            if "completion_count" not in doc:
                patch["completion_count"] = 1
            if "last_completed_at" not in doc or doc["last_completed_at"] is None:
                patch["last_completed_at"] = ensure_utc(doc.get("completed_at"))
            if patch:
                db["user_progress"].update_one(
                    {"_id": doc["_id"]}, {"$set": patch}, session=sess
                )
                updated += 1
        return updated

    return run_in_transaction(db, _op)


def _backfill_users_xp_fields(db: Any, *, dry_run: bool) -> int:
    """Ensure every user has `xp_version` and `last_xp_at` populated."""
    filt = {
        "$or": [
            {"xp_version": {"$exists": False}},
            {"last_xp_at": {"$exists": False}},
            {"last_xp_at": None},
        ]
    }
    users = list(db["users"].find(filt, {"_id": 1, "id": 1, "created_at": 1, "xp_version": 1, "last_xp_at": 1}))
    if dry_run or not users:
        return len(users)

    def _op(sess: Any) -> int:
        updated = 0
        for u in users:
            uid = int(u["id"])
            latest_tx = db["xp_transactions"].find_one(
                {"user_id": uid, "amount": {"$gt": 0}},
                sort=[("created_at", -1)],
                session=sess,
            )
            fallback_dt = ensure_utc(u.get("created_at"))
            last_dt = ensure_utc(latest_tx["created_at"]) if latest_tx else fallback_dt
            patch: dict[str, Any] = {}
            if "xp_version" not in u:
                patch["xp_version"] = 0
            if u.get("last_xp_at") is None:
                patch["last_xp_at"] = last_dt
            if patch:
                db["users"].update_one({"_id": u["_id"]}, {"$set": patch}, session=sess)
                updated += 1
        return updated

    return run_in_transaction(db, _op)


def run_migration(db: Any, *, apply: bool) -> dict[str, Any]:
    """Run dry-run or full transactional Phase 1 migration while preserving existing user XP."""
    dry_run = not apply
    before_audit = verify_ledger_integrity(db)

    backup_path: str | None = None
    if apply:
        backup_path = str(create_snapshot_backup(db))

    tx_backfilled = _backfill_legacy_xp_transactions(db, dry_run=dry_run)
    progress_backfilled = _backfill_user_progress_fields(db, dry_run=dry_run)
    users_backfilled = _backfill_users_xp_fields(db, dry_run=dry_run)

    reconciled: list[dict[str, Any]] = []
    for u in db["users"].find({}, {"_id": 0, "id": 1, "username": 1, "xp": 1}):
        uid = int(u["id"])
        if dry_run:
            drift = next((d for d in before_audit["drifts"] if d["user_id"] == uid), None)
            if drift:
                reconciled.append({"user_id": uid, "planned_action": "preserve_balance", **drift})
        else:
            res = reconcile_user_xp(db, uid, mode="preserve_balance")
            if res["action"] != "unchanged":
                reconciled.append(res)

    if apply:
        ensure_indexes(db)

    after_audit = verify_ledger_integrity(db) if apply else before_audit
    return {
        "mode": "apply" if apply else "dry_run",
        "backup_path": backup_path,
        "legacy_xp_tx_updated": tx_backfilled,
        "user_progress_updated": progress_backfilled,
        "users_metadata_updated": users_backfilled,
        "reconciled_users": reconciled,
        "before_audit": before_audit,
        "after_audit": after_audit,
    }


def run_rollback(db: Any, backup_file: Path, *, drop_indexes: bool = False) -> dict[str, Any]:
    """Atomically restore `users`, `xp_transactions`, `user_progress`, and `counters` from backup JSON."""
    if not backup_file.exists():
        raise FileNotFoundError(f"Backup file not found: {backup_file}")

    snapshot = json_util.loads(backup_file.read_text(encoding="utf-8"))
    collections_data: dict[str, list[dict[str, Any]]] = snapshot.get("collections", {})

    def _restore_tx(sess: Any) -> dict[str, int]:
        counts: dict[str, int] = {}
        for col_name in ("users", "xp_transactions", "user_progress", "counters"):
            if col_name not in collections_data:
                continue
            docs = collections_data[col_name]
            db[col_name].delete_many({}, session=sess)
            if docs:
                db[col_name].insert_many(docs, session=sess)
            counts[col_name] = len(docs)
        # Clear HTTP idempotency snapshots created post-migration
        db["idempotency_records"].delete_many({}, session=sess)
        return counts

    restored_counts = run_in_transaction(db, _restore_tx)

    dropped_indexes: list[str] = []
    if drop_indexes:
        for col_name, idx_names in PHASE1_INDEX_NAMES.items():
            existing = db[col_name].index_information()
            for idx_name in idx_names:
                if idx_name in existing:
                    db[col_name].drop_index(idx_name)
                    dropped_indexes.append(f"{col_name}.{idx_name}")

    return {
        "mode": "rollback",
        "backup_file": str(backup_file),
        "restored_counts": restored_counts,
        "dropped_indexes": dropped_indexes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Pyrex Phase 1 XP Ledger Migration & Rollback CLI")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="Inspect drift and planned edits (no writes)")
    group.add_argument("--apply", action="store_true", help="Backup, migrate, reconcile, and verify")
    group.add_argument("--verify", action="store_true", help="Verify ledger integrity and indexes")
    group.add_argument(
        "--reconcile-from-ledger",
        action="store_true",
        help="Recompute all users.xp strictly from SUM(xp_transactions.amount)",
    )
    group.add_argument(
        "--rollback",
        type=Path,
        metavar="BACKUP_JSON",
        help="Restore collections from a pre-migration JSON snapshot",
    )
    parser.add_argument(
        "--drop-indexes",
        action="store_true",
        help="When used with --rollback, also drop Phase 1 indexes",
    )
    args = parser.parse_args()

    db = connect_db()
    try:
        if args.verify:
            audit = verify_ledger_integrity(db)
            indexes = {
                "xp_transactions": sorted(db["xp_transactions"].index_information().keys()),
                "users": sorted(db["users"].index_information().keys()),
                "idempotency_records": sorted(db["idempotency_records"].index_information().keys()),
            }
            print(json.dumps({"audit": audit, "indexes": indexes}, indent=2, default=str))
            return 0 if audit["ok"] else 1

        if args.reconcile_from_ledger:
            results = [
                reconcile_user_xp(db, int(u["id"]), mode="ledger_truth")
                for u in db["users"].find({}, {"_id": 0, "id": 1})
            ]
            audit = verify_ledger_integrity(db)
            print(json.dumps({"reconciled": results, "audit": audit}, indent=2, default=str))
            return 0 if audit["ok"] else 1

        if args.rollback:
            res = run_rollback(db, args.rollback, drop_indexes=args.drop_indexes)
            print(json.dumps(res, indent=2, default=str))
            return 0

        if args.apply:
            res = run_migration(db, apply=True)
            print(json.dumps(res, indent=2, default=str))
            return 0 if res["after_audit"]["ok"] else 1

        # Default to --dry-run
        res = run_migration(db, apply=False)
        print(json.dumps(res, indent=2, default=str))
        return 0
    finally:
        close_db()


if __name__ == "__main__":
    raise SystemExit(main())
