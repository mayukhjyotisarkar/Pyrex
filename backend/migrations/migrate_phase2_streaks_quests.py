"""Phase 2A Migration, Verification & Rollback CLI — Real Daily Streaks & Daily Quests.

Migration invariants:
1. Preserves every existing user's XP balance, `xp_transactions`, and historical `streak`.
2. Sets `longest_streak = max(existing_longest_streak, existing_streak)`.
3. NEVER derives `last_qualifying_date` from `users.last_xp_at` or arbitrary `xp_transactions`.
   Backfills `last_qualifying_date` (and factual `daily_activity_log` entries) ONLY from
   independently verifiable qualifying learning activities (`user_progress`, qualifying
   `quiz_sessions`, passed `assessments`, or qualifying `event_entries`). Otherwise leaves
   `last_qualifying_date = None`.
4. Ensures all Phase 2 indexes exist with NO TTL index on `user_daily_quests`.

Usage (from `backend/`):
  python migrations/migrate_phase2_streaks_quests.py --dry-run
  python migrations/migrate_phase2_streaks_quests.py --apply
  python migrations/migrate_phase2_streaks_quests.py --verify
  python migrations/migrate_phase2_streaks_quests.py --rollback migrations/backups/pre_phase2_<ts>.json [--drop-indexes]
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bson import json_util

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import close_db, connect_db, ensure_indexes  # noqa: E402
from models import DailyActivityDoc  # noqa: E402
from xp_service import ensure_utc, run_in_transaction, verify_ledger_integrity  # noqa: E402

BACKUP_DIR = Path(__file__).resolve().parent / "backups"

PHASE2_INDEX_NAMES: dict[str, list[str]] = {
    "daily_activity_log": [
        "uq_daily_activity_user_date",
        "idx_daily_activity_user_date_desc",
    ],
    "user_daily_quests": [
        "uq_daily_quests_id",
        "uq_daily_quests_user_date_slot",
        "idx_daily_quests_user_date",
        "idx_daily_quests_user_status_exp",
    ],
}

REQUIRED_USER_PHASE2_FIELDS: tuple[str, ...] = (
    "longest_streak",
    "last_qualifying_date",
    "timezone",
    "timezone_updated_at",
    "timezone_manually_set",
    "streak_freezes",
    "max_streak_freezes",
    "auto_freeze_enabled",
    "last_freeze_used_date",
    "last_freeze_refill_streak",
)


def _resolve_tz(tz_name: str | None) -> tuple[str, ZoneInfo]:
    candidate = (tz_name or "UTC").strip() or "UTC"
    try:
        return candidate, ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return "UTC", ZoneInfo("UTC")


def collect_verified_qualifying_activities(
    db: Any,
    user_id: int,
    tz_name: str = "UTC",
    *,
    session: Any | None = None,
) -> dict[str, dict[str, Any]]:
    """Collect ONLY independently verifiable qualifying learning activities for `user_id`.

    Explicitly excludes `users.last_xp_at` and arbitrary `xp_transactions` (e.g., welcome,
    reconcile, or unverified legacy entries).

    Qualifying sources inspected:
    1. `user_progress` (`completed == True`) -> lesson completion timestamps.
    2. `quiz_sessions` (`session_type == "module_quiz"`, `lesson_id is None`, `passed == True`,
       `total_questions >= 3`, `submitted_at is not None`).
    3. `assessments` (`passed == True`, `score >= 1`, `submitted_at is not None`).
    4. `event_entries` (`submitted_at is not None`, `total_questions > 0`,
       `correct_count / total_questions >= 0.5`).
    """
    resolved_tz_name, tz = _resolve_tz(tz_name)
    by_date: dict[str, dict[str, Any]] = {}

    def _add_event(ts_raw: Any, act_type: str, ref: str) -> None:
        if ts_raw is None:
            return
        ts = ensure_utc(ts_raw)
        local_date = ts.astimezone(tz).date().isoformat()
        bucket = by_date.get(local_date)
        if bucket is None:
            bucket = {
                "local_date": local_date,
                "timezone": resolved_tz_name,
                "activity_types": set(),
                "activity_refs": set(),
                "first_activity_at": ts,
                "last_activity_at": ts,
            }
            by_date[local_date] = bucket
        bucket["activity_types"].add(act_type)
        bucket["activity_refs"].add(ref)
        if ts < bucket["first_activity_at"]:
            bucket["first_activity_at"] = ts
        if ts > bucket["last_activity_at"]:
            bucket["last_activity_at"] = ts

    # 1. Completed lessons
    for doc in db["user_progress"].find(
        {"user_id": user_id, "completed": True},
        {"_id": 0, "lesson_id": 1, "completed_at": 1, "last_completed_at": 1},
        session=session,
    ):
        lid = doc.get("lesson_id")
        ref = f"lesson:{lid}"
        if doc.get("completed_at") is not None:
            _add_event(doc["completed_at"], "lesson", ref)
        if doc.get("last_completed_at") is not None:
            _add_event(doc["last_completed_at"], "lesson", ref)

    # 2. Passed multi-question chapter quizzes (total_questions >= 3)
    for doc in db["quiz_sessions"].find(
        {
            "user_id": user_id,
            "session_type": "module_quiz",
            "lesson_id": None,
            "passed": True,
            "total_questions": {"$gte": 3},
            "submitted_at": {"$ne": None},
        },
        {"_id": 0, "id": 1, "submitted_at": 1},
        session=session,
    ):
        _add_event(doc["submitted_at"], "quiz", f"quiz_session:{doc['id']}")

    # 3. Passed skill assessments with score >= 1
    for doc in db["assessments"].find(
        {
            "user_id": user_id,
            "passed": True,
            "score": {"$gte": 1},
            "submitted_at": {"$ne": None},
        },
        {"_id": 0, "id": 1, "submitted_at": 1},
        session=session,
    ):
        _add_event(doc["submitted_at"], "assessment", f"assessment:{doc['id']}")

    # 4. Qualifying arena events (accuracy >= 50%)
    for doc in db["event_entries"].find(
        {"user_id": user_id, "submitted_at": {"$ne": None}},
        {"_id": 0, "event_id": 1, "correct_count": 1, "total_questions": 1, "submitted_at": 1},
        session=session,
    ):
        total_q = int(doc.get("total_questions", 0))
        correct_c = int(doc.get("correct_count", 0))
        if total_q > 0 and (correct_c / total_q) >= 0.5:
            _add_event(doc["submitted_at"], "event", f"event:{doc['event_id']}")

    return by_date


def create_phase2_backup(db: Any, *, backup_dir: Path | None = None) -> Path:
    """Persist a BSON-preserving JSON snapshot of users, daily_activity_log, and user_daily_quests."""
    target_dir = backup_dir if backup_dir is not None else BACKUP_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    out_path = target_dir / f"pre_phase2_{ts}_{uuid.uuid4().hex[:6]}.json"
    snapshot = {
        "created_at": datetime.now(timezone.utc),
        "db_name": db.name,
        "collections": {
            "users": list(db["users"].find({})),
            "daily_activity_log": list(db["daily_activity_log"].find({})),
            "user_daily_quests": list(db["user_daily_quests"].find({})),
        },
    }
    out_path.write_text(json_util.dumps(snapshot, indent=2), encoding="utf-8")
    return out_path


def verify_phase2_schema_and_data(db: Any) -> dict[str, Any]:
    """Verify Phase 2A user fields, indexes, zero TTL on quests, and Phase 1 XP ledger integrity."""
    missing_fields_users: list[dict[str, Any]] = []
    invalid_tz_users: list[dict[str, Any]] = []
    invalid_streak_users: list[dict[str, Any]] = []
    users_checked = 0

    for u in db["users"].find({}):
        users_checked += 1
        uid = int(u["id"])
        missing = [f for f in REQUIRED_USER_PHASE2_FIELDS if f not in u]
        if missing:
            missing_fields_users.append({"user_id": uid, "missing": missing})
        tz_val = u.get("timezone")
        try:
            ZoneInfo(str(tz_val or ""))
        except ZoneInfoNotFoundError:
            invalid_tz_users.append({"user_id": uid, "timezone": tz_val})
        streak_val = int(u.get("streak", 0))
        longest_val = int(u.get("longest_streak", 0))
        freezes = int(u.get("streak_freezes", 0))
        max_freezes = int(u.get("max_streak_freezes", 2))
        if longest_val < streak_val or freezes < 0 or freezes > max_freezes:
            invalid_streak_users.append(
                {
                    "user_id": uid,
                    "streak": streak_val,
                    "longest_streak": longest_val,
                    "streak_freezes": freezes,
                    "max_streak_freezes": max_freezes,
                }
            )

    missing_indexes: list[str] = []
    indexes_summary: dict[str, list[str]] = {}
    for col_name, req_names in PHASE2_INDEX_NAMES.items():
        info = db[col_name].index_information()
        indexes_summary[col_name] = sorted(info.keys())
        for req in req_names:
            if req not in info:
                missing_indexes.append(f"{col_name}.{req}")

    # Explicitly assert NO TTL index exists on user_daily_quests (history must be preserved)
    quest_ttl_indexes = [
        name
        for name, spec in db["user_daily_quests"].index_information().items()
        if "expireAfterSeconds" in spec
    ]

    xp_audit = verify_ledger_integrity(db)

    ok = (
        len(missing_fields_users) == 0
        and len(invalid_tz_users) == 0
        and len(invalid_streak_users) == 0
        and len(missing_indexes) == 0
        and len(quest_ttl_indexes) == 0
        and bool(xp_audit["ok"])
    )
    return {
        "ok": ok,
        "users_checked": users_checked,
        "missing_fields_users": missing_fields_users,
        "invalid_tz_users": invalid_tz_users,
        "invalid_streak_users": invalid_streak_users,
        "missing_indexes": missing_indexes,
        "quest_ttl_indexes": quest_ttl_indexes,
        "indexes": indexes_summary,
        "daily_activity_log_count": db["daily_activity_log"].count_documents({}),
        "user_daily_quests_count": db["user_daily_quests"].count_documents({}),
        "xp_ledger_audit": xp_audit,
    }


def run_phase2_migration(
    db: Any, *, apply: bool, backup_dir: Path | None = None
) -> dict[str, Any]:
    """Run dry-run or atomic transactional Phase 2A backfill while preserving XP and streaks."""
    dry_run = not apply
    xp_before = verify_ledger_integrity(db)
    backup_path: str | None = None
    if apply:
        backup_path = str(create_phase2_backup(db, backup_dir=backup_dir))

    user_plans: list[dict[str, Any]] = []
    users_updated = 0
    activity_logs_inserted = 0

    def _plan_for_user(u: dict[str, Any], *, session: Any | None = None) -> tuple[dict[str, Any], list[DailyActivityDoc]]:
        uid = int(u["id"])
        existing_streak = max(0, int(u.get("streak", 0)))
        existing_longest = max(0, int(u.get("longest_streak", 0)))
        tz_name, _ = _resolve_tz(u.get("timezone"))
        verified_by_date = collect_verified_qualifying_activities(db, uid, tz_name, session=session)
        verified_last_date = max(verified_by_date.keys()) if verified_by_date else None

        patch: dict[str, Any] = {}
        target_longest = max(existing_longest, existing_streak)
        if "longest_streak" not in u or int(u.get("longest_streak", 0)) < target_longest:
            patch["longest_streak"] = target_longest
        if "last_qualifying_date" not in u:
            patch["last_qualifying_date"] = verified_last_date
        if "timezone" not in u or not u.get("timezone"):
            patch["timezone"] = tz_name
        if "timezone_updated_at" not in u:
            patch["timezone_updated_at"] = None
        if "timezone_manually_set" not in u:
            patch["timezone_manually_set"] = False
        if "streak_freezes" not in u:
            patch["streak_freezes"] = 1
        if "max_streak_freezes" not in u:
            patch["max_streak_freezes"] = 2
        if "auto_freeze_enabled" not in u:
            patch["auto_freeze_enabled"] = True
        if "last_freeze_used_date" not in u:
            patch["last_freeze_used_date"] = None
        if "last_freeze_refill_streak" not in u:
            patch["last_freeze_refill_streak"] = 0

        logs_to_insert: list[DailyActivityDoc] = []
        for ldate in sorted(verified_by_date.keys()):
            existing_log = db["daily_activity_log"].find_one(
                {"user_id": uid, "local_date": ldate},
                {"_id": 1},
                session=session,
            )
            if existing_log is None:
                entry = verified_by_date[ldate]
                logs_to_insert.append(
                    DailyActivityDoc(
                        user_id=uid,
                        local_date=ldate,
                        timezone=entry["timezone"],
                        qualified=True,
                        freeze_applied=False,
                        qualifying_actions_count=len(entry["activity_refs"]),
                        activity_types=sorted(entry["activity_types"]),
                        activity_refs=sorted(entry["activity_refs"]),
                        streak_after_day=existing_streak if ldate == verified_last_date else 0,
                        first_activity_at=entry["first_activity_at"],
                        last_activity_at=entry["last_activity_at"],
                    )
                )
        return patch, logs_to_insert

    if dry_run:
        for u in db["users"].find({}).sort("id", 1):
            patch, logs = _plan_for_user(u)
            user_plans.append(
                {
                    "user_id": int(u["id"]),
                    "username": u.get("username", ""),
                    "existing_streak": int(u.get("streak", 0)),
                    "planned_patch": patch,
                    "planned_activity_dates": [d.local_date for d in logs],
                }
            )
            if patch:
                users_updated += 1
            activity_logs_inserted += len(logs)
    else:
        ensure_indexes(db)

        def _apply_tx(sess: Any) -> tuple[int, int, list[dict[str, Any]]]:
            u_cnt = 0
            l_cnt = 0
            plans: list[dict[str, Any]] = []
            for u in db["users"].find({}, session=sess).sort("id", 1):
                patch, logs = _plan_for_user(u, session=sess)
                if patch:
                    db["users"].update_one({"_id": u["_id"]}, {"$set": patch}, session=sess)
                    u_cnt += 1
                for log_doc in logs:
                    db["daily_activity_log"].insert_one(log_doc.model_dump(), session=sess)
                    l_cnt += 1
                plans.append(
                    {
                        "user_id": int(u["id"]),
                        "username": u.get("username", ""),
                        "existing_streak": int(u.get("streak", 0)),
                        "applied_patch": patch,
                        "inserted_activity_dates": [d.local_date for d in logs],
                    }
                )
            return u_cnt, l_cnt, plans

        users_updated, activity_logs_inserted, user_plans = run_in_transaction(db, _apply_tx)

    after_verify = verify_phase2_schema_and_data(db) if apply else None
    return {
        "mode": "apply" if apply else "dry_run",
        "backup_path": backup_path,
        "users_updated": users_updated,
        "activity_logs_inserted": activity_logs_inserted,
        "user_plans": user_plans,
        "xp_audit_before": xp_before,
        "after_verify": after_verify,
    }


def run_phase2_rollback(
    db: Any, backup_file: Path, *, drop_indexes: bool = False
) -> dict[str, Any]:
    """Atomically restore `users`, `daily_activity_log`, and `user_daily_quests` from backup JSON.

    Does NOT alter `xp_transactions` or `user_progress`.
    """
    if not backup_file.exists():
        raise FileNotFoundError(f"Backup file not found: {backup_file}")

    snapshot = json_util.loads(backup_file.read_text(encoding="utf-8"))
    collections_data: dict[str, list[dict[str, Any]]] = snapshot.get("collections", {})

    def _restore_tx(sess: Any) -> dict[str, int]:
        counts: dict[str, int] = {}
        for col_name in ("users", "daily_activity_log", "user_daily_quests"):
            if col_name not in collections_data:
                continue
            docs = collections_data[col_name]
            db[col_name].delete_many({}, session=sess)
            if docs:
                db[col_name].insert_many(docs, session=sess)
            counts[col_name] = len(docs)
        return counts

    restored_counts = run_in_transaction(db, _restore_tx)

    dropped_indexes: list[str] = []
    if drop_indexes:
        for col_name, idx_names in PHASE2_INDEX_NAMES.items():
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
        "xp_ledger_audit": verify_ledger_integrity(db),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Pyrex Phase 2A Streaks & Daily Quests Migration CLI"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="Inspect planned changes without writes")
    group.add_argument("--apply", action="store_true", help="Backup, migrate, create indexes, and verify")
    group.add_argument("--verify", action="store_true", help="Verify Phase 2A fields, indexes, and XP ledger")
    group.add_argument(
        "--rollback",
        type=Path,
        metavar="BACKUP_JSON",
        help="Restore users, daily_activity_log, and user_daily_quests from backup JSON",
    )
    parser.add_argument(
        "--drop-indexes",
        action="store_true",
        help="When used with --rollback, also drop Phase 2A indexes",
    )
    args = parser.parse_args()

    db = connect_db()
    try:
        if args.verify:
            res = verify_phase2_schema_and_data(db)
            print(json.dumps(res, indent=2, default=str))
            return 0 if res["ok"] else 1

        if args.rollback:
            res = run_phase2_rollback(db, args.rollback, drop_indexes=args.drop_indexes)
            print(json.dumps(res, indent=2, default=str))
            return 0 if res["xp_ledger_audit"]["ok"] else 1

        if args.apply:
            res = run_phase2_migration(db, apply=True)
            print(json.dumps(res, indent=2, default=str))
            return 0 if res["after_verify"] and res["after_verify"]["ok"] else 1

        res = run_phase2_migration(db, apply=False)
        print(json.dumps(res, indent=2, default=str))
        return 0
    finally:
        close_db()


if __name__ == "__main__":
    raise SystemExit(main())
